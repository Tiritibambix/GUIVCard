"""The address books, and the one request that checks all of them for changes."""

import logging

from flask import jsonify, request

from ..carddav.discovery import refresh_ctags
from . import current_client, current_discovery, require_session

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
        books = []
        for book in found.books:
            current = state.get(book.book_id) or {}
            ctag = current.get('ctag')
            books.append({
                'book_id': book.book_id,
                'ctag': ctag,
                # True when this book is worth refetching. A server with no
                # ctag at all reports None, and the interface refetches.
                'changed': None if ctag is None else ctag != book.ctag,
            })
        return jsonify({'books': books})
