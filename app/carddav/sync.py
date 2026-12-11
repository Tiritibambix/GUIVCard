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
from .discovery import PROPFIND_CTAGS, PROPFIND_SYNC_TOKEN, ADDRESSBOOK_TYPE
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

    def entry_for_read(self, client, filename: str) -> Optional[CardEntry]:
        """One card, for showing, without asking the server unless it must.

        Opening a contact used to check the book's ctag first, and Radicale
        answers that by walking the whole collection: on a 600-card book every
        click waited 165 ms or more for it, plus the round trip, before the
        card appeared. A read does not need that. It does no harm by being a
        few seconds old, because nothing is ever written without If-Match: a
        save made from a stale view answers 409 and offers the merge, which is
        what the merge is for. Nor does the view stay stale: the 30-second
        poll notices a change, and the list reload that follows brings this
        cache up to date.

        Only two things still reach the server: a book never read, and a card
        the cache has not heard of, which may have been made elsewhere since
        it last looked. That second check keeps to the freshness window, so a
        stream of requests for names that do not exist cannot become a stream
        of requests to Radicale.
        """
        if not self.loaded:
            self.refresh(client)
        entry = self.entry(filename)
        if entry is None:
            self.refresh(client)
            entry = self.entry(filename)
        return entry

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
            #
            # For the same reason it is only *recorded* once the cards are in.
            # A refresh that fails half-way must leave the old ctag behind;
            # otherwise the next check agrees with the server, and the cards
            # that were never read are served as current until something else
            # happens to change.
            ctag = self._current_ctag(client) if self.supports_ctag else None
            if ctag is not None and ctag == self.ctag and self.loaded and not force:
                self.last_checked = time.time()
                return

            delta_possible = (self.loaded and self.supports_sync is not False
                              and bool(self.sync_token))
            if not (delta_possible and self._apply_delta(client)):
                self._read_in_full(client)

            if ctag is not None:
                self.ctag = ctag
            self.last_checked = time.time()

    def _read_in_full(self, client) -> None:
        """Every card, with a sync token taken first so the next read is a delta.

        The token comes before the cards for the same reason the ctag does. A
        card changed between the two then turns up again in the next delta,
        which costs one card fetched twice. Taken after, the change would be
        covered by a token newer than the cards, and never fetched at all.

        Once the server is known to speak sync-collection, the token is a
        PROPFIND away. Until then it is obtained by the probe, which is what
        finds out.
        """
        token = None
        if self.supports_sync is True:
            token = self._current_token(client)
        if token is None and self.supports_sync is not False:
            token = self._probe_token(client)

        logger.info("Reading %s in full", self.path)
        self._ingest(report_addressbook_query(
            client, urls.build_collection_url(self.path)))
        if token:
            self.sync_token = token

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

    def _probe_token(self, client) -> Optional[str]:
        """A token from a sync-collection with an empty one, and the verdict.

        This is how a server's support for deltas is found out, once per book.
        It is the expensive way to get a token — an empty token answers with
        every card's href and ETag, only for them to be thrown away — which is
        why it is not how a token is obtained afterwards.
        """
        answer = report_sync_collection(
            client, urls.build_collection_url(self.path), '')
        if answer is None:
            self.supports_sync = False
            return None
        self.supports_sync = True
        return answer[2] or None

    def _is_fresh(self) -> bool:
        return (self.loaded
                and time.time() - self.last_checked < config.FRESH_WINDOW_SECONDS)

    def _current_ctag(self, client) -> Optional[str]:
        """The book's ctag as the server has it now, or None if it will not say.

        It used to read the sync token in the same request and store it on the
        spot, which is what broke every delta: by the time the delta was asked
        for, the token in hand was the server's newest, 'what changed since
        now' was always nothing, and the guard against a half-working server
        then read the whole book. One card edited on a phone cost a full read.
        Our token now moves only when we have the cards it describes.
        """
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
            if not ctag:
                self.supports_ctag = False
                return None
            return ctag
        return None

    def _current_token(self, client) -> Optional[str]:
        """The book's sync token as the server has it now, or None."""
        response = client.propfind(urls.build_collection_url(self.path),
                                   PROPFIND_SYNC_TOKEN, depth='0')
        if response.status_code != 207:
            return None
        for _href, element in iter_responses(parse_multistatus(response)):
            props = ok_props(element)
            if ADDRESSBOOK_TYPE not in _resource_types(props):
                continue
            node = props.get(qname('D', 'sync-token'))
            if node is None or not (node.text or '').strip():
                return None
            return node.text.strip()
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
                # No ctag yet: one is recorded only alongside the cards it
                # describes, and this cache has read none.
                cache = BookCache(path=book.path, book_id=book.book_id,
                                  sync_token=book.sync_token,
                                  supports_sync=book.supports_sync)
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
