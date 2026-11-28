"""Discovery against canned server answers.

The rule these tests exist to defend: resourcetype is the only property
discovery may depend on, and a *missing* property must never narrow what the
user can do. A server that does not report current-user-privilege-set leaves
read_only unknown, and one that does not report supported-report-set leaves
sync unprobed — not unsupported.

Radicale's real answers are checked at step 12, against a real Radicale.
"""

import pytest

from app import config
from app.carddav import discovery
from app.carddav.client import DavError


def multistatus(*responses) -> bytes:
    body = ''.join(responses)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"'
        ' xmlns:CS="http://calendarserver.org/ns/"'
        ' xmlns:ICAL="http://apple.com/ns/ical/">'
        + body +
        '</D:multistatus>'
    ).encode('utf-8')


def response(href: str, props: str, status: str = 'HTTP/1.1 200 OK',
             refused: str = '') -> str:
    extra = ''
    if refused:
        extra = ('<D:propstat><D:prop>%s</D:prop>'
                 '<D:status>HTTP/1.1 403 Forbidden</D:status></D:propstat>' % refused)
    return ('<D:response><D:href>%s</D:href>'
            '<D:propstat><D:prop>%s</D:prop><D:status>%s</D:status></D:propstat>'
            '%s</D:response>' % (href, props, status, extra))


ADDRESSBOOK = '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype>'
PLAIN_COLLECTION = '<D:resourcetype><D:collection/></D:resourcetype>'
CALENDAR = ('<D:resourcetype><D:collection/>'
            '<CAL:calendar xmlns:CAL="urn:ietf:params:xml:ns:caldav"/>'
            '</D:resourcetype>')

PRINCIPAL_ROOT = multistatus(response('/alice/', (
    PLAIN_COLLECTION
    + '<D:current-user-principal><D:href>/alice/</D:href></D:current-user-principal>'
    + '<C:addressbook-home-set><D:href>/alice/</D:href></C:addressbook-home-set>'
)))


class FakeResponse:
    def __init__(self, status_code, content=b''):
        self.status_code = status_code
        self.content = content
        self.text = content.decode('utf-8', 'replace')
        self.headers = {}


class FakeClient:
    """Answers PROPFIND from a script, and records what was asked."""

    def __init__(self, principal=PRINCIPAL_ROOT, books=None, home_set=None,
                 ctags=None, status=207):
        self._principal = principal
        self._books = books
        self._home_set = home_set
        self._ctags = ctags
        self._status = status
        self.calls = []
        self.request_count = 0

    def propfind(self, url, body, depth='0'):
        self.request_count += 1
        self.calls.append((url, depth))
        if 'current-user-principal' in body:
            return FakeResponse(self._status, self._principal)
        if 'getctag' in body and 'displayname' not in body:
            return FakeResponse(207, self._ctags if self._ctags is not None
                                else multistatus())
        if 'addressbook-home-set' in body and 'resourcetype' not in body:
            return FakeResponse(207, self._home_set if self._home_set is not None
                                else multistatus())
        return FakeResponse(207, self._books if self._books is not None
                            else multistatus())


# ---------------------------------------------------------------------------
# The happy path
# ---------------------------------------------------------------------------

RICH_BOOKS = multistatus(
    response('/alice/', PLAIN_COLLECTION),
    response('/alice/contacts/',
             ADDRESSBOOK
             + '<D:displayname>Personal</D:displayname>'
             + '<CS:getctag>"ctag-1"</CS:getctag>'
             + '<D:sync-token>http://radicale.org/ns/sync/42</D:sync-token>'
             + '<ICAL:calendar-color>#4F8EF7FF</ICAL:calendar-color>'
             + '<D:current-user-privilege-set>'
               '<D:privilege><D:read/></D:privilege>'
               '<D:privilege><D:write/></D:privilege>'
               '</D:current-user-privilege-set>'
             + '<D:supported-report-set><D:supported-report><D:report>'
               '<D:sync-collection/></D:report></D:supported-report>'
               '</D:supported-report-set>'),
    response('/alice/work/', ADDRESSBOOK + '<D:displayname>Work</D:displayname>'),
    response('/alice/calendar/', CALENDAR + '<D:displayname>Agenda</D:displayname>'),
)


