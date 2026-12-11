"""The one place an HTTP request leaves for the CardDAV server.

Three properties this module exists to guarantee:

  * Redirects are never followed. requests follows 3xx by default, which would
    hand the Authorization header to whatever host a misconfigured or
    compromised server names in Location.
  * Credentials are never logged. Only the method, the path and the status are.
  * Every URL passed in came from app.carddav.urls, which is what keeps the
    scheme and the host out of reach of anything a person typed.
"""

import logging
from xml.etree import ElementTree

import requests
from requests.adapters import HTTPAdapter

from .. import config

logger = logging.getLogger('guivcard.carddav')

#: The connections to the CardDAV server, kept open and shared by the process.
#:
#: Each request to this application builds a fresh DavClient, and each used to
#: build a fresh requests.Session with an empty pool of its own — so every
#: call to the CardDAV server opened a new TCP connection and, over HTTPS, a
#: new TLS handshake, a round trip or two to a remote server before the first
#: byte of the request. One adapter mounted in every session lets them reuse
#: what the last request left open.
#:
#: Sharing connections between accounts is safe here and would not be
#: everywhere. Authentication travels on each request, never on the
#: connection (no NTLM, no Negotiate), and the session, which is what keeps
#: cookies, stays one per client: nothing one account receives can ride along
#: on another's request. Sized for gunicorn's eight threads, with a little to
#: spare.
_SHARED_ADAPTER = HTTPAdapter(pool_connections=4, pool_maxsize=10)

#: The namespaces every request and response in this application uses.
NS = {
    'D': 'DAV:',
    'C': 'urn:ietf:params:xml:ns:carddav',
    'CS': 'http://calendarserver.org/ns/',
    'ICAL': 'http://apple.com/ns/ical/',
}

for _prefix, _uri in NS.items():
    ElementTree.register_namespace('' if _prefix == 'D' else _prefix, _uri)


def qname(prefix: str, local: str) -> str:
    """'D', 'displayname' -> '{DAV:}displayname'."""
    return '{%s}%s' % (NS[prefix], local)


XML_CONTENT_TYPE = 'application/xml; charset=utf-8'


class DavError(Exception):
    """An upstream failure worth reporting, with the status that caused it."""

    def __init__(self, message: str, status=None, body: str = ''):
        super().__init__(message)
        self.status = status
        #: Bounded: a server's error page is not something to carry around.
        self.body = (body or '')[:300]


