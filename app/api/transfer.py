"""Moving contacts in, out, and between books.

Export writes the bytes the server stored, unparsed. Round-tripping them
through the reader would be one more chance to lose something, and the point
of an export is that it is a copy rather than an interpretation.

Import is offered as a dry run first. A file can hold thousands of cards, and
being told what will happen before it happens is the difference between a
migration and a gamble.
"""

import logging
from datetime import datetime, timezone

import vobject
from flask import Response, g, jsonify, request

from ..carddav import items
from ..carddav.sync import CACHE
from ..carddav.urls import safe_filename
from ..vcard.parse import card_uids
from ..vcard.values import as_str
from . import current_client, error, invalid_request, require_session, resolve_book
from .writes import _book_or_error, _written

logger = logging.getLogger('guivcard.api.transfer')

#: A bound on one upload, over and above the request size limit.
MAX_CARDS = 10_000


def _book_cards(cache):
    """Every card's text, in a stable order."""
    return [cache.entry(name).text for name in sorted(cache.cards)]


def register(bp):

    @bp.get('/books/<book_id>/export')
    @require_session
    def export_book(book_id):
        book = resolve_book(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        cache = CACHE.for_book(g.username, book)
        cache.refresh(current_client())
        cards = _book_cards(cache)
        if not cards:
            return error('not_found', 'There is nothing to export.')

        # The cards go out as the server stored them, unparsed, including the
        # ones this application cannot read.
        body = '\r\n'.join(card.strip() for card in cards) + '\r\n'
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d')
        name = '%s-%s.vcf' % (book.display_name.replace('"', '') or 'contacts', stamp)
        return Response(
            body.encode('utf-8'),
            mimetype='text/vcard; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename="%s"' % name},
        )

    def _read_upload():
        """The uploaded file's cards, or (None, error) if it cannot be read."""
        upload = request.files.get('vcf')
        if upload is None or not upload.filename:
            return None, error('validation', 'Choose a .vcf file.')

        raw = upload.read()
        if not raw:
            return None, error('validation', 'That file is empty.')

        # Decoded strictly rather than with errors='replace', which silently
        # corrupted a latin-1 card into mojibake and called it a success.
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                text = raw.decode('iso-8859-1')
            except UnicodeDecodeError:
                return None, error('unsupported_media',
                                   'That file is not text GUIVCard can read.')

        try:
            cards = list(vobject.readComponents(text, ignoreUnreadable=True))
        except Exception:
            return None, error('unsupported_media',
                               'That file could not be read as vCard.')
        if len(cards) > MAX_CARDS:
            return None, error('too_large', 'That file holds too many contacts.')
        return cards, None

    def _plan(cards, existing):
        """What an import would do, card by card."""
        seen = set(existing)
        plan = []
        for vobj in cards:
            try:
                uid = as_str(vobj.uid.value).strip() if 'uid' in vobj.contents else ''
                name = as_str(vobj.fn.value) if 'fn' in vobj.contents else ''
            except Exception:
                plan.append({'uid': '', 'display_name': '',
                             'status': 'unreadable'})
                continue
            if uid and uid in seen:
                plan.append({'uid': uid, 'display_name': name,
                             'status': 'already_here'})
                continue
            plan.append({'uid': uid, 'display_name': name or '(no name)',
                         'status': 'would_add'})
            if uid:
                seen.add(uid)
        return plan

    @bp.post('/books/<book_id>/import/preview')
    @require_session
    def preview_import(book_id):
        """What this file would do, without doing any of it."""
        book = resolve_book(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        cards, failure = _read_upload()
        if failure:
            return failure

        cache = CACHE.for_book(g.username, book)
        cache.refresh(current_client())
        plan = _plan(cards, card_uids(_book_cards(cache)))

        return jsonify({
            'total': len(plan),
            'would_add': sum(1 for item in plan if item['status'] == 'would_add'),
            'already_here': sum(1 for item in plan if item['status'] == 'already_here'),
            'unreadable': sum(1 for item in plan if item['status'] == 'unreadable'),
            'items': plan[:500],
            'truncated': len(plan) > 500,
        })

    @bp.post('/books/<book_id>/import')
    @require_session
    def import_into_book(book_id):
        """Add the cards this book does not already hold.

        A card whose UID is already here is skipped rather than merged:
        overwriting somebody's contact with a stale copy out of a file is
        worse than doing nothing, and a bulk operation has no sensible place
        to ask.
        """
        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        cards, failure = _read_upload()
        if failure:
            return failure

        client = current_client()
        cache = CACHE.for_book(g.username, book)
        cache.refresh(client)
        existing = card_uids(_book_cards(cache))

        added = skipped = unreadable = 0
        for vobj in cards:
            try:
                if 'uid' in vobj.contents:
                    uid = as_str(vobj.uid.value).strip()
                else:
                    import uuid as _uuid
                    uid = str(_uuid.uuid4())
                    vobj.add('uid').value = uid
                if uid in existing:
                    skipped += 1
                    continue

                text = vobj.serialize(validate=False)
                filename = items.filename_for(uid)
                status, etag, response = items.create_card(
                    client, book.path, filename, text)
                if status == 412:
                    filename = items.random_filename()
                    status, etag, response = items.create_card(
                        client, book.path, filename, text)
                _written(response, status)
                added += 1
                existing.add(uid)
                if etag:
                    cache.store(filename, etag, text)
            except Exception as problem:
                unreadable += 1
                logger.warning("Import skipped a card: %s", type(problem).__name__)

        cache.invalidate()
        cache.refresh(client)
        logger.info("Import into %s: %d added, %d skipped, %d unreadable",
                    book.path, added, skipped, unreadable)
        return jsonify({'added': added, 'already_here': skipped,
                        'unreadable': unreadable})

    @bp.post('/books/<book_id>/contacts/<filename>/move')
    @require_session
    def move_contact(book_id, filename):
        """Put a contact in another address book.

        Copy, then remove. If the removal fails the contact exists twice,
        which is recoverable and says so; deleting first and failing to write
        would not be.

        The UID is preserved either way. Changing it would make every synced
        client see a deletion and an unrelated creation.
        """
        try:
            safe_filename(filename)
        except ValueError as invalid:
            return invalid_request(invalid)

        source, failure = _book_or_error(book_id)
        if failure:
            return failure

        etag = request.headers.get('If-Match', '').strip()
        if not etag:
            return error('precondition_required',
                         'A move must name the version it is moving.')

        payload = request.get_json(silent=True) or {}
        target, failure = _book_or_error((payload.get('target_book_id') or '').strip())
        if failure:
            return failure
        if target.book_id == source.book_id:
            return error('validation', 'That contact is already in that book.')

        client = current_client()
        current = items.get_card(client, source.path, filename)
        if current is None:
            return error('deleted_elsewhere', 'This contact is no longer there.')

        text, live_etag = current
        if live_etag and live_etag != etag:
            return error('conflict',
                         'This contact changed on the server. Look again '
                         'before moving it.')

        new_name = filename
        status, new_etag, response = items.create_card(
            client, target.path, new_name, text)
        if status == 412:
            new_name = items.random_filename()
            status, new_etag, response = items.create_card(
                client, target.path, new_name, text)
        _written(response, status)

        target_cache = CACHE.for_book(g.username, target)
        if new_etag:
            target_cache.store(new_name, new_etag, text)
        else:
            target_cache.invalidate()

        removed, _response = items.delete_card(client, source.path, filename, etag)
        source_cache = CACHE.for_book(g.username, source)
        if removed in (200, 204, 404):
            source_cache.forget(filename)
            return jsonify({'moved': True, 'book_id': target.book_id,
                            'filename': new_name, 'etag': new_etag})

        # The copy is there and the original is not gone. Said plainly, with
        # what is needed to finish the job, rather than deleting blindly.
        logger.warning("Move copied but could not remove %s (status %s)",
                       filename, removed)
        return jsonify({
            'moved': False, 'copied': True,
            'message': 'Copied, but the original changed and was kept.',
            'book_id': target.book_id, 'filename': new_name, 'etag': new_etag,
            'source': {'book_id': source.book_id, 'filename': filename},
        }), 200
