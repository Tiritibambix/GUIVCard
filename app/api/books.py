"""The address books, and the one request that checks all of them for changes."""

import logging

from flask import g, jsonify, request

from ..carddav import collections as dav_collections
from ..carddav.discovery import normalize_color, refresh_ctags
from ..carddav.sync import CACHE
from . import current_client, current_discovery, error, require_session, resolve_book

logger = logging.getLogger('guivcard.api.books')


def register(bp):

    @bp.get('/books')
    @require_session
    def list_books():
        """Every address book this account can reach.

        contact_count is null until a book has been read once: a count of zero
        and a count not yet known are different things, and showing the first
        where the second is true is how an interface tells a user their
        address book is empty when it is merely still loading.
        """
        force = request.args.get('refresh') == '1'
        return jsonify(current_discovery(force=force).to_json())

    @bp.post('/books/refresh')
    @require_session
    def rediscover():
        """Look again, for a book another client has just created or removed."""
        return jsonify(current_discovery(force=True).to_json())

    @bp.post('/books')
    @require_session
    def create_book():
        """Make a new address book.

        Its path is a uuid4 we choose; the name is a property. Renaming is
        then a PROPPATCH rather than a move, so a client syncing the book does
        not lose its place to a rename.
        """
        found = current_discovery()
        if found.scope == 'single':
            return error('read_only',
                         'This GUIVCard is pinned to one address book.')

        payload = request.get_json(silent=True) or {}
        name = (payload.get('display_name') or '').strip()
        if not name:
            return error('validation', 'An address book needs a name.')
        if len(name) > 200:
            return error('validation', 'That name is too long.')

        client = current_client()
        path = dav_collections.create_addressbook(client, found.home_path, name)
        accepted = dav_collections.set_properties(
            client, path, color=normalize_color(payload.get('color') or ''))

        refreshed = current_discovery(force=True)
        book = next((item for item in refreshed.books if item.path == path), None)
        if book is None:
            return error('upstream_error',
                         'The address book was created but cannot be found.')
        answer = book.to_json()
        answer['writable_props'] = _writable_props(accepted)
        return jsonify(answer), 201

    @bp.patch('/books/<book_id>')
    @require_session
    def rename_book(book_id):
        """Change a book's name or colour.

        The two are reported separately: a server that will not store a colour
        has not failed the rename, and saying so is the only way the interface
        can stop offering a picker that does nothing.
        """
        book = resolve_book(book_id)
        if book is None:
            return error('not_found', 'No such address book.')
        if book.read_only is True:
            return error('read_only', 'This address book is read-only.')

        payload = request.get_json(silent=True) or {}
        name = payload.get('display_name')
        if name is not None:
            name = str(name).strip()
            if not name:
                return error('validation', 'An address book needs a name.')

        color = payload.get('color')
        if color is not None:
            color = normalize_color(str(color)) if str(color).strip() else ''
            if color is None:
                return error('validation', 'That is not a colour.')

        if name is None and color is None:
            return error('validation', 'That change says nothing to do.')

        accepted = dav_collections.set_properties(
            current_client(), book.path, display_name=name, color=color)

        refreshed = current_discovery(force=True)
        updated = refreshed.by_id(book_id)
        answer = (updated or book).to_json()
        answer['writable_props'] = _writable_props(accepted)
        return jsonify(answer)

    @bp.delete('/books/<book_id>')
    @require_session
    def delete_book(book_id):
        """Remove an address book, and everything in it.

        Guarded twice, because this is the one action here that cannot be
        undone: the caller must say how many contacts it believed were inside,
        and the last remaining book cannot go at all.
        """
        found = current_discovery()
        book = found.by_id(book_id)
        if book is None:
            return error('not_found', 'No such address book.')
        if book.read_only is True:
            return error('read_only', 'This address book is read-only.')
        if len(found.books) <= 1:
            return error('last_book',
                         'This is the only address book left.')

        cache = CACHE.for_book(g.username, book)
        cache.refresh(current_client())
        expected = request.args.get('confirm_count')
        if expected is None or not expected.isdigit():
            return error('validation',
                         'A deletion must say how many contacts it expects.')
        if int(expected) != len(cache.rows()) + len(cache.rows('group')):
            return error('conflict',
                         'This address book no longer holds what you were '
                         'shown. Look again before deleting it.')

        dav_collections.delete_collection(current_client(), book.path)
        CACHE.drop_account(g.username)
        current_discovery(force=True)
        return '', 204

    @bp.get('/sync')
    @require_session
    def sync_state():
        """Every book's ctag, in one PROPFIND.

        This is what the interface polls. It reads no contacts at all, so the
        cost of knowing that nothing has changed is a single request however
        many thousand cards the account holds.
        """
        found = current_discovery()
        state = refresh_ctags(current_client(), found)
        # Only the ctags, and no verdict on them. This used to say whether
        # each book had changed, by comparing with the ctag discovery saw at
        # sign-in — which never moves. After the first edit anywhere, every
        # poll called that book changed and the list was refetched every
        # thirty seconds for the rest of the session. Only the interface knows
        # which version of each list it is showing, so it compares.
        books = [{'book_id': book.book_id,
                  'ctag': (state.get(book.book_id) or {}).get('ctag')}
                 for book in found.books]
        return jsonify({'books': books})


def _writable_props(accepted: dict) -> list:
    """Which properties this server actually stores, for the interface.

    A colour Radicale refuses is not worth a picker that silently does
    nothing; the interface keeps one locally instead.
    """
    props = []
    if accepted.get('displayname', True):
        props.append('displayname')
    if accepted.get('color', True):
        props.append('color')
    return props
