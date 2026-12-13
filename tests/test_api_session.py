"""The API's front door: signing in, listing books, and the CSRF layers.

These drive the real Flask application through its test client, with the
CardDAV server mocked at the transport level, so the wiring under test is the
one that ships: blueprint guard, session store, discovery, DavClient.
"""

import pytest
import requests_mock

from app.app import app as flask_app
from app.carddav import discovery
from app.sessions import SESSIONS
from tests.test_discovery import ADDRESSBOOK, PRINCIPAL_ROOT, multistatus, response

BOOKS = multistatus(
    response('/alice/', '<D:resourcetype><D:collection/></D:resourcetype>'),
    response('/alice/contacts/', ADDRESSBOOK
             + '<D:displayname>Personal</D:displayname>'
             + '<CS:getctag>"c1"</CS:getctag>'),
    response('/alice/work/', ADDRESSBOOK + '<D:displayname>Work</D:displayname>'),
)

CTAGS = multistatus(
    response('/alice/contacts/', ADDRESSBOOK + '<CS:getctag>"c2"</CS:getctag>'),
    response('/alice/work/', ADDRESSBOOK + '<CS:getctag>"w1"</CS:getctag>'),
)


def dav(status=207):
    """A mocker answering every PROPFIND according to what it asked for."""

    def answer(request, context):
        body = (request.body or b'')
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        context.status_code = status
        if 'current-user-principal' in body:
            return PRINCIPAL_ROOT
        if 'getctag' in body and 'displayname' not in body:
            context.status_code = 207
            return CTAGS
        context.status_code = 207
        return BOOKS

    mocker = requests_mock.Mocker()
    mocker.register_uri('PROPFIND', requests_mock.ANY, content=answer)
    return mocker


@pytest.fixture
def client():
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    with flask_app.test_client() as test_client:
        yield test_client
    # Sessions outlive a request by design, so they are cleared between tests.
    SESSIONS._sessions.clear()


def sign_in(client, username='alice', password='pw'):
    with dav():
        return client.post('/api/session', json={'username': username,
                                                 'password': password})


def authenticated(client):
    """Sign in and return the CSRF token the API minted."""
    answer = sign_in(client)
    assert answer.status_code == 200, answer.get_json()
    return answer.get_json()['csrf_token']


# ---------------------------------------------------------------------------
# Signing in
# ---------------------------------------------------------------------------

def test_signing_in_returns_the_books_in_the_same_round_trip(client):
    body = sign_in(client).get_json()
    assert body['username'] == 'alice'
    assert body['csrf_token']
    assert [book['display_name'] for book in body['books']] == ['Personal', 'Work']
    assert body['scope'] == 'discover'


def test_the_credential_never_comes_back_out(client):
    body = sign_in(client).get_json()
    assert 'pw' not in repr(body)
    assert 'password' not in body


def test_bad_credentials_are_an_authentication_failure(client):
    with dav(status=401):
        answer = client.post('/api/session',
                             json={'username': 'alice', 'password': 'wrong'})
    assert answer.status_code == 401
    assert answer.get_json()['error'] == 'unauthenticated'


def test_a_username_that_could_alter_a_url_is_refused_as_a_credential(client):
    # ../bob never reaches a request; it is refused the way a wrong password is,
    # so the response says nothing about which usernames exist.
    with dav():
        answer = client.post('/api/session',
                             json={'username': '../bob', 'password': 'pw'})
    assert answer.status_code == 401
    assert answer.get_json()['error'] == 'unauthenticated'


@pytest.mark.parametrize('payload', [
    {}, {'username': 'alice'}, {'password': 'pw'},
    {'username': '', 'password': 'pw'}, {'username': 'alice', 'password': ''},
])
def test_a_half_filled_sign_in_is_a_validation_error(client, payload):
    answer = client.post('/api/session', json=payload)
    assert answer.status_code == 400
    assert answer.get_json()['error'] == 'validation'


def test_signing_out_revokes_the_session_server_side(client):
    token = authenticated(client)
    assert client.delete('/api/session',
                         headers={'X-CSRF-Token': token}).status_code == 204
    assert client.get('/api/session').status_code == 401


# ---------------------------------------------------------------------------
# The three CSRF layers
# ---------------------------------------------------------------------------

def test_a_cross_site_form_cannot_sign_in(client):
    # Layer 2: a form can only send form-encoded, multipart or plain text.
    answer = client.post('/api/session',
                         data={'username': 'alice', 'password': 'pw'})
    assert answer.status_code == 415
    assert answer.get_json()['error'] == 'unsupported_media'


def test_a_request_the_browser_calls_cross_site_is_refused(client):
    # Layer 3.
    answer = client.post('/api/session',
                         json={'username': 'alice', 'password': 'pw'},
                         headers={'Sec-Fetch-Site': 'cross-site'})
    assert answer.status_code == 403
    assert answer.get_json()['error'] == 'csrf'


def test_an_unsafe_request_without_the_token_is_refused(client):
    authenticated(client)
    # Layer 1: no header token, even though the cookie is present.
    assert client.delete('/api/session').status_code == 403


def test_a_wrong_token_is_refused(client):
    authenticated(client)
    answer = client.delete('/api/session', headers={'X-CSRF-Token': 'nope'})
    assert answer.status_code == 403
    assert answer.get_json()['error'] == 'csrf'


def test_a_read_needs_no_token(client):
    authenticated(client)
    assert client.get('/api/books').status_code == 200


# ---------------------------------------------------------------------------
# Books
# ---------------------------------------------------------------------------