class DavClient:
    """One signed-in account's connection to the CardDAV server."""

    def __init__(self, username: str, secret: str, auth_scheme: str = None):
        self.username = username
        self._secret = secret
        #: 'auto' is resolved on the first 401 and remembered from then on.
        self.auth_scheme = auth_scheme or config.CARDDAV_AUTH
        self._session = requests.Session()
        self._session.mount('http://', _SHARED_ADAPTER)
        self._session.mount('https://', _SHARED_ADAPTER)
        self._session.headers.update({'User-Agent': config.USER_AGENT})
        #: Counted so a test can assert how many calls an operation really made.
        self.request_count = 0

    # -- authentication ----------------------------------------------------

    def _auth_kwargs(self, scheme: str) -> dict:
        if scheme == 'bearer':
            return {'headers': {'Authorization': 'Bearer %s' % self._secret}}
        return {'auth': (self.username, self._secret)}

    @staticmethod
    def _offered_schemes(response) -> set:
        challenge = response.headers.get('WWW-Authenticate', '').lower()
        return {name for name in ('basic', 'bearer') if name in challenge}

    # -- requests ----------------------------------------------------------

    def request(self, method: str, url: str, body=None, headers=None,
                timeout=None) -> requests.Response:
        """Send one DAV request. Raises DavError only when the call itself failed.

        A non-2xx status is returned to the caller, which knows whether a 404
        or a 412 is an error or an expected answer.
        """
        attempts = ['basic', 'bearer'] if self.auth_scheme == 'auto' else [self.auth_scheme]
        response = None

        for index, scheme in enumerate(attempts):
            auth = self._auth_kwargs(scheme)
            merged = dict(headers or {})
            merged.update(auth.get('headers', {}))
            self.request_count += 1
            try:
                response = self._session.request(
                    method, url,
                    data=body,
                    headers=merged,
                    auth=auth.get('auth'),
                    timeout=timeout or config.CARDDAV_TIMEOUT,
                    # Never follow a redirect: it would send the credentials on.
                    allow_redirects=False,
                )
            except requests.RequestException as error:
                logger.error("%s failed: %s", method, type(error).__name__)
                raise DavError("Could not reach the CardDAV server.") from error

            logger.info("%s %s -> %s", method, _loggable(url), response.status_code)

            keep_trying = (
                response.status_code == 401
                and index + 1 < len(attempts)
                and attempts[index + 1] in self._offered_schemes(response)
            )
            if not keep_trying:
                if response.status_code != 401 and self.auth_scheme == 'auto':
                    # Settled: stop paying for a second attempt on every 401.
                    self.auth_scheme = scheme
                break

        return response

    def propfind(self, url: str, body: str, depth: str = '0') -> requests.Response:
        return self.request('PROPFIND', url, body=body.encode('utf-8'),
                            headers={'Depth': depth, 'Content-Type': XML_CONTENT_TYPE})

    def report(self, url: str, body: str, depth: str = '1') -> requests.Response:
        return self.request('REPORT', url, body=body.encode('utf-8'),
                            headers={'Depth': depth, 'Content-Type': XML_CONTENT_TYPE})

    def proppatch(self, url: str, body: str) -> requests.Response:
        return self.request('PROPPATCH', url, body=body.encode('utf-8'),
                            headers={'Content-Type': XML_CONTENT_TYPE})

    def mkcol(self, url: str, body: str) -> requests.Response:
        return self.request('MKCOL', url, body=body.encode('utf-8'),
                            headers={'Content-Type': XML_CONTENT_TYPE})

    def get(self, url: str, headers=None) -> requests.Response:
        return self.request('GET', url, headers=headers)

    def put(self, url: str, data: bytes, headers=None) -> requests.Response:
        merged = {'Content-Type': 'text/vcard; charset=utf-8'}
        merged.update(headers or {})
        return self.request('PUT', url, body=data, headers=merged)

    def delete(self, url: str, headers=None) -> requests.Response:
        return self.request('DELETE', url, headers=headers)

    def move(self, url: str, destination: str, headers=None) -> requests.Response:
        merged = {'Destination': destination, 'Overwrite': 'F'}
        merged.update(headers or {})
        return self.request('MOVE', url, headers=merged)


def _loggable(url: str) -> str:
    """The path only. A URL can carry a token in its query string."""
    return url.split('?', 1)[0]


# ---------------------------------------------------------------------------
# Multistatus helpers
# ---------------------------------------------------------------------------

def parse_multistatus(response) -> ElementTree.Element:
    """The parsed body of a 207, or raise DavError."""
    if response.status_code != 207:
        raise DavError("The server answered %s where a multistatus was expected."
                       % response.status_code,
                       status=response.status_code, body=response.text)
    try:
        return ElementTree.fromstring(response.content)
    except ElementTree.ParseError as error:
        raise DavError("The server's XML could not be parsed.") from error


def _status_code(text: str):
    """'HTTP/1.1 200 OK' -> 200."""
    parts = (text or '').split()
    for part in parts:
        if part.isdigit() and len(part) == 3:
            return int(part)
    return None


def propstat_statuses(element: ElementTree.Element) -> dict:
    """Map every property in a DAV:response to the status reported for it.

    A PROPPATCH or a PROPFIND answers 207 even when individual properties were
    refused, so treating 207 as success silently loses the refusal. Callers
    compare against this instead.
    """
    statuses = {}
    for propstat in element.findall(qname('D', 'propstat')):
        status = _status_code(propstat.findtext(qname('D', 'status'), ''))
        prop = propstat.find(qname('D', 'prop'))
        if prop is None:
            continue
        for child in prop:
            statuses[child.tag] = status
    return statuses


def iter_responses(root: ElementTree.Element):
    """Each DAV:response of a multistatus, as (href_text, element)."""
    for element in root.findall(qname('D', 'response')):
        href = element.findtext(qname('D', 'href'))
        if href is None:
            continue
        yield href, element


def ok_props(element: ElementTree.Element) -> dict:
    """The properties of one DAV:response whose propstat said 2xx.

    Keyed by qualified name, valued with the property element itself, because
    several of the properties this application reads are not plain text.
    """
    found = {}
    for propstat in element.findall(qname('D', 'propstat')):
        status = _status_code(propstat.findtext(qname('D', 'status'), ''))
        if status is None or not 200 <= status < 300:
            continue
        prop = propstat.find(qname('D', 'prop'))
        if prop is None:
            continue
        for child in prop:
            # An empty element means "not set", which is not the same as a
            # property the server refused to report.
            found[child.tag] = child
    return found
