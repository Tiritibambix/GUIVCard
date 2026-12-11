"""The contact index, one card, and the photos.

What these defend: the index never carries a photo, the cache does as little
work as it can get away with, a card this application cannot read is still
counted and still exported rather than quietly disappearing, and photo bytes
are never served under a guessed content type.
"""

import base64
import io

import pytest
import requests_mock
from PIL import Image

from app.carddav import discovery
from app.carddav.sync import CACHE
from app.sessions import SESSIONS
from app.vcard.photo import THUMBNAILS
from tests.test_api_session import BOOKS, authenticated, dav
from tests.test_discovery import multistatus

CONTACTS_BOOK = discovery.book_id_for('/alice/contacts/')

#: vCard's line ending, spelled out because a bare '\n' in a fixture is the
#: kind of thing a server quietly refuses.
CRLF = '\r\n'

NO_SYNC = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<D:error xmlns:D="DAV:"><D:valid-sync-token/></D:error>'
)


def jpeg_bytes(width=600, height=400, colour=(10, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), colour).save(buffer, format='JPEG')
    return buffer.getvalue()


def card(uid='c1', fn='Ada Lovelace', extra=''):
    lines = ['BEGIN:VCARD', 'VERSION:3.0', 'UID:%s' % uid, 'FN:%s' % fn,
             'N:%s;%s;;;' % (fn.split()[-1], fn.split()[0])]
    if extra:
        lines += extra.strip().split('\n')
    lines += ['END:VCARD']
    return '\r\n'.join(lines) + '\r\n'


def report(*cards) -> bytes:
    """An addressbook-query multistatus holding the given (filename, etag, text)."""
    from xml.sax.saxutils import escape
    body = ''
    for filename, etag, text in cards:
        body += (
            '<D:response><D:href>/alice/contacts/%s</D:href><D:propstat><D:prop>'
            '<D:getetag>%s</D:getetag>'
            '<C:address-data>%s</C:address-data>'
            '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
            % (filename, escape(etag), escape(text))
        )
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<D:multistatus xmlns:D="DAV:" '
            'xmlns:C="urn:ietf:params:xml:ns:carddav">%s</D:multistatus>' % body
            ).encode('utf-8')


PHOTO_CARD = card('c2', 'Grace Hopper', extra=(
    'PHOTO;ENCODING=b;TYPE=JPEG:' + base64.b64encode(jpeg_bytes()).decode('ascii')))

LABELLED_CARD = card('c3', 'Alan Turing', extra=(
    'ORG:Bletchley Park\n'
    'EMAIL;TYPE=WORK:alan@example.org\n'
    'TEL;TYPE=CELL:+44700900000\n'
    'CATEGORIES:Friends,Favorites\n'
    'NICKNAME:Prof'))

GROUP_CARD = ('BEGIN:VCARD\r\nVERSION:3.0\r\nUID:g1\r\nFN:Family\r\n'
              'X-ADDRESSBOOKSERVER-KIND:group\r\n'
              'X-ADDRESSBOOKSERVER-MEMBER:urn:uuid:c1\r\nEND:VCARD\r\n')

DEFAULT_CARDS = (
    ('c1.vcf', '"e1"', card()),
    ('c2.vcf', '"e2"', PHOTO_CARD),
    ('c3.vcf', '"e3"', LABELLED_CARD),
    ('g1.vcf', '"g1"', GROUP_CARD),
)


def dav_with(*cards, ctag='"book-1"'):
    """A mocker answering discovery, the ctag poll and the REPORT."""
    content = report(*cards)
    ctag_body = multistatus(
        '<D:response><D:href>/alice/contacts/</D:href><D:propstat><D:prop>'
        '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype>'
        '<CS:getctag>%s</CS:getctag>'
        '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
        % ctag)

    def propfind(request, context):
        body = request.body or b''
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        context.status_code = 207
        if 'current-user-principal' in body:
            from tests.test_api_session import PRINCIPAL_ROOT
            return PRINCIPAL_ROOT
        if 'getctag' in body and 'displayname' not in body:
            return ctag_body
        return BOOKS

    def answer_report(request, context):
        body = (request.body or b'')
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        if 'sync-collection' in body:
            # These tests are about the ctag ladder; the delta has its own.
            context.status_code = 403
            return NO_SYNC
        context.status_code = 207
        return content

    mocker = requests_mock.Mocker()
    mocker.register_uri('PROPFIND', requests_mock.ANY, content=propfind)
    mocker.register_uri('REPORT', requests_mock.ANY, content=answer_report)
    return mocker


