"""Creating, renaming and removing an address book.

The path segment of a new collection is a uuid4 that GUIVCard chooses; the
name the person typed is only ever a property. That is deliberate: renaming a
book is then a PROPPATCH rather than a move, so no client syncing that book
loses its sync state to a rename.

A 207 is not a success. A PROPPATCH answers 207 even when it refused every
property individually, so the propstat is read rather than the status line.
"""

import logging
import uuid
from xml.sax.saxutils import escape

from . import urls
from .client import DavError, iter_responses, parse_multistatus, propstat_statuses, qname

logger = logging.getLogger('guivcard.collections')

MKCOL_BODY = '''<?xml version="1.0" encoding="utf-8"?>
<D:mkcol xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"
         xmlns:ICAL="http://apple.com/ns/ical/">
  <D:set>
    <D:prop>
      <D:resourcetype>
        <D:collection/>
        <C:addressbook/>
      </D:resourcetype>
      <D:displayname>%s</D:displayname>
    </D:prop>
  </D:set>
</D:mkcol>'''


def _proppatch_body(display_name=None, color=None) -> str:
    sets, removes = [], []
    if display_name is not None:
        sets.append('<D:displayname>%s</D:displayname>' % escape(display_name))
    if color is not None:
        if color:
            sets.append('<ICAL:calendar-color>%s</ICAL:calendar-color>' % escape(color))
        else:
            removes.append('<ICAL:calendar-color/>')

    body = ''
    if sets:
        body += '<D:set><D:prop>%s</D:prop></D:set>' % ''.join(sets)
    if removes:
        body += '<D:remove><D:prop>%s</D:prop></D:remove>' % ''.join(removes)
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<D:propertyupdate xmlns:D="DAV:" '
            'xmlns:ICAL="http://apple.com/ns/ical/">%s</D:propertyupdate>' % body)


def create_addressbook(client, home_path: str, display_name: str) -> str:
    """Make a new address book under the home set. Returns its path.

    Two round trips on purpose. MKCOL creates it with its name; the PROPPATCH
    that follows sets everything else and reports what the server would not
    accept, which is the only way to find out whether a colour will stick.
    """
    for attempt in range(2):
        path = urls.as_collection(
            urls.as_collection(home_path) + uuid.uuid4().hex)
        response = client.mkcol(urls.build_collection_url(path),
                                MKCOL_BODY % escape(display_name))
        if response.status_code in (200, 201):
            logger.info("Created an address book at %s", path)
            return path
        if response.status_code == 405 and attempt == 0:
            # Something is already there. The name is housekeeping, so it is
            # the name that gives way.
            continue
        raise DavError("The server refused to create the address book "
                       "(status %s)." % response.status_code,
                       status=response.status_code, body=response.text)
    raise DavError("Could not find a free name for the new address book.")


def set_properties(client, path: str, display_name=None, color=None) -> dict:
    """PROPPATCH, reporting which properties the server actually accepted.

    Returns {property name: accepted}. A colour the server refuses is not a
    failure of the rename that went with it, so the caller is told per
    property rather than being handed one verdict for both.
    """
    if display_name is None and color is None:
        return {}

    response = client.proppatch(urls.build_collection_url(path),
                                _proppatch_body(display_name, color))
    if response.status_code != 207:
        raise DavError("The server refused the change (status %s)."
                       % response.status_code, status=response.status_code,
                       body=response.text)

    accepted = {}
    for _href, element in iter_responses(parse_multistatus(response)):
        for name, status in propstat_statuses(element).items():
            accepted[name] = status is not None and 200 <= status < 300
    return {
        'displayname': accepted.get(qname('D', 'displayname'), display_name is None),
        'color': accepted.get(qname('ICAL', 'calendar-color'), color is None),
    }


def delete_collection(client, path: str) -> None:
    response = client.delete(urls.build_collection_url(path))
    if response.status_code not in (200, 202, 204, 404):
        raise DavError("The server refused to delete the address book "
                       "(status %s)." % response.status_code,
                       status=response.status_code, body=response.text)