def test_discovery_finds_the_address_books_and_nothing_else():
    found = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    assert [book.display_name for book in found.books] == ['Personal', 'Work']
    assert found.home_path == '/alice/'
    assert found.scope == 'discover'


def test_a_calendar_is_not_an_address_book():
    found = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    assert all('calendar' not in book.path for book in found.books)


def test_the_reported_properties_are_carried_through():
    found = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    book = found.by_id(discovery.book_id_for('/alice/contacts/'))
    assert book.ctag == '"ctag-1"'
    assert book.sync_token == 'http://radicale.org/ns/sync/42'
    # Alpha is dropped rather than passed on in two possible lengths.
    assert book.color == '#4f8ef7'
    assert book.read_only is False
    assert book.supports_sync is True


def test_a_book_id_is_stable_across_runs():
    first = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    second = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    assert [b.book_id for b in first.books] == [b.book_id for b in second.books]
    # Which is what lets the interface remember a book's colour and visibility.
    assert first.books[0].book_id == discovery.book_id_for(first.books[0].path)


# ---------------------------------------------------------------------------
# An impoverished server
# ---------------------------------------------------------------------------

BARE_BOOKS = multistatus(
    response('/alice/plain/', ADDRESSBOOK),
)


def test_a_missing_privilege_set_leaves_write_access_unknown():
    found = discovery.discover(FakeClient(books=BARE_BOOKS), 'alice')
    book = found.books[0]
    # Not True. Hiding the edit controls because a server stayed quiet would be
    # worse than showing them and reporting the first 403.
    assert book.read_only is None


def test_a_missing_supported_report_set_leaves_sync_unprobed():
    found = discovery.discover(FakeClient(books=BARE_BOOKS), 'alice')
    assert found.books[0].supports_sync is None


def test_a_missing_ctag_is_simply_absent():
    found = discovery.discover(FakeClient(books=BARE_BOOKS), 'alice')
    assert found.books[0].ctag is None
    assert found.books[0].sync_token is None


def test_a_book_with_no_displayname_is_named_after_its_path():
    found = discovery.discover(FakeClient(books=BARE_BOOKS), 'alice')
    assert found.books[0].display_name == 'plain'


def test_a_description_stands_in_for_a_missing_displayname():
    books = multistatus(response('/alice/b/', ADDRESSBOOK
                                 + '<C:addressbook-description>Colleagues'
                                   '</C:addressbook-description>'))
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert found.books[0].display_name == 'Colleagues'


def test_a_refused_property_is_not_read_as_a_value():
    books = multistatus(response(
        '/alice/b/', ADDRESSBOOK + '<D:displayname>Kept</D:displayname>',
        refused='<ICAL:calendar-color/>'))
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert found.books[0].display_name == 'Kept'
    assert found.books[0].color is None


def test_a_read_only_collection_is_reported_as_one():
    books = multistatus(response('/alice/shared/', ADDRESSBOOK
                                 + '<D:current-user-privilege-set>'
                                   '<D:privilege><D:read/></D:privilege>'
                                   '</D:current-user-privilege-set>'))
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert found.books[0].read_only is True


def test_supported_report_set_without_sync_collection_means_no_sync():
    books = multistatus(response('/alice/b/', ADDRESSBOOK
                                 + '<D:supported-report-set><D:supported-report>'
                                   '<D:report><D:addressbook-query/></D:report>'
                                   '</D:supported-report></D:supported-report-set>'))
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert found.books[0].supports_sync is False


# ---------------------------------------------------------------------------
# Hostile or confused answers
# ---------------------------------------------------------------------------

def test_an_href_on_another_host_is_ignored():
    books = multistatus(
        response('http://evil.example/alice/book/', ADDRESSBOOK),
        response('/alice/good/', ADDRESSBOOK),
    )
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert [book.path for book in found.books] == ['/alice/good/']


