"""The card cache's own rules.

Three of them matter enough to pin: an ETag is never invented, a book is
evicted whole rather than in pieces, and eight threads finding the cache stale
at once cost one read of the server, not eight.
"""

import threading
import time

from app.carddav.discovery import Book, book_id_for
from app.carddav.sync import BookCache, CacheStore

PATH = '/alice/contacts/'


def card(uid='c1', fn='Ada Lovelace') -> str:
    return ('BEGIN:VCARD\r\nVERSION:3.0\r\nUID:%s\r\nFN:%s\r\n'
            'N:Lovelace;Ada;;;\r\nEND:VCARD\r\n' % (uid, fn))


def report(*cards, path=PATH) -> bytes:
    from xml.sax.saxutils import escape
    body = ''
    for filename, etag, text in cards:
        body += ('<D:response><D:href>%s%s</D:href><D:propstat><D:prop>'
                 '<D:getetag>%s</D:getetag><C:address-data>%s</C:address-data>'
                 '</D:prop><D:status>HTTP/1.1 200 OK</D:status>'
                 '</D:propstat></D:response>'
                 % (path, filename, escape(etag), escape(text)))
    return ('<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:" '
            'xmlns:C="urn:ietf:params:xml:ns:carddav">%s</D:multistatus>'
            % body).encode('utf-8')


NO_SYNC = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<D:error xmlns:D="DAV:"><D:valid-sync-token/></D:error>'
)


def sync_answer(cards, path=PATH, token='"sync-1"', removed=()):
    """A sync-collection multistatus: what changed, what went, the token."""
    body = ''
    for filename, etag, _text in cards:
        body += ('<D:response><D:href>%s%s</D:href><D:propstat><D:prop>'
                 '<D:getetag>%s</D:getetag></D:prop>'
                 '<D:status>HTTP/1.1 200 OK</D:status></D:propstat>'
                 '</D:response>' % (path, filename, etag))
    for filename in removed:
        body += ('<D:response><D:href>%s%s</D:href>'
                 '<D:status>HTTP/1.1 404 Not Found</D:status>'
                 '</D:response>' % (path, filename))
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<D:multistatus xmlns:D="DAV:">%s'
            '<D:sync-token>%s</D:sync-token></D:multistatus>'
            % (body, token)).encode('utf-8')


CTAG_BODY = ('<?xml version="1.0" encoding="utf-8"?>'
             '<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"'
             ' xmlns:CS="http://calendarserver.org/ns/">'
             '<D:response><D:href>%s</D:href><D:propstat><D:prop>'
             '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype>'
             '<CS:getctag>%%s</CS:getctag>'
             '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>'
             '</D:response></D:multistatus>' % PATH)


TOKEN_BODY = ('<?xml version="1.0" encoding="utf-8"?>'
              '<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">'
              '<D:response><D:href>%s</D:href><D:propstat><D:prop>'
              '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype>'
              '%%s'
              '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>'
              '</D:response></D:multistatus>' % PATH)


class FakeResponse:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content
        self.text = content.decode('utf-8', 'replace')
        self.headers = {}


class ScriptedClient:
    """Counts what it was asked, and can be made slow on purpose."""

    def __init__(self, cards=(), ctag='"v1"', report_delay=0.0, path=PATH,
                 sync=False):
        self.cards = cards or (('c1.vcf', '"e1"', card()),)
        self.ctag = ctag
        self.report_delay = report_delay
        self.path = path
        #: Most of these tests are about the ctag ladder, so the scripted
        #: server refuses sync-collection and the cache falls back to
        #: reading in full. The delta has its own tests.
        self.sync = sync
        #: The server's sync token as it stands, which moves on every change.
        self.current_token = '"sync-0"'
        #: Ctag checks, which are what the ladder is about.
        self.propfinds = 0
        #: Sync-token reads, which happen only before a full read.
        self.token_checks = 0
        self.reports = 0
        self.syncs = 0
        #: The body of every sync-collection asked, to see which token it sent.
        self.sync_bodies = []

    def propfind(self, url, body, depth='0'):
        if 'sync-token' in body:
            self.token_checks += 1
            token = ('<D:sync-token>%s</D:sync-token>' % self.current_token
                     if self.sync else '')
            return FakeResponse(207, (TOKEN_BODY % token).encode('utf-8'))
        self.propfinds += 1
        return FakeResponse(207, (CTAG_BODY % self.ctag).encode('utf-8'))

    def report(self, url, body, depth='1'):
        if 'sync-collection' in body:
            self.syncs += 1
            self.sync_bodies.append(body)
            if not self.sync:
                return FakeResponse(403, NO_SYNC.encode('utf-8'))
            return FakeResponse(207, sync_answer(self.cards, path=self.path))
        self.reports += 1
        if self.report_delay:
            time.sleep(self.report_delay)
        return FakeResponse(207, report(*self.cards, path=self.path))


