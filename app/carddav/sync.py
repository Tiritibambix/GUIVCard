"""The in-process cache of parsed cards, and how it is kept fresh.

The cache is what makes the photo endpoint cheap: one addressbook-query REPORT
already returns every whole card, photos included, so a screenful of fifty
avatars is fifty reads from memory rather than fifty requests to the server.

Keyed by (account, collection path) rather than by session, so two tabs of the
same account share one copy. That is safe because a wrong credential never
reaches this layer: discovery has already authenticated.

It is a cache and nothing more. After a restart it costs one PROPFIND per book
to find out that nothing has changed.

This is the second reason the application runs a single worker, the first
being the session store. app/gunicorn.conf.py refuses to start otherwise.
"""

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .. import config
from ..vcard.index import slim_row
from ..vcard.parse import contact_from_text, iter_report_entries
from ..vcard.sort import DEFAULT_SORT, sort_contacts
from . import urls
from .client import qname
from .discovery import PROPFIND_CTAGS, ADDRESSBOOK_TYPE
from .client import iter_responses, ok_props, parse_multistatus
from .report import (
    report_addressbook_query,
    report_multiget,
    report_sync_collection,
)

logger = logging.getLogger('guivcard.sync')

#: Hrefs per multiget. A five-thousand-card first sync must not build one
#: enormous request body.
MULTIGET_CHUNK = 100


@dataclass
class CardEntry:
    """One card, as the server stored it, plus what the index needs."""

    etag: str
    text: str
    row: dict
    #: Set when vobject could not read the card at all. It is still kept, and
    #: still exported, but it is never offered for editing and never rewritten.
    unreadable: bool = False

    @property
    def size(self) -> int:
        return len(self.text) + 512  # the row and the dict overheads