def test_an_href_outside_the_home_set_is_ignored():
    books = multistatus(
        response('/bob/book/', ADDRESSBOOK),
        response('/alice/good/', ADDRESSBOOK),
    )
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert [book.path for book in found.books] == ['/alice/good/']


def test_a_duplicate_href_yields_one_book():
    books = multistatus(
        response('/alice/book/', ADDRESSBOOK),
        response('/alice/book/', ADDRESSBOOK),
    )
    found = discovery.discover(FakeClient(books=books), 'alice')
    assert len(found.books) == 1


def test_a_401_is_an_authentication_failure_not_a_server_error():
    client = FakeClient(status=401)
    with pytest.raises(discovery.AuthenticationFailed):
        discovery.discover(client, 'alice')


def test_a_failed_listing_is_a_dav_error():
    class Failing(FakeClient):
        def propfind(self, url, body, depth='0'):
            if 'current-user-principal' in body:
                return FakeResponse(207, PRINCIPAL_ROOT)
            return FakeResponse(500, b'boom')

    with pytest.raises(DavError):
        discovery.discover(Failing(), 'alice')


# ---------------------------------------------------------------------------
# Falling back
# ---------------------------------------------------------------------------

NO_PRINCIPAL = multistatus(response('/alice/', PLAIN_COLLECTION))


def test_without_a_principal_the_configured_path_is_the_home():
    found = discovery.discover(FakeClient(principal=NO_PRINCIPAL,
                                          books=BARE_BOOKS), 'alice')
    assert found.home_path == '/alice/'
    assert any('no current-user-principal' in note for note in found.notes)


def test_a_configured_url_naming_a_collection_says_so_but_keeps_going():
    principal = multistatus(response('/alice/', (
        ADDRESSBOOK
        + '<D:current-user-principal><D:href>/alice/</D:href>'
          '</D:current-user-principal>'
        + '<C:addressbook-home-set><D:href>/alice/</D:href>'
          '</C:addressbook-home-set>')))
    found = discovery.discover(FakeClient(principal=principal,
                                          books=RICH_BOOKS), 'alice')
    assert len(found.books) == 2
    assert any('CARDDAV_SCOPE=single' in note for note in found.notes)


def test_a_configured_collection_with_no_books_under_it_pins_itself():
    principal = multistatus(response('/alice/', (
        ADDRESSBOOK
        + '<D:current-user-principal><D:href>/alice/</D:href>'
          '</D:current-user-principal>')))
    found = discovery.discover(FakeClient(principal=principal,
                                          books=multistatus()), 'alice')
    assert found.scope == 'single'
    assert len(found.books) == 1


def test_scope_single_pins_the_configured_collection(monkeypatch):
    monkeypatch.setattr(config, 'CARDDAV_SCOPE', 'single')
    found = discovery.discover(FakeClient(books=RICH_BOOKS), 'alice')
    assert found.scope == 'single'
    assert [book.path for book in found.books] == ['/alice/']


# ---------------------------------------------------------------------------
# Colour and the ctag poll
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('raw, expected', [
    ('#4F8EF7', '#4f8ef7'),
    ('4f8ef7', '#4f8ef7'),
    ('#4F8EF7FF', '#4f8ef7'),
    ('  #abcdef  ', '#abcdef'),
    ('red', None),
    ('#abc', None),
    ('', None),
    (None, None),
])
def test_colour_is_normalised_or_dropped(raw, expected):
    assert discovery.normalize_color(raw) == expected


def test_the_ctag_poll_reports_every_book_in_one_request():
    ctags = multistatus(
        response('/alice/contacts/', ADDRESSBOOK + '<CS:getctag>"c2"</CS:getctag>'),
        response('/alice/work/', ADDRESSBOOK + '<CS:getctag>"w9"</CS:getctag>'),
    )
    client = FakeClient(books=RICH_BOOKS, ctags=ctags)
    found = discovery.discover(client, 'alice')
    before = client.request_count

    state = discovery.refresh_ctags(client, found)

    assert client.request_count == before + 1
    assert state[discovery.book_id_for('/alice/contacts/')]['ctag'] == '"c2"'
    assert state[discovery.book_id_for('/alice/work/')]['ctag'] == '"w9"'