def test_books_need_a_session(client):
    answer = client.get('/api/books')
    assert answer.status_code == 401
    assert answer.get_json()['error'] == 'unauthenticated'


def test_books_are_served_from_the_session_without_asking_again(client):
    authenticated(client)
    # No mocker: a second discovery would try to reach the network and fail.
    body = client.get('/api/books').get_json()
    assert len(body['books']) == 2


def test_a_book_reports_a_count_it_does_not_yet_know_as_null(client):
    authenticated(client)
    book = client.get('/api/books').get_json()['books'][0]
    # Zero and "not read yet" are different things, and showing the first for
    # the second is how an interface claims an address book is empty.
    assert book['contact_count'] is None


def test_a_book_id_names_a_collection_without_exposing_its_path(client):
    authenticated(client)
    book = client.get('/api/books').get_json()['books'][0]
    assert book['book_id'] == discovery.book_id_for('/alice/contacts/')
    assert '/' not in book['path_hint']
    assert 'path' not in book


def test_refreshing_looks_again(client):
    token = authenticated(client)
    with dav():
        answer = client.post('/api/books/refresh', json={},
                             headers={'X-CSRF-Token': token})
    assert answer.status_code == 200
    assert len(answer.get_json()['books']) == 2


def test_the_sync_poll_reports_each_books_current_ctag(client):
    authenticated(client)
    with dav():
        body = client.get('/api/sync').get_json()
    ctags = {entry['book_id']: entry['ctag'] for entry in body['books']}
    assert ctags[discovery.book_id_for('/alice/contacts/')] == '"c2"'
    assert ctags[discovery.book_id_for('/alice/work/')] == '"w1"'
    # No verdict: the ctag seen at sign-in is not what the interface is
    # showing, and judging against it called every book changed for ever.
    assert all('changed' not in entry for entry in body['books'])


def test_a_book_whose_server_reports_no_ctag_is_reported_as_unknown(client):
    authenticated(client)
    no_ctags = multistatus(response('/alice/contacts/', ADDRESSBOOK))
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('PROPFIND', requests_mock.ANY,
                            status_code=207, content=no_ctags)
        body = client.get('/api/sync').get_json()
    entry = next(e for e in body['books']
                 if e['book_id'] == discovery.book_id_for('/alice/contacts/'))
    # Unknown, not unchanged: the interface refetches rather than trusting a
    # server that cannot tell it anything.
    assert entry['ctag'] is None


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

def test_liveness_needs_neither_a_session_nor_the_carddav_server(client):
    answer = client.get('/api/health/live')
    assert answer.status_code == 200
    assert answer.get_json() == {'status': 'ok'}


def test_health_reports_the_discovery_chain(client):
    authenticated(client)
    with dav():
        body = client.get('/api/health').get_json()
    assert body['carddav']['reachable'] is True
    assert body['carddav']['home_path'] == '/alice/'
    assert body['sessions']['count'] >= 1
    assert isinstance(body['discovery_log'], list)


def test_health_says_so_when_the_server_cannot_be_reached(client):
    authenticated(client)
    with requests_mock.Mocker() as mocker:
        mocker.register_uri('PROPFIND', requests_mock.ANY, status_code=500)
        body = client.get('/api/health').get_json()
    assert body['carddav']['reachable'] is False
    assert body['carddav']['error']
    # What the server answered goes to the log; the browser is told only that
    # it failed.
    assert 'status' not in body['carddav']['error']


def test_an_upstream_failure_does_not_repeat_the_exception(client):
    from app.api import UPSTREAM_MESSAGE
    from app.carddav import discovery
    authenticated(client)
    book = discovery.book_id_for('/alice/contacts/')
    with requests_mock.Mocker() as mocker:
        mocker.register_uri(requests_mock.ANY, requests_mock.ANY, status_code=500)
        answer = client.get('/api/books/%s/contacts/someone.vcf' % book)
    assert answer.status_code == 502
    assert answer.get_json() == {'error': 'upstream_error',
                                 'message': UPSTREAM_MESSAGE}


def test_a_refused_request_does_not_repeat_the_exception(client):
    from app.api import INVALID_MESSAGE
    authenticated(client)
    answer = client.get('/api/books/whatever/contacts/not-a-card.txt')
    assert answer.status_code == 400
    assert answer.get_json() == {'error': 'validation',
                                 'message': INVALID_MESSAGE}


# ---------------------------------------------------------------------------
# Response hygiene
# ---------------------------------------------------------------------------

def test_api_responses_are_never_stored_in_a_shared_cache(client):
    authenticated(client)
    assert client.get('/api/books').headers['Cache-Control'] == 'no-store'


def test_no_response_ever_allows_a_cross_origin_read(client):
    """There is no CORS in this application and there must never be one.

    The development story is a proxy on the same origin; a permissive header
    added to make that easier would undo every CSRF layer above.
    """
    authenticated(client)
    for path in ('/api/health/live', '/api/books', '/api/session'):
        assert 'Access-Control-Allow-Origin' not in client.get(path).headers


def test_the_security_headers_are_on_an_api_response(client):
    headers = client.get('/api/health/live').headers
    assert headers['X-Content-Type-Options'] == 'nosniff'
    assert headers['X-Frame-Options'] == 'DENY'
    assert headers['Referrer-Policy'] == 'no-referrer'


def test_an_unknown_api_endpoint_answers_json_not_html(client):
    answer = client.get('/api/nope')
    assert answer.status_code == 404
    assert answer.get_json()['error'] == 'not_found'