@dataclass
class BookCache:
    """Everything known about one address book's contents."""

    path: str
    book_id: str
    ctag: Optional[str] = None
    sync_token: Optional[str] = None
    supports_ctag: bool = True
    #: None until probed. Never read as False on a server's silence:
    #: that would cost a full re-read of every book on every refresh.
    supports_sync: Optional[bool] = None
    cards: Dict[str, CardEntry] = field(default_factory=dict)
    #: The last two versions of each card this process has seen, keyed by
    #: (filename, etag). Knowing what both sides started from is the
    #: difference between 'they changed something I did not touch' and
    #: 'we disagree', which is the difference between a merge and a
    #: question for the person.
    prev: Dict[tuple, str] = field(default_factory=dict)
    #: None until the book has been read once, which is not the same as empty.
    loaded: bool = False
    last_checked: float = 0.0
    bytes_used: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    # -- reading -----------------------------------------------------------

    @property
    def unreadable_count(self) -> int:
        """Derived rather than counted at read time, so a delta keeps it right."""
        return sum(1 for entry in self.cards.values() if entry.unreadable)

    def rows(self, kind: str = 'individual') -> List[dict]:
        return [entry.row for entry in self.cards.values()
                if entry.row.get('kind') == kind]

    def sorted_rows(self, sort_by: str = DEFAULT_SORT) -> List[dict]:
        """Index rows, ordered. The interface may re-sort on sort_key."""
        rows = self.rows()
        ordered = sort_contacts(
            [{'first_name': row['given_name'], 'last_name': row['family_name'],
              'name': row['display_name'], 'org': row['org'], '_row': row}
             for row in rows],
            sort_by,
        )
        return [item['_row'] for item in ordered]

    def entry(self, filename: str) -> Optional[CardEntry]:
        return self.cards.get(filename)

    def base_for(self, filename: str, etag: str) -> Optional[str]:
        """The text of a version we have seen, or None if it is too old."""
        entry = self.cards.get(filename)
        if entry is not None and entry.etag == etag:
            return entry.text
        return self.prev.get((filename, etag))

    def _remember(self, filename: str, entry: Optional[CardEntry]) -> None:
        """Keep the version being replaced, bounded to two per card."""
        if entry is None or not entry.etag:
            return
        self.prev[(filename, entry.etag)] = entry.text
        mine = [key for key in self.prev if key[0] == filename]
        for key in mine[:-2]:
            del self.prev[key]

    # -- filling -----------------------------------------------------------

    def _entry_for(self, filename: str, etag: str, text: str) -> CardEntry:
        """One cached card, readable or not.

        A card this application cannot read is still the user's data: it is
        kept, counted and exported untouched, and only ever excluded from
        editing. It must not vanish from the count and leave them wondering.
        """
        try:
            contact = contact_from_text(text)
            return CardEntry(etag=etag, text=text,
                             row=slim_row(self.book_id, filename, etag, contact))
        except ValueError as error:
            logger.warning("Unreadable card %s: %s", filename, error)
            return CardEntry(etag=etag, text=text, unreadable=True, row={
                'id': '%s/%s' % (self.book_id, filename),
                'book_id': self.book_id, 'filename': filename, 'etag': etag,
                'kind': 'unreadable', 'display_name': filename,
            })

    def _ingest(self, content: bytes) -> None:
        cards = {}
        total = 0
        for href, etag, text in iter_report_entries(content):
            filename = self._child_name(href)
            if filename is None:
                continue
            entry = self._entry_for(filename, etag, text)
            cards[filename] = entry
            total += entry.size
        self.cards = cards
        self.bytes_used = total
        self.loaded = True

    def _child_name(self, href: str):
        """The item's own name, or None if the href is not one of ours.

        Laundered rather than reduced to a basename: an href naming something
        under a sub-collection would otherwise come back as a bare file name
        and then be addressed directly inside this collection, which is a
        different resource entirely.
        """
        try:
            path = urls.normalize_href(href, self.path)
        except ValueError as error:
            logger.warning("Ignoring an item href from the server: %s", error)
            return None
        if not path.startswith(self.path):
            logger.warning("Ignoring an item href outside %s", self.path)
            return None
        remainder = path[len(self.path):]
        if not remainder or '/' in remainder:
            # Either the collection itself, or something nested in it.
            return None
        try:
            return urls.safe_filename(remainder)
        except ValueError as error:
            logger.warning("Ignoring an item name from the server: %s", error)
            return None

    def refresh(self, client, force: bool = False) -> None:
        """Bring the cache up to date, doing as little work as possible.

        Single-flight: a thread that finds the lock held waits for it, then
        finds the cache already fresh and returns without asking the server
        again. Without that, eight gunicorn threads would each run a full
        five-thousand-card REPORT after one change.
        """
        if not force and self._is_fresh():
            return

        with self.lock:
            # Re-checked inside the lock: whoever held it may have just done
            # the work this thread was about to repeat.
            if not force and self._is_fresh():
                return

            # The ctag is read *before* the cards, never after. Read before,
            # a collection that changes mid-read leaves a ctag older than the
            # data, so the next poll disagrees and re-reads: wasteful but
            # correct. Read after, it would leave a ctag newer than the data,
            # and the next poll would agree and serve a stale list for good.
            if self.supports_ctag:
                moved = self._ctag_moved(client)
                if moved is False and self.loaded and not force:
                    self.last_checked = time.time()
                    return

            if self.loaded and self.supports_sync is not False and self.sync_token:
                if self._apply_delta(client):
                    self.last_checked = time.time()
                    return

            logger.info("Reading %s in full", self.path)
            self._ingest(report_addressbook_query(
                client, urls.build_collection_url(self.path)))
            self._seed_token(client)
            self.last_checked = time.time()


    def _apply_delta(self, client) -> bool:
        """Fetch only what changed. False means read the collection in full.

        Belt and braces at the end: if the ctag moved but the delta reported
        nothing, the delta is not believed. A half-working sync-collection
        would otherwise leave the list quietly stale, which is the worst way
        for this to fail, because nothing errors.
        """
        answer = report_sync_collection(
            client, urls.build_collection_url(self.path), self.sync_token)
        if answer is None:
            self.sync_token = None
            return False

        changed, removed, token = answer
        if not token:
            return False

        names = [name for name in (self._child_name(href) for href in changed) if name]
        gone = [name for name in (self._child_name(href) for href in removed) if name]

        if not names and not gone:
            logger.info("%s moved but reported no changes; reading it in full.",
                        self.path)
            return False

        if names:
            base = urls.as_collection(self.path)
            hrefs = [base + name for name in names]
            for start in range(0, len(hrefs), MULTIGET_CHUNK):
                self._merge(report_multiget(
                    client, urls.build_collection_url(self.path),
                    hrefs[start:start + MULTIGET_CHUNK]))

        for name in gone:
            entry = self.cards.pop(name, None)
            if entry is not None:
                self.bytes_used -= entry.size
                self._remember(name, entry)

        self.sync_token = token
        logger.info("%s: %d changed, %d removed", self.path, len(names), len(gone))
        return True

    def _merge(self, content: bytes) -> None:
        """Apply the cards of a multiget onto what is already cached."""
        for href, etag, text in iter_report_entries(content):
            filename = self._child_name(href)
            if filename is None:
                continue
            previous = self.cards.get(filename)
            if previous is not None:
                self.bytes_used -= previous.size
                self._remember(filename, previous)
            entry = self._entry_for(filename, etag, text)
            self.cards[filename] = entry
            self.bytes_used += entry.size

    def _seed_token(self, client) -> None:
        """Ask for a token after a full read, so the next refresh can be a delta.

        An empty token returns the whole collection as well, which is wasteful
        here, but it is the only way to obtain one when PROPFIND did not report
        it, and it happens once per cold book rather than once per request.
        """
        if self.supports_sync is False:
            return
        answer = report_sync_collection(
            client, urls.build_collection_url(self.path), '')
        if answer is None:
            self.supports_sync = False
            return
        self.supports_sync = True
        self.sync_token = answer[2] or None

    def _is_fresh(self) -> bool:
        return (self.loaded
                and time.time() - self.last_checked < config.FRESH_WINDOW_SECONDS)

    def _ctag_moved(self, client) -> Optional[bool]:
        """True, False, or None when the server does not report a ctag."""
        response = client.propfind(urls.build_collection_url(self.path),
                                   PROPFIND_CTAGS, depth='0')
        if response.status_code != 207:
            return None
        for _href, element in iter_responses(parse_multistatus(response)):
            props = ok_props(element)
            if ADDRESSBOOK_TYPE not in _resource_types(props):
                continue
            node = props.get(qname('CS', 'getctag'))
            ctag = (node.text or '').strip() if node is not None else ''
            token = props.get(qname('D', 'sync-token'))
            if token is not None and token.text:
                self.sync_token = token.text.strip()
            if not ctag:
                self.supports_ctag = False
                return None
            if ctag == self.ctag:
                return False
            self.ctag = ctag
            return True
        return None

    # -- writing through ---------------------------------------------------

    def store(self, filename: str, etag: str, text: str) -> Optional[dict]:
        """Record a card this application just wrote.

        Only ever called with the ETag the server itself returned. A guessed
        ETag is a lost update, so a write that came back without one
        invalidates the entry instead (see forget).
        """
        if not etag:
            self.forget(filename)
            return None
        try:
            contact = contact_from_text(text)
        except ValueError:
            self.forget(filename)
            return None
        row = slim_row(self.book_id, filename, etag, contact)
        with self.lock:
            previous = self.cards.get(filename)
            if previous is not None:
                self.bytes_used -= previous.size
                self._remember(filename, previous)
            entry = CardEntry(etag=etag, text=text, row=row)
            self.cards[filename] = entry
            self.bytes_used += entry.size
            # The collection's ctag has moved, and the server has not said
            # what to. Clearing it costs one full re-read on the next refresh
            # past the freshness window, which is the price of never serving a
            # list that is missing a change another client made at the same
            # time as ours.
            self.ctag = None
        return row

    def forget(self, filename: str) -> None:
        """Drop one entry, so the next read fetches it again."""
        with self.lock:
            entry = self.cards.pop(filename, None)
            if entry is not None:
                self.bytes_used -= entry.size
            self.ctag = None
            self.last_checked = 0.0

    def invalidate(self) -> None:
        with self.lock:
            self.ctag = None
            self.last_checked = 0.0


