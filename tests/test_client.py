"""The DAV client's three guarantees, pinned.

Redirects are never followed, a 207 is never mistaken for success property by
property, and 'auto' authentication settles on one scheme instead of paying for
two attempts forever.
"""

from xml.etree import ElementTree

import pytest
import requests

from app.carddav import client as dav


MULTISTATUS_MIXED = """<?xml version="1.0" encoding="utf-8"?>
<D:multistatus xmlns:D="DAV:" xmlns:ICAL="http://apple.com/ns/ical/">
  <D:response>
    <D:href>/alice/book/</D:href>
    <D:propstat>
      <D:prop><D:displayname>Personal</D:displayname></D:prop>
      <D:status>HTTP/1.1 200 OK</D:status>
    </D:propstat>
    <D:propstat>
      <D:prop><ICAL:calendar-color/></D:prop>
      <D:status>HTTP/1.1 403 Forbidden</D:status>
    </D:propstat>
  </D:response>
</D:multistatus>
"""


class FakeResponse:
    def __init__(self, status_code=207, content=b'', headers=None):
        self.status_code = status_code
        self.content = content
        self.text = content.decode('utf-8', 'replace')
        self.headers = headers or {}


def _first_response(xml: str):
    root = ElementTree.fromstring(xml)
    return next(iter(dav.iter_responses(root)))[1]


# ---------------------------------------------------------------------------
# A 207 is not a success
# ---------------------------------------------------------------------------

def test_propstat_statuses_reports_each_property_separately():
    statuses = dav.propstat_statuses(_first_response(MULTISTATUS_MIXED))
    assert statuses[dav.qname('D', 'displayname')] == 200
    assert statuses[dav.qname('ICAL', 'calendar-color')] == 403


def test_ok_props_leaves_out_a_refused_property():
    props = dav.ok_props(_first_response(MULTISTATUS_MIXED))
    assert props[dav.qname('D', 'displayname')].text == 'Personal'
    assert dav.qname('ICAL', 'calendar-color') not in props


def test_parse_multistatus_refuses_a_non_207():
    with pytest.raises(dav.DavError) as caught:
        dav.parse_multistatus(FakeResponse(status_code=500, content=b'boom'))
    assert caught.value.status == 500


def test_parse_multistatus_refuses_unparseable_xml():
    with pytest.raises(dav.DavError):
        dav.parse_multistatus(FakeResponse(content=b'<not xml'))


def test_dav_error_bounds_the_body_it_carries():
    error = dav.DavError('x', status=500, body='y' * 5000)
    assert len(error.body) == 300


# ---------------------------------------------------------------------------
# Redirects
# ---------------------------------------------------------------------------

def test_requests_never_follow_redirects(monkeypatch):
    """A 3xx must not hand the Authorization header to another host."""
    seen = {}

    def record(method, url, **kwargs):
        seen.update(kwargs)
        seen['method'] = method
        return FakeResponse(status_code=200)

    client = dav.DavClient('alice', 'secret', auth_scheme='basic')
    monkeypatch.setattr(client._session, 'request', record)
    client.get('http://radicale.invalid:5232/alice/')

    assert seen['allow_redirects'] is False
    assert seen['timeout'] > 0


def test_a_connection_failure_becomes_a_dav_error(monkeypatch):
    client = dav.DavClient('alice', 'secret', auth_scheme='basic')

    def explode(*_args, **_kwargs):
        raise requests.ConnectionError('no route')

    monkeypatch.setattr(client._session, 'request', explode)
    with pytest.raises(dav.DavError):
        client.get('http://radicale.invalid:5232/alice/')


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def test_basic_sends_the_credential_pair_and_no_authorization_header(monkeypatch):
    seen = {}
    client = dav.DavClient('alice', 'secret', auth_scheme='basic')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: (seen.update(kw), FakeResponse(200))[1])
    client.get('http://radicale.invalid:5232/alice/')

    assert seen['auth'] == ('alice', 'secret')
    assert 'Authorization' not in (seen.get('headers') or {})


def test_bearer_sends_a_token_and_no_auth_pair(monkeypatch):
    seen = {}
    client = dav.DavClient('alice', 'tok', auth_scheme='bearer')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: (seen.update(kw), FakeResponse(200))[1])
    client.get('http://radicale.invalid:5232/alice/')

    assert seen['auth'] is None
    assert seen['headers']['Authorization'] == 'Bearer tok'


