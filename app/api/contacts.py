"""Reading contacts: the index, one card, and the photos.

Nothing here writes. Creating, editing and deleting arrive with the editor.
"""

import logging

from flask import Response, g, jsonify, request

from .. import config
from ..carddav import urls
from ..vcard.birthday import split_display
from ..carddav.sync import CACHE
from ..vcard import index as index_module
from ..vcard.parse import contact_from_text, photo_from_text
from ..vcard.photo import THUMBNAILS, thumbnail
from ..vcard.sort import DEFAULT_SORT, SORT_ORDERS
from . import current_client, error, require_session, resolve_book

logger = logging.getLogger('guivcard.api.contacts')

#: Bumped when the shape of an index row changes, so a cached response from an
#: older version of this application is never served against a new interface.
INDEX_SCHEMA = 1


def _book_cache(book_id: str):
    """(book, cache) for an id, or (None, None) if this account has no such book."""
    book = resolve_book(book_id)
    if book is None:
        return None, None
    return book, CACHE.for_book(g.username, book)


def contact_json(book_id: str, filename: str, entry) -> dict:
    """One whole card, in the shape the detail view reads.

    The photo is a descriptor, never the bytes: an inline base64 photo is what
    made the old page heavy, and a separate URL can be cached for a year.
    """
    # Parsed on demand rather than held in the cache: a detail view is
    # occasional, and keeping a parsed copy of every card beside its text
    # would double what the cache costs for no gain on the list.
    contact = contact_from_text(entry.text)
    photo = None
    if contact.get('photo'):
        version = index_module.photo_version(entry.etag)
        photo = {
            'url': '/api/books/%s/contacts/%s/photo?v=%s' % (book_id, filename, version),
            'mime': contact.get('photo_mime'),
        }

    return {
        'id': '%s/%s' % (book_id, filename),
        'book_id': book_id,
        'filename': filename,
        'etag': entry.etag,
        'uid': contact.get('uid', ''),
        'kind': contact.get('kind', 'individual'),
        'display_name': contact.get('name', ''),
        'name': {
            'given': contact.get('first_name', ''),
            'family': contact.get('last_name', ''),
            'prefix': contact.get('name_prefix', ''),
            'middle': contact.get('name_middle', ''),
            'suffix': contact.get('name_suffix', ''),
        },
        'org': contact.get('org', ''),
        'org_units': contact.get('org_units', []),
        'emails': contact.get('emails', []),
        'phones': contact.get('phones', []),
        'addresses': contact.get('addresses', []),
        'urls': contact.get('urls', []),
        'birthday': {
            # Both: the parts for an interface that knows the reader's
            # language, and the text exactly as stored for a card that holds
            # something no calendar can represent.
            'text': contact.get('birthday', ''),
            'parts': split_display(contact.get('birthday', '')),
        },
        'note': contact.get('note', ''),
        'categories': contact.get('categories', []),
        'favourite': contact.get('favourite', False),
        'initials': contact.get('initials', '?'),
        'photo': photo,
        # A photo the card only links to. Shown as an address, never loaded.
        'photo_uri': contact.get('photo_uri', ''),
        # Everything the editor cannot write, shown so a person can tell it is
        # still there. Each entry names its property so it can be translated.
        'extra': contact.get('extra', []),
    }


def register(bp):

    @bp.get('/books/<book_id>/contacts')
    @require_session
    def contact_index(book_id):
        """Every contact in one book, as slim rows.

        A photo is not inline here. The row says whether there is one, and the
        interface fetches it lazily from the photo endpoint, which is what
        keeps a five-thousand-card book to a few hundred kilobytes.
        """
        book, cache = _book_cache(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        sort_by = request.args.get('sort') or DEFAULT_SORT
        if sort_by not in SORT_ORDERS:
            sort_by = DEFAULT_SORT

        cache.refresh(current_client(), force=request.args.get('refresh') == '1')
        CACHE.evict_if_needed()

        rows = cache.sorted_rows(sort_by)
        total = len(rows)

        # The interface filters its own copy of the index. The query parameter
        # is the fallback for a book too large to send whole.
        needle = (request.args.get('q') or '').strip().lower()
        if needle:
            rows = [row for row in rows if index_module.matches(row, needle)]

        truncated = len(rows) > config.INDEX_MAX_CONTACTS
        if truncated:
            rows = rows[:config.INDEX_MAX_CONTACTS]

        # Weak, because the body also depends on the sort and on the schema.
        tag = 'W/"%s|%s|%s|%s"' % (cache.ctag or 'none', INDEX_SCHEMA, sort_by,
                                   needle or '-')
        if not truncated and request.headers.get('If-None-Match') == tag:
            return Response(status=304, headers={'ETag': tag})

        body = jsonify({
            'book_id': book_id,
            'ctag': cache.ctag,
            'sort': sort_by,
            'count': total,
            'group_count': len(cache.rows('group')),
            'unreadable_count': cache.unreadable_count,
            'truncated': truncated,
            'contacts': rows,
        })
        body.headers['ETag'] = tag
        return body

    @bp.get('/books/<book_id>/contacts/<filename>')
    @require_session
    def contact_detail(book_id, filename):
        """One whole card, extended properties included."""
        try:
            urls.safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, cache = _book_cache(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        # Served from the cache without asking Radicale first: see
        # entry_for_read for why a read can afford to, and a write cannot.
        entry = cache.entry_for_read(current_client(), filename)
        if entry is None:
            return error('not_found', 'No such contact.')
        if entry.unreadable:
            return error('validation',
                         'This card could not be read, so it is not shown. '
                         'It is left exactly as it is and still exports.')

        body = jsonify(contact_json(book_id, filename, entry))
        body.headers['ETag'] = entry.etag
        return body

    @bp.get('/books/<book_id>/contacts/<filename>/photo')
    @require_session
    def contact_photo(book_id, filename):
        """The card's photo, served from the cache and cached in the browser.

        With ?v= carrying the card's version the answer can be cached
        immutably: a changed card is a changed URL, so there is never a
        revalidation round trip and never a stale avatar.
        """
        try:
            urls.safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, cache = _book_cache(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        entry = cache.entry_for_read(current_client(), filename)
        if entry is None:
            return error('not_found', 'No such contact.')

        wants_thumbnail = request.args.get('size') == 'thumb'
        key = (book_id, filename, entry.etag, wants_thumbnail)
        found = THUMBNAILS.get(key) if wants_thumbnail else None

        if found is None:
            extracted = photo_from_text(entry.text)
            if extracted is None:
                return error('not_found', 'This contact has no photo.')
            data, mime = extracted
            if mime is None:
                # Bytes we cannot identify are not echoed back under a guessed
                # content type.
                return error('unsupported_media',
                             'This photo is in a format GUIVCard cannot identify.')
            if wants_thumbnail:
                try:
                    data, mime = thumbnail(data)
                except ValueError:
                    pass  # serve the original rather than nothing
                THUMBNAILS.put(key, (data, mime))
            found = (data, mime)

        data, mime = found
        response = Response(data, mimetype=mime)
        response.headers['ETag'] = '"%s-photo"' % index_module.photo_version(entry.etag)
        response.headers['Content-Disposition'] = 'inline'
        if request.args.get('v'):
            response.headers['Cache-Control'] = 'private, max-age=31536000, immutable'
        else:
            response.headers['Cache-Control'] = 'private, max-age=0, must-revalidate'
        return response