def fresh_cache() -> BookCache:
    return BookCache(path=PATH, book_id=book_id_for(PATH))


# ---------------------------------------------------------------------------
# The refresh ladder
# ---------------------------------------------------------------------------

def test_a_cold_cache_reads_the_ctag_then_the_cards():
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    assert cache.loaded
    assert client.propfinds == 1
    assert client.reports == 1
    # Nothing is known about this server's deltas yet, so the token is
    # sought by the probe rather than by PROPFIND — and the probe is refused.
    assert client.token_checks == 0
    assert client.syncs == 1
    assert cache.supports_sync is False
    # Recorded, so the next poll has something to compare against.
    assert cache.ctag == '"v1"'


def test_an_unchanged_ctag_costs_no_read_of_the_cards():
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    cache.last_checked = 0
    cache.refresh(client)
    assert client.reports == 1
    assert client.propfinds == 2


def test_inside_the_freshness_window_nothing_is_asked_at_all():
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    cache.refresh(client)
    assert client.propfinds == 1


def test_a_refresh_that_fails_half_way_keeps_the_old_ctag():
    """Or the next check agrees with the server and the old cards stay for good."""
    from app.carddav.client import DavError

    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    assert cache.ctag == '"v1"'

    class Broken(ScriptedClient):
        def report(self, url, body, depth='1'):
            if 'sync-collection' not in body:
                raise DavError('Could not reach the CardDAV server.')
            return super().report(url, body, depth)

    broken = Broken(ctag='"v2"')
    cache.last_checked = 0
    try:
        cache.refresh(broken)
    except DavError:
        pass
    assert cache.ctag == '"v1"'

    # So the next attempt still sees a change, and reads it.
    client.ctag = '"v2"'
    cache.refresh(client)
    assert cache.ctag == '"v2"'
    assert client.reports == 2


# ---------------------------------------------------------------------------
# Opening one card
# ---------------------------------------------------------------------------

def test_opening_a_card_asks_the_server_nothing():
    """Not even the ctag, however long ago it was last checked.

    Radicale answers a ctag check by walking the whole book, so a check on
    every click was what made opening a contact slow. Nothing is written from
    a read without If-Match, and the poll keeps the cache current.
    """
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    asked = (client.propfinds, client.reports, client.syncs)

    cache.last_checked = 0          # long past the freshness window
    entry = cache.entry_for_read(client, 'c1.vcf')

    assert entry is not None and entry.etag == '"e1"'
    assert (client.propfinds, client.reports, client.syncs) == asked


def test_a_card_the_cache_has_not_heard_of_earns_one_check():
    """It may have been made elsewhere since the cache last looked."""
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)

    client.ctag = '"v2"'
    client.cards = client.cards + (('new.vcf', '"n1"', card('n1', 'Hedy Lamarr')),)
    cache.last_checked = 0
    entry = cache.entry_for_read(client, 'new.vcf')

    assert entry is not None and entry.etag == '"n1"'
    assert client.propfinds == 2


def test_a_missing_card_inside_the_window_costs_nothing():
    """So asking for names that do not exist cannot flood the server."""
    client = ScriptedClient()
    cache = fresh_cache()
    cache.refresh(client)
    for _ in range(20):
        assert cache.entry_for_read(client, 'nobody.vcf') is None
    assert client.propfinds == 1


def test_a_book_never_read_is_read_before_its_card_is_served():
    client = ScriptedClient()
    cache = fresh_cache()
    entry = cache.entry_for_read(client, 'c1.vcf')
    assert entry is not None
    assert client.reports == 1


def test_a_server_with_no_ctag_is_simply_read_each_time():
    class NoCtag(ScriptedClient):
        def propfind(self, url, body, depth='0'):
            self.propfinds += 1
            body_without = CTAG_BODY % ''
            return FakeResponse(207, body_without.replace(
                '<CS:getctag></CS:getctag>', '').encode('utf-8'))

    client = NoCtag()
    cache = fresh_cache()
    cache.refresh(client)
    assert cache.supports_ctag is False
    cache.last_checked = 0
    cache.refresh(client)
    # Correct, just chattier: two reads, and never a stale list.
    assert client.reports == 2


# ---------------------------------------------------------------------------
# Single flight
# ---------------------------------------------------------------------------

