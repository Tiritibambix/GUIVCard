"""The delta rung of the refresh ladder.

The failure mode this guards against is the quiet one: a sync-collection that
half works, reports nothing, and leaves the list stale for good because
nothing errored. So a delta is only ever believed when it agrees with the ctag,
and a token is only ever used when the server gave us one.
"""

import pytest

from app.carddav.discovery import book_id_for
from app.carddav.report import parse_sync_collection
from app.carddav.sync import BookCache
from tests.test_cache import (
    CTAG_BODY,
    NO_SYNC,
    FakeResponse,
    card,
    report,
    sync_answer,
)

PATH = '/alice/contacts/'


class SyncingClient:
    """A server that speaks sync-collection, and counts what it was asked."""

    def __init__(self, cards, ctag='"v1"', token='"s1"', removed=(),
                 refuse_token=False, empty_delta=False):
        self.cards = cards
        self.ctag = ctag
        self.token = token
        self.removed = removed
        self.refuse_token = refuse_token
        self.empty_delta = empty_delta
        self.queries = 0
        self.syncs = 0
        self.multigets = 0
        self.asked_for = []

    def propfind(self, url, body, depth='0'):
        return FakeResponse(207, (CTAG_BODY % self.ctag).encode('utf-8'))

    def report(self, url, body, depth='1'):
        if 'sync-collection' in body:
            self.syncs += 1
            if self.refuse_token:
                return FakeResponse(403, NO_SYNC.encode('utf-8'))
            cards = () if self.empty_delta else self.cards
            removed = () if self.empty_delta else self.removed
            return FakeResponse(207, sync_answer(cards, path=PATH,
                                                 token=self.token,
                                                 removed=removed))
        if 'addressbook-multiget' in body:
            self.multigets += 1
            wanted = [line for line in body.split('\n') if '<D:href>' in line]
            self.asked_for.append(len(wanted))
            names = [line.split('>')[1].split('<')[0].rsplit('/', 1)[-1]
                     for line in wanted]
            chosen = [entry for entry in self.cards if entry[0] in names]
            return FakeResponse(207, report(*chosen, path=PATH))
        self.queries += 1
        return FakeResponse(207, report(*self.cards, path=PATH))


def fresh() -> BookCache:
    return BookCache(path=PATH, book_id=book_id_for(PATH))


ONE = (('c1.vcf', '"e1"', card('c1')),)
TWO = ONE + (('c2.vcf', '"e2"', card('c2', 'Grace Hopper')),)


# ---------------------------------------------------------------------------
# Acquiring a token
# ---------------------------------------------------------------------------

def test_a_full_read_asks_for_a_token_so_the_next_refresh_can_be_a_delta():
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)
    assert cache.supports_sync is True
    assert cache.sync_token == '"s1"'


def test_a_server_that_refuses_is_not_asked_again():
    client = SyncingClient(ONE, refuse_token=True)
    cache = fresh()
    cache.refresh(client)
    assert cache.supports_sync is False
    cache.last_checked = 0
    cache.ctag = None
    cache.refresh(client)
    # One attempt in total, not one per refresh.
    assert client.syncs == 1


# ---------------------------------------------------------------------------
# Using it
# ---------------------------------------------------------------------------

def test_a_change_costs_a_delta_and_one_card_not_the_whole_book():
    client = SyncingClient(TWO)
    cache = fresh()
    cache.refresh(client)
    queries_after_load = client.queries

    client.cards = (('c1.vcf', '"e1b"', card('c1', 'Ada Byron')),) + TWO[1:]
    client.ctag = '"v2"'
    client.token = '"s2"'
    client.removed = ()
    cache.last_checked = 0
    # Only the changed card comes back in the delta.
    client.cards = (('c1.vcf', '"e1b"', card('c1', 'Ada Byron')),)
    cache.refresh(client)

    assert client.queries == queries_after_load      # no full read
    assert client.multigets == 1
    assert cache.entry('c1.vcf').etag == '"e1b"'
    # And the card the delta did not mention is still there.
    assert cache.entry('c2.vcf').etag == '"e2"'
    assert cache.sync_token == '"s2"'