def test_auto_tries_basic_then_bearer_when_the_server_asks_for_bearer(monkeypatch):
    attempts = []

    def answer(method, url, **kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            return FakeResponse(401, headers={'WWW-Authenticate': 'Bearer realm="dav"'})
        return FakeResponse(207)

    client = dav.DavClient('alice', 'tok', auth_scheme='auto')
    monkeypatch.setattr(client._session, 'request', answer)
    response = client.get('http://radicale.invalid:5232/alice/')

    assert response.status_code == 207
    assert attempts[0]['auth'] == ('alice', 'tok')
    assert attempts[1]['headers']['Authorization'] == 'Bearer tok'
    # Settled, so the next call does not pay for the basic attempt again.
    assert client.auth_scheme == 'bearer'


def test_auto_stops_at_basic_when_the_server_only_offers_basic(monkeypatch):
    attempts = []

    def answer(method, url, **kwargs):
        attempts.append(kwargs)
        return FakeResponse(401, headers={'WWW-Authenticate': 'Basic realm="dav"'})

    client = dav.DavClient('alice', 'pw', auth_scheme='auto')
    monkeypatch.setattr(client._session, 'request', answer)
    client.get('http://radicale.invalid:5232/alice/')

    # One attempt only: retrying Basic with the same credentials is pointless.
    assert len(attempts) == 1
    # A 401 is not proof of a scheme, so 'auto' stays unresolved.
    assert client.auth_scheme == 'auto'


def test_auto_settles_on_basic_once_a_call_succeeds(monkeypatch):
    client = dav.DavClient('alice', 'pw', auth_scheme='auto')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: FakeResponse(207))
    client.get('http://radicale.invalid:5232/alice/')
    assert client.auth_scheme == 'basic'


def test_the_request_counter_sees_every_attempt(monkeypatch):
    client = dav.DavClient('alice', 'pw', auth_scheme='basic')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: FakeResponse(207))
    client.get('http://radicale.invalid:5232/alice/')
    client.get('http://radicale.invalid:5232/alice/')
    assert client.request_count == 2


# ---------------------------------------------------------------------------
# Request shapes
# ---------------------------------------------------------------------------

def test_propfind_sets_depth_and_an_xml_content_type(monkeypatch):
    seen = {}
    client = dav.DavClient('alice', 'pw', auth_scheme='basic')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: (seen.update(kw, method=method),
                                                   FakeResponse(207))[1])
    client.propfind('http://radicale.invalid:5232/alice/', '<x/>', depth='1')

    assert seen['method'] == 'PROPFIND'
    assert seen['headers']['Depth'] == '1'
    assert seen['headers']['Content-Type'] == dav.XML_CONTENT_TYPE
    assert seen['data'] == b'<x/>'


def test_move_sends_a_destination_and_refuses_to_overwrite(monkeypatch):
    seen = {}
    client = dav.DavClient('alice', 'pw', auth_scheme='basic')
    monkeypatch.setattr(client._session, 'request',
                        lambda method, url, **kw: (seen.update(kw, method=method),
                                                   FakeResponse(201))[1])
    client.move('http://radicale.invalid:5232/alice/a/c.vcf',
                'http://radicale.invalid:5232/alice/b/c.vcf',
                headers={'If-Match': '"e1"'})

    assert seen['method'] == 'MOVE'
    assert seen['headers']['Destination'].endswith('/alice/b/c.vcf')
    assert seen['headers']['Overwrite'] == 'F'
    assert seen['headers']['If-Match'] == '"e1"'


def test_clients_share_connections_but_never_cookies():
    """One pool of open connections for the process; one cookie jar per client.

    The pool is what spares every request a new TCP and TLS handshake. The
    jar is what keeps anything one account receives off another's requests.
    """
    from app.carddav.client import DavClient

    alice, bob = DavClient('alice', 'secret-a'), DavClient('bob', 'secret-b')
    url = 'https://dav.example/alice/'
    assert alice._session.get_adapter(url) is bob._session.get_adapter(url)
    assert alice._session.cookies is not bob._session.cookies
