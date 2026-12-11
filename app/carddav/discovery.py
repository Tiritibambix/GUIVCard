"""Finding the account's address books.

CARDDAV_URL names the user root (or the principal). The chain is:

  1. PROPFIND Depth:0 on the configured root, asking for
     current-user-principal, resourcetype, displayname and
     addressbook-home-set. This one request also authenticates: a 207 means
     the credentials are good, and on Radicale the body already carries the
     home set.
  2. PROPFIND Depth:0 on the principal for addressbook-home-set, if step 1 did
     not give it. Still missing, and the principal *is* the home set: Radicale
     collapses the two onto /<user>/.
  3. PROPFIND Depth:1 on the home set, keeping every response whose
     resourcetype contains {urn:ietf:params:xml:ns:carddav}addressbook.

resourcetype is the only property this chain may depend on. Everything else
has a fallback, and the rule that matters most is that a *missing* property
never narrows what the user can do: a server that does not report
current-user-privilege-set leaves read_only unknown, and the interface shows
the edit controls rather than hiding them on a guess.
"""

import base64
import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

from .. import config
from . import urls
from .client import DavError, iter_responses, ok_props, parse_multistatus, qname

logger = logging.getLogger('guivcard.discovery')


PROPFIND_PRINCIPAL = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">
  <D:prop>
    <D:current-user-principal/>
    <D:resourcetype/>
    <D:displayname/>
    <C:addressbook-home-set/>
  </D:prop>
</D:propfind>'''

PROPFIND_HOME_SET = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">
  <D:prop>
    <C:addressbook-home-set/>
  </D:prop>
</D:propfind>'''

PROPFIND_BOOKS = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"
            xmlns:CS="http://calendarserver.org/ns/"
            xmlns:ICAL="http://apple.com/ns/ical/">
  <D:prop>
    <D:resourcetype/>
    <D:displayname/>
    <D:current-user-privilege-set/>
    <D:supported-report-set/>
    <D:sync-token/>
    <CS:getctag/>
    <ICAL:calendar-color/>
    <C:addressbook-description/>
    <C:max-resource-size/>
  </D:prop>
</D:propfind>'''

#: The cheap question: has anything in this book changed?
#:
#: The ctag alone. Radicale works out each of getctag and sync-token by
#: walking the whole collection, so asking for both doubles the price of
#: every check — on a 600-card book, 330 ms instead of 165. The token is only
#: worth that price just before a full read, which asks PROPFIND_SYNC_TOKEN.
PROPFIND_CTAGS = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:" xmlns:CS="http://calendarserver.org/ns/">
  <D:prop>
    <D:resourcetype/>
    <CS:getctag/>
  </D:prop>
</D:propfind>'''

#: The collection's current sync token, taken just before a full read so the
#: next refresh can ask for a delta from it (RFC 6578 section 4: the property
#: is the same token sync-collection hands out). Far cheaper than the
#: alternative, a sync-collection from an empty token, which answers with
#: every card's href and ETag only to throw them away.
PROPFIND_SYNC_TOKEN = '''<?xml version="1.0" encoding="utf-8"?>
<D:propfind xmlns:D="DAV:">
  <D:prop>
    <D:resourcetype/>
    <D:sync-token/>
  </D:prop>
</D:propfind>'''


ADDRESSBOOK_TYPE = qname('C', 'addressbook')
CALENDAR_TYPE = '{urn:ietf:params:xml:ns:caldav}calendar'

#: Any one of these means the account may change the collection's contents.
WRITE_PRIVILEGES = frozenset({'write', 'write-content', 'write-properties',
                              'bind', 'unbind', 'all'})

_COLOR_RE = re.compile(r'^#?([0-9A-Fa-f]{6})(?:[0-9A-Fa-f]{2})?$')