def _resource_types(props: dict) -> set:
    node = props.get(qname('D', 'resourcetype'))
    return {child.tag for child in node} if node is not None else set()


class CacheStore:
    """Every account's book caches, bounded in bytes and evicted whole."""

    def __init__(self, limit_bytes: int = None):
        self._limit = limit_bytes or config.CARD_CACHE_BYTES
        self._lock = threading.Lock()
        self._books: OrderedDict = OrderedDict()

    def for_book(self, username: str, book) -> BookCache:
        key = (username, book.path)
        with self._lock:
            cache = self._books.get(key)
            if cache is None:
                cache = BookCache(path=book.path, book_id=book.book_id,
                                  ctag=book.ctag, sync_token=book.sync_token)
                self._books[key] = cache
            self._books.move_to_end(key)
            return cache

    def evict_if_needed(self) -> None:
        """Drop whole books, least recently used first, until under the bound.

        Evicting a whole book rather than individual cards keeps the index
        consistent: half an address book is worse than none of it, because the
        interface cannot tell which half it is missing.
        """
        with self._lock:
            while self._total() > self._limit and len(self._books) > 1:
                key, dropped = self._books.popitem(last=False)
                logger.info("Evicting %s from the card cache (%d bytes)",
                            key[1], dropped.bytes_used)

    def drop_account(self, username: str) -> None:
        with self._lock:
            for key in [k for k in self._books if k[0] == username]:
                del self._books[key]

    def _total(self) -> int:
        return sum(cache.bytes_used for cache in self._books.values())

    def stats(self) -> dict:
        with self._lock:
            return {
                'books': len(self._books),
                'cards': sum(len(cache.cards) for cache in self._books.values()),
                'bytes': self._total(),
                'limit_bytes': self._limit,
            }


CACHE = CacheStore()