def test_eight_threads_finding_it_stale_cost_one_read():
    """Without this, every gunicorn thread runs its own full REPORT.

    On a five-thousand-card book that is the difference between one read and
    eight after a single change.
    """
    client = ScriptedClient(report_delay=0.05)
    cache = fresh_cache()

    threads = [threading.Thread(target=cache.refresh, args=(client,))
               for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert cache.loaded
    assert client.reports == 1


# ---------------------------------------------------------------------------
# Writing through
# ---------------------------------------------------------------------------

def test_a_write_is_recorded_under_the_etag_the_server_returned():
    cache = fresh_cache()
    cache.refresh(ScriptedClient())
    row = cache.store('c1.vcf', '"e2"', card(fn='Ada Byron'))
    assert row['display_name'] == 'Ada Byron'
    assert cache.entry('c1.vcf').etag == '"e2"'


def test_a_write_that_came_back_without_an_etag_invalidates_instead():
    """A guessed ETag is a lost update, so there is no guessing."""
    cache = fresh_cache()
    cache.refresh(ScriptedClient())
    assert cache.store('c1.vcf', '', card(fn='Ada Byron')) is None
    assert cache.entry('c1.vcf') is None
    assert cache.last_checked == 0.0


def test_a_write_clears_the_ctag_so_the_next_refresh_re_reads():
    cache = fresh_cache()
    cache.refresh(ScriptedClient())
    cache.store('c1.vcf', '"e2"', card(fn='Ada Byron'))
    # The collection's ctag has moved and the server did not say what to.
    assert cache.ctag is None


def test_forgetting_one_card_leaves_the_rest():
    cache = fresh_cache()
    cache.refresh(ScriptedClient(cards=(
        ('c1.vcf', '"e1"', card('c1')),
        ('c2.vcf', '"e2"', card('c2', 'Grace Hopper')),
    )))
    cache.forget('c1.vcf')
    assert cache.entry('c1.vcf') is None
    assert cache.entry('c2.vcf') is not None


# ---------------------------------------------------------------------------
# Unreadable cards
# ---------------------------------------------------------------------------

def test_an_unreadable_card_is_kept_whole_and_counted():
    cache = fresh_cache()
    cache.refresh(ScriptedClient(cards=(
        ('c1.vcf', '"e1"', card()),
        ('bad.vcf', '"b1"', 'BEGIN:VCARD\r\nnot a vCard\r\n'),
    )))
    assert cache.unreadable_count == 1
    # Its bytes are still there, so an export writes it out untouched.
    assert 'not a vCard' in cache.entry('bad.vcf').text
    assert cache.entry('bad.vcf').unreadable is True
    # And it is not one of the contacts.
    assert [row['filename'] for row in cache.rows()] == ['c1.vcf']


def test_an_item_href_the_server_should_not_have_sent_is_ignored():
    cache = fresh_cache()
    cache.refresh(ScriptedClient(cards=(
        # Not in normal form: resolving it is how a traversal gets through.
        ('../escape.vcf', '"e1"', card()),
        # Nested. Reduced to its basename it would be addressed as a direct
        # child of this collection, which is a different resource.
        ('sub/nested.vcf', '"e2"', card()),
        ('c1.vcf', '"e3"', card()),
    )))
    assert sorted(cache.cards) == ['c1.vcf']


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------

def book(path: str) -> Book:
    return Book(book_id=book_id_for(path), path=path, display_name=path)


def test_two_sessions_of_one_account_share_a_cache():
    store = CacheStore()
    first = store.for_book('alice', book(PATH))
    second = store.for_book('alice', book(PATH))
    assert first is second


def test_two_accounts_do_not():
    store = CacheStore()
    assert store.for_book('alice', book(PATH)) is not store.for_book('bob', book(PATH))


def test_eviction_drops_a_whole_book_not_half_of_one():
    """Half an address book is worse than none of it.

    The interface cannot tell which half is missing, so it would show a
    confidently wrong list rather than a loading state.
    """
    store = CacheStore(limit_bytes=4000)
    old = store.for_book('alice', book('/alice/a/'))
    old.refresh(ScriptedClient(path='/alice/a/', cards=tuple(
        ('c%d.vcf' % n, '"e%d"' % n, card('c%d' % n)) for n in range(20))))
    recent = store.for_book('alice', book('/alice/b/'))
    recent.refresh(ScriptedClient(path='/alice/b/'))

    store.evict_if_needed()
    stats = store.stats()

    # The older, larger book went entirely; the recent one is untouched.
    assert stats['books'] == 1
    assert store.for_book('alice', book('/alice/b/')).loaded is True


def test_signing_out_of_one_account_leaves_the_other_alone():
    store = CacheStore()
    store.for_book('alice', book(PATH))
    store.for_book('bob', book(PATH))
    store.drop_account('alice')
    assert store.stats()['books'] == 1


def test_the_stats_report_what_the_cache_costs():
    store = CacheStore()
    cache = store.for_book('alice', book(PATH))
    cache.refresh(ScriptedClient())
    stats = store.stats()
    assert stats['cards'] == 1
    assert stats['bytes'] > 0
    assert stats['limit_bytes'] > 0
