"""Creating, changing and deleting a contact.

Every write is conditional, and the three failures a conditional write can
meet are answered differently on purpose:

  428  The request carried no If-Match. GUIVCard would not know which version
       it was replacing, so it writes nothing rather than overwriting whatever
       is there now.
  409  The card changed on the server since the person loaded it. The answer
       carries the server's current version, so the interface can show what it
       is up against instead of just refusing.
  410  The card is gone. An edit offers to recreate it; a delete is simply
       done, because the outcome the person wanted is the outcome they have.

None of these discards the person's work, which is what the page this replaces
did on every 412: "Nothing was saved — reload and make your change again."
"""

import logging
import uuid

import vobject
from flask import g, jsonify, request

from ..carddav import items
from ..carddav.client import DavError
from ..carddav.sync import CACHE
from ..carddav.urls import safe_filename
from ..vcard.build import build_new_vcard, serialize_updated_vcard
from ..vcard.merge import diff
from ..vcard.payload import contact_data_from_json
from . import current_client, error, require_session, resolve_book
from .contacts import contact_json

logger = logging.getLogger('guivcard.api.writes')

#: Statuses a CardDAV server may answer a successful write with.
WRITTEN = (200, 201, 204)


def _book_or_error(book_id: str):
    book = resolve_book(book_id)
    if book is None:
        return None, error('not_found', 'No such address book.')
    if book.read_only is True:
        # read_only is None when the server did not say, and that stays
        # editable: refusing on a guess would lock someone out of their own
        # address book because their server omits a property.
        return None, error('read_only', 'This address book is read-only.')
    return book, None


def _if_match() -> str:
    return (request.headers.get('If-Match') or '').strip()


def _conflict(client, book, filename, submitted=None, hint=None, etag=''):
    """Answer a failed condition with what the server actually holds now.

    Not just a refusal: the answer carries the server's version, what the
    person was trying to save, and a field-by-field account of who moved what.
    Most races are not disagreements at all, and the interface settles those
    without ever showing a dialog.
    """
    current = items.get_card(client, book.path, filename)
    cache = CACHE.for_book(g.username, book)

    if current is None:
        cache.forget(filename)
        body = {
            'error': 'deleted_elsewhere',
            'message': 'This contact was deleted somewhere else.',
        }
        if submitted is not None:
            # Handed back so the interface can offer to recreate it rather
            # than let the edit evaporate.
            body['submitted'] = submitted
        return jsonify(body), 410

    # Not `etag`: that parameter is the version the caller *tried*, and it is
    # what the three-way diff looks the base up by. Overwriting it here made
    # the diff compare the server's card with itself, so a real disagreement
    # read as "nothing in contention" and the interface would have retried
    # straight over the other side's change.
    text, live_etag = current
    row = cache.store(filename, live_etag, text)
    entry = cache.entry(filename)
    body = {
        'error': 'conflict',
        'message': 'This contact changed on the server while you were editing it.',
        'current': contact_json(book.book_id, filename, entry) if entry else None,
        'current_etag': live_etag,
    }
    if row is None:
        body['current'] = None
    if submitted is not None:
        body['submitted'] = submitted
        # The version they started from, if this process still has it.
        base = cache.base_for(filename, etag) if etag else None
        body.update(diff(base, submitted, text))
    if hint:
        body['action_hint'] = hint
    return jsonify(body), 409


def _written(response, status):
    """Raise unless the server accepted the write."""
    if status in WRITTEN:
        return
    if status == 413:
        raise DavError("The CardDAV server refused the contact for its size.",
                       status=413)
    raise DavError("The CardDAV server refused the write (status %s)." % status,
                   status=status, body=getattr(response, 'text', ''))


def _apply_and_write(book, filename: str, etag: str, data: dict, submitted):
    """Read the card, apply `data` onto it, and replace that exact version.

    Shared by every change, the photo included, because they are all the same
    operation: a whole card is read, the fields this application owns are
    applied onto it, and the result replaces the version the person saw. That
    is what keeps a property GUIVCard has never heard of on the card.
    """
    client = current_client()
    cache = CACHE.for_book(g.username, book)

    current = items.get_card(client, book.path, filename)
    if current is None:
        cache.forget(filename)
        return jsonify({'error': 'deleted_elsewhere',
                        'message': 'This contact was deleted somewhere else.',
                        'submitted': submitted}), 410

    text, live_etag = current
    if live_etag and live_etag != etag:
        # Checked before the write rather than after: there is no point
        # sending a PUT the server is certain to refuse.
        return _conflict(client, book, filename, submitted=submitted, etag=etag)

    try:
        vobj = vobject.readOne(text)
    except Exception as unreadable:
        logger.warning("Refusing to rewrite an unreadable card: %s", unreadable)
        return error('validation',
                     'This card cannot be read, so GUIVCard will not '
                     'rewrite it. It is left exactly as it is.')

    updated = serialize_updated_vcard(vobj, data)
    status, new_etag, response = items.replace_card(
        client, book.path, filename, updated, etag)

    if status == 412:
        return _conflict(client, book, filename, submitted=submitted, etag=etag)
    if status == 404:
        cache.forget(filename)
        return jsonify({'error': 'deleted_elsewhere',
                        'message': 'This contact was deleted somewhere else.',
                        'submitted': submitted}), 410
    _written(response, status)

    if new_etag:
        cache.store(filename, new_etag, updated)
    else:
        cache.forget(filename)
    cache.refresh(client)

    entry = cache.entry(filename)
    body = jsonify(contact_json(book.book_id, filename, entry) if entry else
                   {'id': '%s/%s' % (book.book_id, filename), 'etag': new_etag})
    body.headers['ETag'] = new_etag
    return body


