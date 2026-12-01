"""The REPORT bodies this application sends, and how it reads the answers.

The addressbook-query body is the one GUIVCard has always sent, unchanged.
"""

import logging
from xml.sax.saxutils import escape

from xml.etree import ElementTree

from .client import DavError, iter_responses, parse_multistatus, qname

logger = logging.getLogger('guivcard.report')


ADDRESSBOOK_QUERY = '''<?xml version="1.0" encoding="utf-8" ?>
<C:addressbook-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav">
    <D:prop>
        <D:getetag/>
        <C:address-data/>
    </D:prop>
</C:addressbook-query>'''

#: The name the single-page application used, kept so nothing that already
#: imports it has to change.
REPORT_BODY = ADDRESSBOOK_QUERY


SYNC_COLLECTION = '''<?xml version="1.0" encoding="utf-8" ?>
<D:sync-collection xmlns:D="DAV:">
    <D:sync-token>%s</D:sync-token>
    <D:sync-level>1</D:sync-level>
    <D:prop><D:getetag/></D:prop>
</D:sync-collection>'''

#: An empty sync-token asks for the whole collection *and* a token, which is
#: how a token is obtained when PROPFIND did not report one.
SYNC_COLLECTION_INITIAL = '''<?xml version="1.0" encoding="utf-8" ?>
<D:sync-collection xmlns:D="DAV:">
    <D:sync-token/>
    <D:sync-level>1</D:sync-level>
    <D:prop><D:getetag/></D:prop>
</D:sync-collection>'''


def sync_collection_body(token: str = '') -> str:
    """The delta request. An empty token seeds the collection."""
    if not token:
        return SYNC_COLLECTION_INITIAL
    return SYNC_COLLECTION % escape(token)


def multiget_body(hrefs) -> str:
    """Ask for the cards of specific hrefs, in one request.

    Callers chunk the list: a five-thousand-card first sync must not build one
    enormous request body.
    """
    lines = ''.join('    <D:href>%s</D:href>\n' % escape(href) for href in hrefs)
    return (
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        '<C:addressbook-multiget xmlns:D="DAV:" '
        'xmlns:C="urn:ietf:params:xml:ns:carddav">\n'
        '    <D:prop><D:getetag/><C:address-data/></D:prop>\n'
        '%s'
        '</C:addressbook-multiget>' % lines
    )


def report_addressbook_query(client, collection_url: str) -> bytes:
    """Run the addressbook-query REPORT and return its body.

    Shared by the contact index, the export and the import's duplicate check.
    """
    response = client.report(collection_url, ADDRESSBOOK_QUERY, depth='1')
    if response.status_code != 207:
        logger.error("REPORT failed: %s", response.status_code)
        raise DavError("Could not read the address book (status %s)."
                       % response.status_code,
                       status=response.status_code, body=response.text)
    return response.content


def report_multiget(client, collection_url: str, hrefs) -> bytes:
    """Fetch the named cards. Returns the multistatus body."""
    response = client.report(collection_url, multiget_body(hrefs), depth='1')
    parse_multistatus(response)  # raises DavError on anything but a 207
    return response.content


def parse_sync_collection(content: bytes):
    """(changed hrefs, removed hrefs, new token) from a sync-collection answer.

    A response carrying an ETag is a card that was created or changed; a bare
    response with a 404 status is one that was removed. The token at the end
    is what the next delta asks from.
    """
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        raise DavError("The server's sync answer could not be parsed.") from error

    changed, removed = [], []
    for href, element in iter_responses(root):
        status = element.findtext(qname('D', 'status'), '')
        if '404' in status:
            removed.append(href)
            continue
        changed.append(href)

    token = (root.findtext(qname('D', 'sync-token'), '') or '').strip()
    return changed, removed, token


def is_invalid_token(response) -> bool:
    """Whether the server rejected the token we offered.

    Normal rather than exceptional: Radicale prunes old tokens, so this is
    logged at INFO and answered with a full read.
    """
    if response.status_code not in (403, 409):
        return False
    return b'valid-sync-token' in (response.content or b'')


def report_sync_collection(client, collection_url: str, token: str):
    """Ask for what changed. Returns (changed, removed, token) or None.

    None means the server would not or could not answer a delta, and the
    caller reads the collection in full instead.
    """
    response = client.report(collection_url, sync_collection_body(token), depth='1')
    if response.status_code != 207:
        if is_invalid_token(response):
            logger.info("The sync token was refused; reading %s in full.",
                        collection_url)
        else:
            logger.info("sync-collection answered %s; reading %s in full.",
                        response.status_code, collection_url)
        return None
    return parse_sync_collection(response.content)