def test_a_removal_reaches_the_cache():
    client = SyncingClient(TWO)
    cache = fresh()
    cache.refresh(client)

    client.cards = ()
    client.removed = ('c2.vcf',)
    client.ctag = '"v2"'
    client.token = '"s2"'
    cache.last_checked = 0
    cache.refresh(client)

    assert cache.entry('c2.vcf') is None
    assert cache.entry('c1.vcf') is not None


def test_a_large_delta_is_fetched_in_chunks():
    many = tuple(('c%d.vcf' % n, '"e%d"' % n, card('c%d' % n)) for n in range(250))
    client = SyncingClient(many)
    cache = fresh()
    cache.refresh(client)

    client.ctag = '"v2"'
    client.token = '"s2"'
    cache.last_checked = 0
    cache.refresh(client)

    # A 250-card delta must not build one enormous request body.
    assert client.multigets == 3
    assert max(client.asked_for) <= 100


# ---------------------------------------------------------------------------
# Not believing it
# ---------------------------------------------------------------------------

def test_a_delta_that_disagrees_with_the_ctag_is_not_believed():
    """The quiet failure this is built to prevent.

    The ctag moved, so something changed. A delta reporting nothing is either
    broken or lying, and trusting it would serve a stale list for good.
    """
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)
    before = client.queries

    client.empty_delta = True
    client.ctag = '"v2"'
    cache.last_checked = 0
    cache.refresh(client)

    assert client.queries == before + 1          # read in full instead


def test_a_refused_token_falls_back_and_forgets_it():
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)
    before = client.queries

    # Radicale prunes old tokens; this is normal rather than exceptional.
    client.refuse_token = True
    client.ctag = '"v2"'
    cache.last_checked = 0
    cache.refresh(client)

    assert client.queries == before + 1
    assert cache.supports_sync is False


def test_an_unchanged_ctag_still_costs_nothing_at_all():
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)
    before = (client.queries, client.syncs, client.multigets)

    cache.last_checked = 0
    cache.refresh(client)

    # The ctag has not moved, so neither the delta nor a read is needed.
    assert (client.queries, client.syncs, client.multigets) == before


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def test_a_removal_is_told_apart_from_a_change():
    body = sync_answer(ONE, path=PATH, token='"s9"', removed=('gone.vcf',))
    changed, removed, token = parse_sync_collection(body)
    assert changed == ['/alice/contacts/c1.vcf']
    assert removed == ['/alice/contacts/gone.vcf']
    assert token == '"s9"'


def test_unparseable_xml_is_an_upstream_failure():
    from app.carddav.client import DavError
    with pytest.raises(DavError):
        parse_sync_collection(b'<not xml')


# ---------------------------------------------------------------------------
# The version a conflict needs to look back at
# ---------------------------------------------------------------------------

def test_the_version_a_write_replaced_is_remembered():
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)

    cache.store('c1.vcf', '"e2"', card('c1', 'Ada Byron'))

    # The text the person started from, which is what tells a conflict apart
    # from a collision.
    assert 'Ada Lovelace' in cache.base_for('c1.vcf', '"e1"')
    assert 'Ada Byron' in cache.base_for('c1.vcf', '"e2"')


def test_only_the_last_two_versions_are_kept():
    client = SyncingClient(ONE)
    cache = fresh()
    cache.refresh(client)
    for index in range(5):
        cache.store('c1.vcf', '"v%d"' % index, card('c1', 'Name %d' % index))

    kept = [key for key in cache.prev if key[0] == 'c1.vcf']
    assert len(kept) == 2


def test_a_version_too_old_to_remember_is_simply_absent():
    cache = fresh()
    assert cache.base_for('c1.vcf', '"ancient"') is None