def register(bp):

    @bp.post('/books/<book_id>/contacts')
    @require_session
    def create_contact(book_id):
        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        payload = request.get_json(silent=True) or {}
        data = contact_data_from_json(payload)
        if not data.get('FN'):
            return error('validation', 'A new contact needs a name.')

        uid = (payload.get('uid') or '').strip() or str(uuid.uuid4())
        data['UID'] = uid
        text = build_new_vcard(data)

        client = current_client()
        cache = CACHE.for_book(g.username, book)

        # Named after the UID, so a duplicate is detectable and an import is
        # idempotent. If something is already there, the name is housekeeping
        # and the UID is identity, so only the name gives way.
        filename = items.filename_for(uid)
        status, etag, response = items.create_card(client, book.path, filename, text)
        if status == 412:
            filename = items.random_filename()
            status, etag, response = items.create_card(client, book.path,
                                                       filename, text)
        _written(response, status)

        if etag:
            cache.store(filename, etag, text)
        else:
            # No ETag back, so nothing is recorded: a guessed one is a lost
            # update waiting to happen.
            cache.invalidate()
        cache.refresh(client)

        entry = cache.entry(filename)
        body = jsonify(contact_json(book_id, filename, entry) if entry else
                       {'id': '%s/%s' % (book_id, filename), 'filename': filename,
                        'etag': etag, 'uid': uid})
        body.headers['ETag'] = etag
        return body, 201

    @bp.patch('/books/<book_id>/contacts/<filename>')
    @require_session
    def update_contact(book_id, filename):
        try:
            safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        etag = _if_match()
        if not etag:
            return error('precondition_required',
                         'A change must name the version it is replacing.')

        payload = request.get_json(silent=True) or {}
        data = contact_data_from_json(payload)
        if not data:
            return error('validation', 'That change says nothing to do.')

        return _apply_and_write(book, filename, etag, data, payload)

    @bp.put('/books/<book_id>/contacts/<filename>/photo')
    @require_session
    def set_photo(book_id, filename):
        """Replace the card's photo with an uploaded image.

        Its own endpoint, and multipart, so the change above stays pure JSON
        and can reject every other content type outright. What arrives is not
        trusted: whatever shape the interface cropped it into, the bytes go
        through the same decode, straighten, strip and bound as they always
        did, so the promise that a photo carries no EXIF is kept on the server
        rather than in the browser.
        """
        try:
            safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        etag = _if_match()
        if not etag:
            return error('precondition_required',
                         'A change must name the version it is replacing.')

        upload = request.files.get('photo')
        if upload is None or not upload.filename:
            return error('validation', 'No image was sent.')

        raw = upload.read()
        if not raw:
            return error('validation', 'That image is empty.')

        # normalize_photo raises ValueError for anything it cannot decode,
        # which the blueprint turns into a validation error.
        return _apply_and_write(book, filename, etag, {'PHOTO': raw},
                                {'photo': 'replaced'})

    @bp.delete('/books/<book_id>/contacts/<filename>/photo')
    @require_session
    def remove_photo(book_id, filename):
        try:
            safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        etag = _if_match()
        if not etag:
            return error('precondition_required',
                         'A change must name the version it is replacing.')

        return _apply_and_write(book, filename, etag, {'REMOVE_PHOTO': True},
                                {'photo': 'removed'})

    @bp.delete('/books/<book_id>/contacts/<filename>')
    @require_session
    def delete_contact(book_id, filename):
        try:
            safe_filename(filename)
        except ValueError as invalid:
            return error('validation', str(invalid))

        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        etag = _if_match()
        if not etag:
            return error('precondition_required',
                         'A deletion must name the version it is removing.')

        client = current_client()
        cache = CACHE.for_book(g.username, book)
        status, response = items.delete_card(client, book.path, filename, etag)

        if status == 404:
            # Already gone. The outcome asked for is the outcome there is, so
            # this is reported as done rather than as a failure.
            cache.forget(filename)
            return jsonify({'error': 'deleted_elsewhere',
                            'message': 'This contact was already deleted.'}), 410
        if status == 412:
            return _conflict(client, book, filename, hint='confirm_delete')
        _written(response, status)

        cache.forget(filename)
        cache.refresh(client)
        return '', 204