@pytest.fixture
def client():
    from app.app import app as flask_app
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    with flask_app.test_client() as test_client:
        yield test_client
    SESSIONS._sessions.clear()
    CACHE.drop_account('alice')
    THUMBNAILS.clear()


def signed_in(client):
    return authenticated(client)


def get_index(client, **params):
    query = '&'.join('%s=%s' % item for item in params.items())
    path = '/api/books/%s/contacts' % CONTACTS_BOOK
    if query:
        path += '?' + query
    with dav_with(*DEFAULT_CARDS):
        return client.get(path)


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

def test_the_index_lists_the_people_and_counts_the_groups(client):
    signed_in(client)
    body = get_index(client).get_json()
    assert [row['display_name'] for row in body['contacts']] == [
        'Grace Hopper', 'Ada Lovelace', 'Alan Turing']   # Hopper, Lovelace, Turing
    assert body['count'] == 3
    assert body['group_count'] == 1


def test_a_group_card_is_not_a_contact(client):
    signed_in(client)
    body = get_index(client).get_json()
    assert all(row['kind'] == 'individual' for row in body['contacts'])
    assert 'Family' not in [row['display_name'] for row in body['contacts']]


def test_the_index_never_carries_a_photo(client):
    """The whole point of a slim index.

    A card with a photo is tens of kilobytes of base64; inline, a large book
    becomes tens of megabytes, which is what made the old page unusable.
    """
    signed_in(client)
    body = get_index(client)
    assert b'/9j/' not in body.data          # no JPEG base64 anywhere
    row = next(r for r in body.get_json()['contacts'] if r['uid'] == 'c2')
    assert row['has_photo'] is True
    assert row['photo_url'].startswith('/api/books/%s/contacts/c2.vcf/photo?v='
                                       % CONTACTS_BOOK)


def test_a_contact_without_a_photo_says_so_and_offers_no_url(client):
    signed_in(client)
    row = next(r for r in get_index(client).get_json()['contacts']
               if r['uid'] == 'c1')
    # So the interface draws initials and never requests a photo that is absent.
    assert row['has_photo'] is False
    assert row['photo_url'] is None


def test_a_row_carries_what_the_list_draws(client):
    signed_in(client)
    row = next(r for r in get_index(client).get_json()['contacts']
               if r['uid'] == 'c3')
    assert row['org'] == 'Bletchley Park'
    assert row['primary_email'] == 'alan@example.org'
    assert row['primary_phone'] == '+44700900000'
    assert row['initials'] == 'AT'
    assert row['categories'] == ['Friends', 'Favorites']
    assert row['favourite'] is True


def test_the_search_text_reaches_what_the_row_does_not_show(client):
    signed_in(client)
    row = next(r for r in get_index(client).get_json()['contacts']
               if r['uid'] == 'c3')
    # NICKNAME is not drawn anywhere in the list, and is still searchable.
    assert 'prof' in row['search']
    assert 'friends' in row['search']


def test_sorting_is_by_family_name_by_default(client):
    signed_in(client)
    body = get_index(client).get_json()
    assert body['sort'] == 'family'
    assert [row['family_name'] for row in body['contacts']] == [
        'Hopper', 'Lovelace', 'Turing']


def test_sorting_by_given_name_is_offered(client):
    signed_in(client)
    body = get_index(client, sort='given').get_json()
    assert [row['given_name'] for row in body['contacts']] == ['Ada', 'Alan', 'Grace']


def test_an_unknown_sort_falls_back_rather_than_failing(client):
    signed_in(client)
    assert get_index(client, sort='nonsense').get_json()['sort'] == 'family'


