"""Reading and writing one card on the server.

Every write here is conditional. A create carries If-None-Match: *, so it
cannot overwrite something that appeared at that address meanwhile; an update
and a delete carry If-Match, so they act on the version the person actually
saw. There is no unconditional write in this application, and the API refuses
a request that would be one rather than quietly making it safe.
"""

import logging
import os
import re
from base64 import urlsafe_b64encode
from typing import Optional, Tuple

from . import urls
from .client import DavError

logger = logging.getLogger('guivcard.items')

#: A UID that makes a sane file name. Anything else gets a random one: the
#: name is housekeeping, while the UID is the contact's identity and is never
#: rewritten to suit it.
_SLUG = re.compile(r'^[A-Za-z0-9._-]{1,120}$')


def filename_for(uid: str) -> str:
    """`<uid>.vcf` when the UID allows it, else a random name.

    Naming the file after the UID is what makes a duplicate detectable and an
    import idempotent. Cards already on the server keep whatever name they
    have; nothing is renamed.
    """
    uid = (uid or '').strip()
    if _SLUG.match(uid):
        return '%s.vcf' % uid
    return random_filename()


def random_filename() -> str:
    return '%s.vcf' % urlsafe_b64encode(os.urandom(12)).decode('ascii')


def get_card(client, collection_path: str, filename: str) -> Optional[Tuple[str, str]]:
    """(text, ETag) for one card, or None if it is not there any more."""
    response = client.get(urls.build_item_url(collection_path, filename))
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise DavError("Could not read the contact (status %s)."
                       % response.status_code, status=response.status_code,
                       body=response.text)
    return response.text, (response.headers.get('ETag') or '').strip()


def create_card(client, collection_path: str, filename: str, text: str):
    """PUT a card that must not already be there.

    Returns (status, ETag). A 412 means something is already at that address,
    which the caller answers by trying a different name once.
    """
    response = client.put(
        urls.build_item_url(collection_path, filename),
        text.encode('utf-8'),
        headers={'If-None-Match': '*'},
    )
    return response.status_code, (response.headers.get('ETag') or '').strip(), response


def replace_card(client, collection_path: str, filename: str, text: str, etag: str):
    """PUT over the version named by `etag`, and nothing else.

    Returns (status, ETag, response). 412 is a conflict for the caller to
    resolve; it is never retried unconditionally.
    """
    response = client.put(
        urls.build_item_url(collection_path, filename),
        text.encode('utf-8'),
        headers={'If-Match': etag},
    )
    return response.status_code, (response.headers.get('ETag') or '').strip(), response


def delete_card(client, collection_path: str, filename: str, etag: str):
    """DELETE the version named by `etag`."""
    response = client.delete(
        urls.build_item_url(collection_path, filename),
        headers={'If-Match': etag},
    )
    return response.status_code, response