def book_id_for(path: str) -> str:
    """A stable, opaque id for a collection path.

    Derived rather than random so the interface can remember a book's
    visibility, its colour and which one is the default across restarts of
    this process. It is not a secret: it names a collection the signed-in
    account can already reach.
    """
    digest = hashlib.sha256(path.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')[:16]


def normalize_color(raw: str) -> Optional[str]:
    """'#4F8EF7FF' or '4f8ef7' -> '#4f8ef7'. Anything else -> None.

    Alpha is dropped: a colour swatch does not need it, and carrying it
    through would mean every consumer having to cope with two lengths.
    """
    match = _COLOR_RE.match((raw or '').strip())
    return '#' + match.group(1).lower() if match else None


def last_segment(path: str) -> str:
    """The collection's own name in the path, for display and for debugging.

    Never echoed back into a URL: a book is addressed by its id.
    """
    segments = [segment for segment in path.split('/') if segment]
    return segments[-1] if segments else ''


@dataclass
class Book:
    """One address book, as the API reports it."""

    book_id: str
    path: str
    display_name: str
    ctag: Optional[str] = None
    sync_token: Optional[str] = None
    color: Optional[str] = None
    #: None means the server did not say. It is not the same as read-only.
    read_only: Optional[bool] = None
    #: None means not yet established; sync is probed, never assumed absent.
    supports_sync: Optional[bool] = None
    description: str = ''
    max_resource_size: Optional[int] = None
    writable_props: tuple = ('displayname', 'color')

    def to_json(self, contact_count=None, group_count=None) -> dict:
        return {
            'book_id': self.book_id,
            'display_name': self.display_name,
            # The last segment only: useful when two books share a name, and
            # never echoed back into a URL.
            'path_hint': last_segment(self.path),
            'ctag': self.ctag,
            'color': self.color,
            'read_only': self.read_only,
            'supports_sync': self.supports_sync,
            'description': self.description,
            'max_resource_size': self.max_resource_size,
            'writable_props': list(self.writable_props),
            'contact_count': contact_count,
            'group_count': group_count,
        }


@dataclass
class Discovery:
    """What one account's discovery established."""

    principal_path: str
    home_path: str
    books: List[Book] = field(default_factory=list)
    scope: str = 'discover'
    #: Paths and reasons only, never a credential. Surfaced by /api/health so
    #: a person can report exactly what their server answered.
    notes: List[str] = field(default_factory=list)

    def by_id(self, book_id: str) -> Optional[Book]:
        for book in self.books:
            if book.book_id == book_id:
                return book
        return None

    def to_json(self) -> dict:
        return {
            'scope': self.scope,
            'home_known': bool(self.home_path),
            'books': [book.to_json() for book in self.books],
        }


# ---------------------------------------------------------------------------
# Reading the properties
# ---------------------------------------------------------------------------

def _first_href(prop) -> str:
    if prop is None:
        return ''
    href = prop.find(qname('D', 'href'))
    if href is not None and href.text:
        return href.text.strip()
    return (prop.text or '').strip()


def _resource_types(props: dict) -> set:
    node = props.get(qname('D', 'resourcetype'))
    return {child.tag for child in node} if node is not None else set()


def _privileges(props: dict) -> Optional[set]:
    """The local names of the privileges granted, or None if unreported."""
    node = props.get(qname('D', 'current-user-privilege-set'))
    if node is None:
        return None
    names = set()
    for privilege in node.iter():
        if privilege.tag.endswith('}privilege'):
            for granted in privilege:
                names.add(granted.tag.split('}')[-1])
    return names


def _supports_sync(props: dict) -> Optional[bool]:
    """True, False, or None when supported-report-set was not reported.

    None is deliberate and load-bearing: a missing property must never be read
    as 'does not support sync', or a perfectly capable server gets a full
    re-read of every address book on every refresh.
    """
    node = props.get(qname('D', 'supported-report-set'))
    if node is None:
        return None
    for element in node.iter():
        if element.tag == qname('D', 'sync-collection'):
            return True
    return False


def _text(props: dict, key: str) -> str:
    node = props.get(key)
    return (node.text or '').strip() if node is not None else ''


def _book_from_response(href: str, element, home_path: str) -> Optional[Book]:
    """One address book, or None when this response is not one."""
    props = ok_props(element)
    types = _resource_types(props)
    if ADDRESSBOOK_TYPE not in types:
        return None

    try:
        path = urls.as_collection(urls.normalize_href(href, home_path))
    except ValueError as error:
        logger.warning("Ignoring an address book href: %s", error)
        return None

    name = (_text(props, qname('D', 'displayname'))
            or _text(props, qname('C', 'addressbook-description'))
            or last_segment(path)
            or 'Address book')

    privileges = _privileges(props)
    read_only = None if privileges is None else not (privileges & WRITE_PRIVILEGES)

    size = _text(props, qname('C', 'max-resource-size'))
    try:
        max_size = int(size) if size else None
    except ValueError:
        max_size = None

    return Book(
        book_id=book_id_for(path),
        path=path,
        display_name=name,
        ctag=_text(props, qname('CS', 'getctag')) or None,
        sync_token=_text(props, qname('D', 'sync-token')) or None,
        color=normalize_color(_text(props, qname('ICAL', 'calendar-color'))),
        read_only=read_only,
        supports_sync=_supports_sync(props),
        description=_text(props, qname('C', 'addressbook-description')),
        max_resource_size=max_size,
    )


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------

class AuthenticationFailed(Exception):
    """The server refused the credentials."""


def discover(client, username: str) -> Discovery:
    """Authenticate and find this account's address books.

    Raises AuthenticationFailed on a 401, DavError when the server could not
    be reached or answered something unusable.
    """
    root_path = urls.principal_path(username)
    root_url = urls.build_principal_url(username)
    notes = []

    response = client.propfind(root_url, PROPFIND_PRINCIPAL, depth='0')
    if response.status_code in (401, 403):
        raise AuthenticationFailed()
    root = parse_multistatus(response)

    principal_path = root_path
    home_path = ''
    root_is_addressbook = False

    for href, element in iter_responses(root):
        props = ok_props(element)
        if ADDRESSBOOK_TYPE in _resource_types(props):
            root_is_addressbook = True
        found_principal = _first_href(props.get(qname('D', 'current-user-principal')))
        found_home = _first_href(props.get(qname('C', 'addressbook-home-set')))
        if found_principal:
            try:
                principal_path = urls.as_collection(urls.normalize_href(found_principal))
            except ValueError as error:
                notes.append('current-user-principal ignored: %s' % error)
        if found_home:
            try:
                home_path = urls.as_collection(urls.normalize_href(found_home))
            except ValueError as error:
                notes.append('addressbook-home-set ignored: %s' % error)
        break

    if principal_path == root_path:
        notes.append('no current-user-principal; using the configured path %s' % root_path)

    # Step 2: ask the principal for its home set.
    if not home_path and principal_path != root_path:
        try:
            home_response = client.propfind(urls.build_collection_url(principal_path),
                                            PROPFIND_HOME_SET, depth='0')
            if home_response.status_code == 207:
                for _href, element in iter_responses(parse_multistatus(home_response)):
                    found = _first_href(ok_props(element).get(
                        qname('C', 'addressbook-home-set')))
                    if found:
                        home_path = urls.as_collection(urls.normalize_href(found))
                    break
        except (DavError, ValueError) as error:
            notes.append('addressbook-home-set lookup failed: %s' % error)

    if not home_path:
        # Radicale collapses principal and home onto /<user>/.
        home_path = principal_path
        notes.append('no addressbook-home-set; treating %s as the home' % home_path)

    # CARDDAV_SCOPE=single pins exactly the configured collection.
    if config.CARDDAV_SCOPE == 'single':
        return _single_book(client, root_path, principal_path, notes,
                            reason='CARDDAV_SCOPE=single')

    books = _enumerate(client, home_path, notes)

    if not books and root_is_addressbook:
        notes.append('discovery found no address book under %s; falling back to '
                     'the configured collection' % home_path)
        return _single_book(client, root_path, principal_path, notes,
                            reason='the configured URL is itself an address book')

    if root_is_addressbook:
        notes.append(
            'CARDDAV_URL points at an address book collection. GUIVCard now '
            'discovers the whole principal (%d book(s) found). Set CARDDAV_URL '
            'to the user root, or CARDDAV_SCOPE=single, to pin the old '
            'behaviour.' % len(books))
        logger.warning(notes[-1])

    return Discovery(principal_path=principal_path, home_path=home_path,
                     books=books, scope='discover', notes=notes)


def _enumerate(client, home_path: str, notes: List[str]) -> List[Book]:
    """Step 3: every address book directly under the home set."""
    response = client.propfind(urls.build_collection_url(home_path),
                               PROPFIND_BOOKS, depth='1')
    if response.status_code != 207:
        notes.append('listing %s answered %s' % (home_path, response.status_code))
        raise DavError("Could not list the address books (status %s)."
                       % response.status_code, status=response.status_code)

    books = []
    seen = set()
    for href, element in iter_responses(parse_multistatus(response)):
        book = _book_from_response(href, element, home_path)
        if book is None or book.path in seen:
            continue
        seen.add(book.path)
        books.append(book)

    books.sort(key=lambda item: (item.display_name.lower(), item.path))
    logger.info("Discovery found %d address book(s) under %s", len(books), home_path)
    return books


def _single_book(client, root_path: str, principal_path: str,
                 notes: List[str], reason: str) -> Discovery:
    """One pinned collection, the way GUIVCard 2.x addressed its only book."""
    path = urls.as_collection(root_path)
    name = last_segment(path) or 'Contacts'
    book = Book(book_id=book_id_for(path), path=path, display_name=name,
                writable_props=('displayname', 'color'))

    # Fill in what the collection itself reports, so the single-book case is
    # not needlessly poorer than the discovered one.
    try:
        response = client.propfind(urls.build_collection_url(path),
                                   PROPFIND_BOOKS, depth='0')
        if response.status_code == 207:
            for href, element in iter_responses(parse_multistatus(response)):
                found = _book_from_response(href, element, path)
                if found is not None:
                    book = found
                break
    except DavError as error:
        notes.append('could not read %s: %s' % (path, error))

    notes.append('single address book: %s' % reason)
    return Discovery(principal_path=principal_path, home_path=path,
                     books=[book], scope='single', notes=notes)


def refresh_ctags(client, discovery: Discovery) -> dict:
    """One PROPFIND over the home set, returning book_id -> {'ctag': ...}.

    This is the 30-second poll: every book's ctag in a single request, so the
    interface learns which lists to refetch without reading any of them.
    """
    if discovery.scope == 'single' and discovery.books:
        target, depth = discovery.books[0].path, '0'
    else:
        target, depth = discovery.home_path, '1'

    response = client.propfind(urls.build_collection_url(target),
                               PROPFIND_CTAGS, depth=depth)
    if response.status_code != 207:
        raise DavError("Could not check for changes (status %s)."
                       % response.status_code, status=response.status_code)

    state = {}
    for href, element in iter_responses(parse_multistatus(response)):
        props = ok_props(element)
        if ADDRESSBOOK_TYPE not in _resource_types(props):
            continue
        try:
            path = urls.as_collection(urls.normalize_href(href, discovery.home_path))
        except ValueError:
            continue
        state[book_id_for(path)] = {
            'ctag': _text(props, qname('CS', 'getctag')) or None,
        }
    return state