def test_the_server_side_search_is_there_for_a_book_too_large_to_send(client):
    signed_in(client)
    body = get_index(client, q='bletchley').get_json()
    assert [row['uid'] for row in body['contacts']] == ['c3']
    # count stays the book's real total, so the interface can say "1 of 3".
    assert body['count'] == 3


def test_an_unknown_book_is_not_found(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get('/api/books/deadbeefdeadbeef/contacts')
    assert answer.status_code == 404
    assert answer.get_json()['error'] == 'not_found'


# ---------------------------------------------------------------------------
# Caching
# ---------------------------------------------------------------------------

def test_an_unchanged_ctag_costs_no_report(client):
    signed_in(client)
    get_index(client)

    with dav_with(*DEFAULT_CARDS) as mocker:
        # Past the freshness window the ctag is checked, and it has not moved.
        from app.carddav.sync import CACHE as store
        cache = next(iter(store._books.values()))
        cache.last_checked = 0
        client.get('/api/books/%s/contacts' % CONTACTS_BOOK)
        methods = [call.method for call in mocker.request_history]

    assert 'PROPFIND' in methods
    assert 'REPORT' not in methods


def test_a_moved_ctag_costs_one_report(client):
    signed_in(client)
    get_index(client)

    with dav_with(*DEFAULT_CARDS, ctag='"book-2"') as mocker:
        from app.carddav.sync import CACHE as store
        cache = next(iter(store._books.values()))
        cache.last_checked = 0
        client.get('/api/books/%s/contacts' % CONTACTS_BOOK)
        methods = [call.method for call in mocker.request_history]

    assert methods.count('REPORT') == 1


def test_inside_the_freshness_window_nothing_is_asked_at_all(client):
    signed_in(client)
    get_index(client)
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('PROPFIND', requests_mock.ANY, status_code=500)
        mocker.register_uri('REPORT', requests_mock.ANY, status_code=500)
        answer = client.get('/api/books/%s/contacts' % CONTACTS_BOOK)
    assert answer.status_code == 200
    assert mocker.call_count == 0


def test_an_unchanged_index_answers_304(client):
    signed_in(client)
    first = get_index(client)
    tag = first.headers['ETag']
    answer = client.get('/api/books/%s/contacts' % CONTACTS_BOOK,
                        headers={'If-None-Match': tag})
    assert answer.status_code == 304


def test_the_etag_changes_with_the_sort_so_a_cache_cannot_cross_them(client):
    signed_in(client)
    family = get_index(client).headers['ETag']
    given = get_index(client, sort='given').headers['ETag']
    assert family != given


# ---------------------------------------------------------------------------
# A card this application cannot read
# ---------------------------------------------------------------------------

BROKEN = 'BEGIN:VCARD\r\nthis is not a vCard at all\r\n'


def test_an_unreadable_card_is_counted_not_hidden(client):
    signed_in(client)
    cards = DEFAULT_CARDS + (('bad.vcf', '"b1"', BROKEN),)
    with dav_with(*cards):
        body = client.get('/api/books/%s/contacts' % CONTACTS_BOOK).get_json()
    # Reported, so a person can tell something is there that GUIVCard cannot
    # show, instead of silently seeing one contact fewer.
    assert body['unreadable_count'] == 1
    assert body['count'] == 3


def test_an_unreadable_card_is_not_offered_for_editing(client):
    signed_in(client)
    cards = DEFAULT_CARDS + (('bad.vcf', '"b1"', BROKEN),)
    with dav_with(*cards):
        answer = client.get('/api/books/%s/contacts/bad.vcf' % CONTACTS_BOOK)
    assert answer.status_code == 400
    assert 'could not be read' in answer.get_json()['message']


# ---------------------------------------------------------------------------
# One card
# ---------------------------------------------------------------------------

def test_a_card_is_returned_whole(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get('/api/books/%s/contacts/c3.vcf' % CONTACTS_BOOK)
    body = answer.get_json()
    assert answer.headers['ETag'] == '"e3"'
    assert body['display_name'] == 'Alan Turing'
    assert body['emails'] == [{'value': 'alan@example.org', 'type': 'WORK',
                               'label': ''}]
    assert body['categories'] == ['Friends', 'Favorites']
    assert body['favourite'] is True


def test_a_card_reports_the_properties_the_editor_cannot_write(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        body = client.get('/api/books/%s/contacts/c3.vcf'
                          % CONTACTS_BOOK).get_json()
    nickname = next(field for field in body['extra']
                    if field['property'] == 'nickname')
    # The property name travels with the label so the interface can translate
    # it instead of being handed English assembled on the server. 'index' says
    # which instance of that property this is, so one of three X-FOO lines can
    # be corrected and the others left; 'editable' says whether its value is
    # plain enough text to be rewritten from a single input.
    assert nickname == {'property': 'nickname', 'label': 'Nickname',
                        'value': 'Prof', 'truncated': False,
                        'index': 0, 'editable': True}


def test_categories_are_not_repeated_under_other_fields(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        body = client.get('/api/books/%s/contacts/c3.vcf'
                          % CONTACTS_BOOK).get_json()
    assert all(field['property'] != 'categories' for field in body['extra'])


def test_a_birthday_is_sent_as_parts_so_it_can_be_read_in_any_language(client):
    signed_in(client)
    with_bday = card('c7', 'Ada Byron', extra='BDAY:1815-12-10')
    with dav_with(('c7.vcf', '"e7"', with_bday)):
        body = client.get('/api/books/%s/contacts/c7.vcf' % CONTACTS_BOOK).get_json()
    # The server does not decide how a date reads; the interface does, from the
    # components, without ever constructing an instant from them.
    assert body['birthday']['parts'] == {'day': 10, 'month': 12, 'year': 1815}
    assert body['birthday']['text'] == '10/12/1815'


def test_a_year_less_birthday_reports_no_year_rather_than_inventing_one(client):
    signed_in(client)
    with_bday = card('c8', 'No Year', extra='BDAY:--0416')
    with dav_with(('c8.vcf', '"e8"', with_bday)):
        body = client.get('/api/books/%s/contacts/c8.vcf' % CONTACTS_BOOK).get_json()
    assert body['birthday']['parts'] == {'day': 16, 'month': 4, 'year': None}


def test_a_birthday_no_calendar_can_hold_is_passed_through_as_text(client):
    signed_in(client)
    with_bday = card('c9', 'Vague', extra='BDAY;VALUE=text:circa 1800')
    with dav_with(('c9.vcf', '"e9"', with_bday)):
        body = client.get('/api/books/%s/contacts/c9.vcf' % CONTACTS_BOOK).get_json()
    assert body['birthday']['parts'] is None
    assert body['birthday']['text'] == 'circa 1800'


def test_a_grouped_label_is_not_repeated_under_other_fields(client):
    """It is already the kind of the line it belongs to.

    Listing it again would show 'Desk' twice: once beside the number and once
    as a field of its own.
    """
    signed_in(client)
    apple = CRLF.join([
        'BEGIN:VCARD', 'VERSION:3.0', 'UID:ap1', 'FN:Ada Lovelace',
        'N:Lovelace;Ada;;;',
        'item1.TEL:+33100000002', 'item1.X-ABLabel:Desk',
        'END:VCARD', '',
    ])
    with dav_with(('ap1.vcf', '"ea"', apple)):
        body = client.get('/api/books/%s/contacts/ap1.vcf'
                          % CONTACTS_BOOK).get_json()
    assert body['phones'][0]['label'] == 'Desk'
    assert all(field['property'] != 'x-ablabel' for field in body['extra'])


def test_a_card_detail_carries_a_photo_descriptor_not_the_bytes(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get('/api/books/%s/contacts/c2.vcf' % CONTACTS_BOOK)
    assert b'/9j/' not in answer.data
    assert answer.get_json()['photo']['mime'] == 'image/jpeg'


@pytest.mark.parametrize('suffix', ['', '/photo'])
def test_opening_a_contact_does_not_wait_on_the_server(client, suffix):
    """The click that used to cost a ctag check, and a walk of the whole book.

    Asked long after the freshness window has passed, a card or its photo is
    still served from the cache without a single upstream request.
    """
    from app.carddav import sync as sync_module

    signed_in(client)
    with dav_with(*DEFAULT_CARDS) as mocker:
        client.get('/api/books/%s/contacts' % CONTACTS_BOOK)
        for cache in sync_module.CACHE._books.values():
            cache.last_checked = 0
        before = len(mocker.request_history)
        answer = client.get('/api/books/%s/contacts/c2.vcf%s'
                            % (CONTACTS_BOOK, suffix))
        upstream = mocker.request_history[before:]

    assert answer.status_code == 200
    assert [request.method for request in upstream] == []


def test_a_missing_card_is_not_found(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get('/api/books/%s/contacts/nope.vcf' % CONTACTS_BOOK)
    assert answer.status_code == 404


def test_a_filename_that_could_alter_a_url_never_reaches_one(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS) as mocker:
        answer = client.get('/api/books/%s/contacts/%s'
                            % (CONTACTS_BOOK, 'not-a-card.txt'))
        # Refused before anything was asked of the server.
        assert not [call for call in mocker.request_history
                    if call.method not in ('PROPFIND', 'REPORT')]
    assert answer.status_code == 400
    assert answer.get_json()['error'] == 'validation'


# ---------------------------------------------------------------------------
# Photos
# ---------------------------------------------------------------------------

def photo_path(filename='c2.vcf', **params):
    query = '&'.join('%s=%s' % item for item in params.items())
    path = '/api/books/%s/contacts/%s/photo' % (CONTACTS_BOOK, filename)
    return path + ('?' + query if query else '')


def test_a_photo_is_served_as_what_it_actually_is(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get(photo_path())
    assert answer.status_code == 200
    assert answer.mimetype == 'image/jpeg'
    assert answer.data.startswith(b'\xff\xd8\xff')


def test_a_versioned_photo_url_is_cached_for_a_year(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get(photo_path(v='abc123'))
    # Safe because the version changes whenever the card does, so there is
    # never a revalidation round trip and never a stale avatar.
    assert 'immutable' in answer.headers['Cache-Control']
    assert answer.headers['Cache-Control'].startswith('private')


def test_an_unversioned_photo_url_is_revalidated(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get(photo_path())
    assert 'must-revalidate' in answer.headers['Cache-Control']


def test_a_thumbnail_is_smaller_than_the_original(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        full = client.get(photo_path())
        thumb = client.get(photo_path(size='thumb'))
    assert len(thumb.data) < len(full.data)
    assert Image.open(io.BytesIO(thumb.data)).size[0] <= 96


def test_a_second_thumbnail_request_costs_no_work(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        client.get(photo_path(size='thumb'))
    # No mocker: served from the cache, or this would try the network.
    answer = client.get(photo_path(size='thumb'))
    assert answer.status_code == 200
    assert answer.mimetype == 'image/jpeg'


def test_a_contact_with_no_photo_answers_not_found(client):
    signed_in(client)
    with dav_with(*DEFAULT_CARDS):
        answer = client.get(photo_path('c1.vcf'))
    assert answer.status_code == 404


def test_bytes_of_an_unidentifiable_format_are_refused_not_guessed(client):
    signed_in(client)
    junk = card('c9', 'Odd One', extra=(
        'PHOTO;ENCODING=b;TYPE=JPEG:' + base64.b64encode(b'not an image at all'
                                                         * 10).decode('ascii')))
    with dav_with(('c9.vcf', '"e9"', junk)):
        answer = client.get(photo_path('c9.vcf'))
    # Echoing unknown bytes under a guessed content type is how a browser is
    # talked into sniffing something it should not.
    assert answer.status_code == 415
    assert answer.get_json()['error'] == 'unsupported_media'


def test_photos_need_a_session(client):
    assert client.get(photo_path()).status_code == 401
