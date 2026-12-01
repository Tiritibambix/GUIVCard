"""Creating, changing and deleting through the API.

The conditional-write contract is what these defend. A write with no If-Match
is refused outright rather than made safe; a write that loses its race comes
back with the server's current version instead of a shrug; a write against a
card that is gone is told so plainly, and keeps what the person typed.
"""

import pytest
import requests_mock

from app.carddav import discovery
from app.carddav.sync import CACHE
from app.sessions import SESSIONS
from tests.test_api_contacts import CRLF, NO_SYNC, card, dav_with, report
from tests.test_api_session import BOOKS, PRINCIPAL_ROOT, authenticated
from tests.test_discovery import ADDRESSBOOK, multistatus, response

BOOK = discovery.book_id_for('/alice/contacts/')
ITEM = 'http://radicale.invalid:5232/alice/contacts/c1.vcf'

EXISTING = card('c1', 'Ada Lovelace', extra=(
    'ORG:Analytical Engines\n'
    'EMAIL;TYPE=WORK:ada@example.org\n'
    'TEL;TYPE=CELL:+33600000001\n'
    'NICKNAME:Countess'))


@pytest.fixture
def client():
    from app.app import app as flask_app
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    with flask_app.test_client() as test_client:
        yield test_client
    SESSIONS._sessions.clear()
    CACHE.drop_account('alice')


def signed_in(client):
    token = authenticated(client)
    with dav_with(('c1.vcf', '"e1"', EXISTING)):
        client.get('/api/books/%s/contacts' % BOOK)
    return token


def dav(ctag='"book-2"', books=None, **handlers):
    """A mocker with the discovery and listing traffic already answered.

    Pass get/put/delete to script the item requests.
    """
    ctag_body = multistatus(
        '<D:response><D:href>/alice/contacts/</D:href><D:propstat><D:prop>'
        '<D:resourcetype><D:collection/><C:addressbook/></D:resourcetype>'
        '<CS:getctag>%s</CS:getctag>'
        '</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
        % ctag)

    def propfind(request, context):
        body = (request.body or b'')
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        context.status_code = 207
        if 'current-user-principal' in body:
            return PRINCIPAL_ROOT
        if 'getctag' in body and 'displayname' not in body:
            return ctag_body
        return books if books is not None else BOOKS

    def answer_report(request, context):
        body = (request.body or b'')
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        if 'sync-collection' in body:
            context.status_code = 403
            return NO_SYNC
        context.status_code = 207
        return report(('c1.vcf', '"e1"', EXISTING))

    mocker = requests_mock.Mocker()
    mocker.register_uri('PROPFIND', requests_mock.ANY, content=propfind)
    mocker.register_uri('REPORT', requests_mock.ANY, content=answer_report)
    for method, spec in handlers.items():
        mocker.register_uri(method.upper(), requests_mock.ANY, **spec)
    return mocker


def patch(client, token, body, etag='"e1"', filename='c1.vcf'):
    headers = {'X-CSRF-Token': token}
    if etag:
        headers['If-Match'] = etag
    return client.patch('/api/books/%s/contacts/%s' % (BOOK, filename),
                        json=body, headers=headers)


# ---------------------------------------------------------------------------
# No unconditional write exists
# ---------------------------------------------------------------------------

def test_a_change_without_if_match_is_refused_before_anything_is_sent(client):
    token = signed_in(client)
    with dav() as mocker:
        answer = patch(client, token, {'note': 'x'}, etag='')
        assert not [call for call in mocker.request_history
                    if call.method in ('PUT', 'DELETE')]
    assert answer.status_code == 428
    assert answer.get_json()['error'] == 'precondition_required'


def test_a_deletion_without_if_match_is_refused_too(client):
    token = signed_in(client)
    with dav():
        answer = client.delete('/api/books/%s/contacts/c1.vcf' % BOOK,
                               headers={'X-CSRF-Token': token})
    assert answer.status_code == 428


def test_a_write_still_needs_the_csrf_token(client):
    signed_in(client)
    with dav():
        answer = client.patch('/api/books/%s/contacts/c1.vcf' % BOOK,
                              json={'note': 'x'}, headers={'If-Match': '"e1"'})
    assert answer.status_code == 403


