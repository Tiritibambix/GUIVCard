"""The slim row the contact list is built from.

An address book is sent to the interface as an index, not as a list of whole
contacts. The reason is arithmetic: a card with a photo is tens of kilobytes
of base64, so five thousand of them is tens of megabytes, which is what made
the old single page unusable on a large address book. A row is about 180 bytes,
so the same book is a few hundred kilobytes gzipped and arrives in one request.

A photo is therefore never inline. The row says whether there is one and under
which version, and the interface fetches it from its own endpoint, where it can
be cached for a year because the URL changes whenever the card does.
"""

import hashlib

from .. import config
from .sort import sort_key_string


def photo_version(etag: str) -> str:
    """A short, URL-safe stand-in for the card's ETag.

    An ETag may be quoted or weak, so it is hashed rather than put in a query
    string as it came. It changes whenever the card changes, which is what
    lets the photo response be cached immutably.
    """
    return hashlib.sha256((etag or '').encode('utf-8')).hexdigest()[:12]


def truncate_haystack(search: str) -> str:
    """Bound the search text one row contributes.

    Without this, a contact with a very long NOTE would weigh more in the
    index than a hundred ordinary ones.
    """
    limit = config.SEARCH_HAYSTACK_MAX
    if len(search) <= limit:
        return search
    # Cut on a word boundary so the tail of the index is not a partial token.
    cut = search[:limit]
    space = cut.rfind(' ')
    return cut[:space] if space > limit // 2 else cut


def slim_row(book_id: str, filename: str, etag: str, contact: dict) -> dict:
    """One index row, derived once when the cache is filled."""
    version = photo_version(etag)
    has_photo = bool(contact.get('photo'))
    return {
        'id': '%s/%s' % (book_id, filename),
        'book_id': book_id,
        'filename': filename,
        'etag': etag,
        'uid': contact.get('uid', ''),
        'kind': contact.get('kind', 'individual'),
        'display_name': contact.get('name', ''),
        'family_name': contact.get('last_name', ''),
        'given_name': contact.get('first_name', ''),
        'sort_key': sort_key_string(contact),
        'org': contact.get('org', ''),
        'initials': contact.get('initials', '?'),
        'primary_email': contact.get('email', ''),
        'email_count': len(contact.get('emails') or ()),
        'primary_phone': contact.get('phone', ''),
        'phone_count': len(contact.get('phones') or ()),
        'categories': list(contact.get('categories') or ()),
        'favourite': bool(contact.get('favourite')),
        'has_photo': has_photo,
        'photo_url': (
            '/api/books/%s/contacts/%s/photo?v=%s' % (book_id, filename, version)
            if has_photo else None
        ),
        'search': truncate_haystack(contact.get('search', '')),
    }


def matches(row: dict, needle: str) -> bool:
    """Whether one row answers a search, for the server-side fallback.

    The interface filters on its own copy of the index; this is only used when
    the book was too large to send whole.
    """
    return needle in row.get('search', '')