# ---------------------------------------------------------------------------
# Changing a contact
# ---------------------------------------------------------------------------

def test_a_change_sends_if_match_and_keeps_the_rest_of_the_card(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': EXISTING, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}) as mocker:
        answer = patch(client, token, {'note': 'Met at a conference'})
        put = next(call for call in mocker.request_history if call.method == 'PUT')

    assert answer.status_code == 200
    assert put.headers['If-Match'] == '"e1"'
    body = put.body.decode('utf-8')
    # Only the note was mentioned, so everything else is still on the card.
    assert 'NOTE:Met at a conference' in body
    assert 'ada@example.org' in body
    assert '+33600000001' in body
    assert 'NICKNAME:Countess' in body


def test_the_new_etag_comes_back_so_the_next_write_is_conditional_too(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': EXISTING, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}):
        answer = patch(client, token, {'note': 'x'})
    assert answer.headers['ETag'] == '"e2"'
    assert answer.get_json()['etag'] == '"e2"'


def test_a_change_that_says_nothing_is_refused(client):
    token = signed_in(client)
    with dav():
        answer = patch(client, token, {})
    assert answer.status_code == 400
    assert answer.get_json()['error'] == 'validation'


def test_a_card_that_cannot_be_read_is_never_rewritten(client):
    token = signed_in(client)
    broken = 'BEGIN:VCARD\r\nnot a vCard\r\n'
    with dav(get={'status_code': 200, 'text': broken, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204}) as mocker:
        answer = patch(client, token, {'note': 'x'})
        assert not [call for call in mocker.request_history if call.method == 'PUT']
    assert answer.status_code == 400
    assert 'left exactly as it is' in answer.get_json()['message']


# ---------------------------------------------------------------------------
# Losing the race
# ---------------------------------------------------------------------------

CHANGED = card('c1', 'Ada Byron', extra='NOTE:changed elsewhere')


def test_a_stale_etag_is_caught_before_the_write_is_attempted(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': CHANGED,
                  'headers': {'ETag': '"e9"'}}) as mocker:
        answer = patch(client, token, {'note': 'mine'})
        # No point sending a PUT the server is certain to refuse.
        assert not [call for call in mocker.request_history if call.method == 'PUT']

    assert answer.status_code == 409
    body = answer.get_json()
    assert body['error'] == 'conflict'
    assert body['current_etag'] == '"e9"'
    assert body['current']['display_name'] == 'Ada Byron'
    # What the person typed comes back with it, so the interface can offer it
    # rather than let the edit evaporate.
    assert body['submitted'] == {'note': 'mine'}


def test_a_conflict_diff_compares_three_versions_not_two(client):
    """The base must be the version the caller tried, not the server's now.

    Looking it up by the server's current ETag makes the diff compare that
    card with itself: everything reads as "nothing in contention", the
    interface retries without asking, and the other side's change is gone.
    """
    token = signed_in(client)
    # The server changed 'org'; the person changed 'note'. Neither touched
    # what the other did, so this is settleable — but only a real three-way
    # diff can say so, and it must still report both fields.
    theirs = EXISTING.replace('ORG:Analytical Engines', 'ORG:Byron & Co')
    with dav(get={'status_code': 200, 'text': theirs,
                  'headers': {'ETag': '"e9"'}}):
        answer = patch(client, token, {'note': 'mine'})

    body = answer.get_json()
    assert answer.status_code == 409
    assert body['base_available'] is True
    paths = {field['path']: field for field in body['fields']}
    assert set(paths) == {'note', 'org'}
    assert paths['org']['base'] == 'Analytical Engines'
    assert paths['org']['theirs'] == 'Byron & Co'
    assert body['auto'] is True


def test_a_real_disagreement_is_never_reported_as_settleable(client):
    token = signed_in(client)
    theirs = EXISTING.replace('ORG:Analytical Engines', 'ORG:Byron & Co')
    with dav(get={'status_code': 200, 'text': theirs,
                  'headers': {'ETag': '"e9"'}}):
        answer = patch(client, token, {'org': 'Lovelace Ltd'})

    body = answer.get_json()
    assert body['auto'] is False
    assert body['fields'][0]['kind'] == 'clash'


def test_a_412_from_the_server_is_answered_the_same_way(client):
    """The race that fits between the check and the write."""
    token = signed_in(client)
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('PROPFIND', requests_mock.ANY, status_code=207,
                            content=PRINCIPAL_ROOT)
        reads = [
            {'status_code': 200, 'text': EXISTING, 'headers': {'ETag': '"e1"'}},
            {'status_code': 200, 'text': CHANGED, 'headers': {'ETag': '"e9"'}},
        ]
        mocker.register_uri('GET', requests_mock.ANY, reads)
        mocker.register_uri('PUT', requests_mock.ANY, status_code=412)
        answer = patch(client, token, {'note': 'mine'})

    assert answer.status_code == 409
    assert answer.get_json()['current_etag'] == '"e9"'


def test_a_contact_deleted_elsewhere_is_reported_with_the_edit_intact(client):
    token = signed_in(client)
    with dav(get={'status_code': 404}):
        answer = patch(client, token, {'note': 'mine'})

    assert answer.status_code == 410
    body = answer.get_json()
    assert body['error'] == 'deleted_elsewhere'
    # So the interface can offer to recreate it.
    assert body['submitted'] == {'note': 'mine'}


# ---------------------------------------------------------------------------
# Creating
# ---------------------------------------------------------------------------

def test_a_new_contact_is_created_only_if_nothing_is_there(client):
    token = signed_in(client)
    with dav(put={'status_code': 201, 'headers': {'ETag': '"new"'}}) as mocker:
        answer = client.post('/api/books/%s/contacts' % BOOK,
                             json={'display_name': 'Grace Hopper',
                                   'name': {'given': 'Grace', 'family': 'Hopper'},
                                   'uid': 'grace-1'},
                             headers={'X-CSRF-Token': token})
        put = next(call for call in mocker.request_history if call.method == 'PUT')

    assert answer.status_code == 201
    assert put.headers['If-None-Match'] == '*'
    # Named after the UID, so a duplicate is detectable and an import is
    # idempotent.
    assert put.path.endswith('/grace-1.vcf')
    assert 'FN:Grace Hopper' in put.body.decode('utf-8')


def test_a_uid_that_would_make_an_awkward_file_name_gets_a_random_one(client):
    token = signed_in(client)
    with dav(put={'status_code': 201, 'headers': {'ETag': '"new"'}}) as mocker:
        client.post('/api/books/%s/contacts' % BOOK,
                    json={'display_name': 'Odd One', 'uid': 'urn:uuid:9b1d/../x'},
                    headers={'X-CSRF-Token': token})
        put = next(call for call in mocker.request_history if call.method == 'PUT')
    # The name is housekeeping; the UID is identity and is written unchanged.
    assert '/../' not in put.path
    assert 'UID:urn:uuid:9b1d/../x' in put.body.decode('utf-8')


def test_a_taken_name_is_retried_once_under_another_one(client):
    token = signed_in(client)
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('PROPFIND', requests_mock.ANY, status_code=207,
                            content=PRINCIPAL_ROOT)
        mocker.register_uri('REPORT', requests_mock.ANY, status_code=207,
                            content=report())
        mocker.register_uri('PUT', requests_mock.ANY, [
            {'status_code': 412},
            {'status_code': 201, 'headers': {'ETag': '"new"'}},
        ])
        answer = client.post('/api/books/%s/contacts' % BOOK,
                             json={'display_name': 'Grace Hopper', 'uid': 'taken'},
                             headers={'X-CSRF-Token': token})
        puts = [call for call in mocker.request_history if call.method == 'PUT']

    assert answer.status_code == 201
    assert len(puts) == 2
    assert puts[0].path != puts[1].path


def test_a_new_contact_needs_a_name(client):
    token = signed_in(client)
    with dav():
        answer = client.post('/api/books/%s/contacts' % BOOK,
                             json={'org': 'Acme'},
                             headers={'X-CSRF-Token': token})
    assert answer.status_code == 400


# ---------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------

def test_a_deletion_names_the_version_it_removes(client):
    token = signed_in(client)
    with dav(delete={'status_code': 204}) as mocker:
        answer = client.delete('/api/books/%s/contacts/c1.vcf' % BOOK,
                               headers={'X-CSRF-Token': token,
                                        'If-Match': '"e1"'})
        sent = next(call for call in mocker.request_history
                    if call.method == 'DELETE')

    assert answer.status_code == 204
    assert sent.headers['If-Match'] == '"e1"'


def test_deleting_something_already_gone_is_not_a_failure(client):
    token = signed_in(client)
    with dav(delete={'status_code': 404}):
        answer = client.delete('/api/books/%s/contacts/c1.vcf' % BOOK,
                               headers={'X-CSRF-Token': token,
                                        'If-Match': '"e1"'})
    # The outcome asked for is the outcome there is.
    assert answer.status_code == 410
    assert answer.get_json()['error'] == 'deleted_elsewhere'


def test_deleting_a_version_that_moved_asks_rather_than_insists(client):
    token = signed_in(client)
    with dav(delete={'status_code': 412},
             get={'status_code': 200, 'text': CHANGED,
                  'headers': {'ETag': '"e9"'}}):
        answer = client.delete('/api/books/%s/contacts/c1.vcf' % BOOK,
                               headers={'X-CSRF-Token': token,
                                        'If-Match': '"e1"'})
    body = answer.get_json()
    assert answer.status_code == 409
    assert body['action_hint'] == 'confirm_delete'
    assert body['current_etag'] == '"e9"'


# ---------------------------------------------------------------------------
# Read-only books
# ---------------------------------------------------------------------------

READ_ONLY_BOOKS = multistatus(
    response('/alice/contacts/', ADDRESSBOOK
             + '<D:displayname>Shared</D:displayname>'
             + '<D:current-user-privilege-set>'
               '<D:privilege><D:read/></D:privilege>'
               '</D:current-user-privilege-set>'),
)


def test_a_read_only_book_refuses_a_write_without_asking_the_server(client):
    token = authenticated(client)
    with dav(books=READ_ONLY_BOOKS):
        client.post('/api/books/refresh', json={}, headers={'X-CSRF-Token': token})
    with dav(books=READ_ONLY_BOOKS) as mocker:
        answer = patch(client, token, {'note': 'x'})
        assert not [call for call in mocker.request_history if call.method == 'PUT']

    assert answer.status_code == 403
    assert answer.get_json()['error'] == 'read_only'


def test_a_book_whose_access_the_server_did_not_report_stays_editable(client):
    """Refusing on a guess would lock someone out of their own address book.

    A server that omits current-user-privilege-set says nothing about access,
    so the write is attempted and the server gets to refuse it if it must.
    """
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': EXISTING, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204, 'headers': {'ETag': '"e2"'}}):
        answer = patch(client, token, {'note': 'x'})
    assert answer.status_code == 200


# ---------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------

def test_a_write_that_returns_no_etag_is_not_recorded_under_a_guess(client):
    token = signed_in(client)
    with dav(get={'status_code': 200, 'text': EXISTING, 'headers': {'ETag': '"e1"'}},
             put={'status_code': 204}):
        answer = patch(client, token, {'note': 'x'})
    # Accepted, but nothing was stored under an ETag nobody sent.
    assert answer.status_code == 200
    assert answer.headers.get('ETag', '') == ''


def test_a_filename_that_could_alter_a_url_never_reaches_one(client):
    token = signed_in(client)
    with dav() as mocker:
        answer = patch(client, token, {'note': 'x'}, filename='notacard.txt')
        assert not [call for call in mocker.request_history
                    if call.method in ('PUT', 'DELETE')]
    assert answer.status_code == 400


def test_the_crlf_fixture_is_what_a_server_would_accept():
    # A bare newline in a card is the kind of thing Radicale quietly skips.
    assert CRLF == '\r\n'
    assert EXISTING.endswith('\r\n')
