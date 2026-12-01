"""Group cards, labels, and the star.

A group is a contact whose KIND is `group`, so it is created, changed and
deleted through the same conditional writes as anyone else. What is particular
to it lives in app/vcard/groups.py: which of the two spellings a card uses,
and the rule that a member this book cannot see is never dropped.

Favourites ride in CATEGORIES rather than a private extension, so a starred
contact reaches every other client as a visible label instead of something
most of them strip.
"""

import logging
import uuid

import vobject
from flask import g, jsonify, request

from .. import config
from ..carddav import items
from ..carddav.sync import CACHE
from ..carddav.urls import safe_filename
from ..vcard import groups as vgroups
from ..vcard.build import build_new_vcard
from ..vcard.parse import contact_from_text
from . import current_client, error, require_session, resolve_book
from .writes import _apply_and_write, _book_or_error, _if_match, _written

logger = logging.getLogger('guivcard.api.groups')


def _uid_index(cache) -> dict:
    """uid -> filename, for resolving members to contacts in this book."""
    return {row['uid']: row['filename']
            for row in cache.rows() + cache.rows('group') if row.get('uid')}


def register(bp):

    @bp.get('/books/<book_id>/groups')
    @require_session
    def list_groups(book_id):
        book = resolve_book(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        cache = CACHE.for_book(g.username, book)
        cache.refresh(current_client())
        index = _uid_index(cache)

        found = []
        for row in cache.rows('group'):
            entry = cache.entry(row['filename'])
            if entry is None:
                continue
            try:
                summary = vgroups.group_summary(vobject.readOne(entry.text), index)
            except Exception:
                continue
            summary.update({
                'id': row['id'], 'book_id': book_id,
                'filename': row['filename'], 'etag': entry.etag,
                'uid': row['uid'],
            })
            found.append(summary)

        found.sort(key=lambda item: item['name'].lower())
        return jsonify({'groups': found})

    @bp.post('/books/<book_id>/groups')
    @require_session
    def create_group(book_id):
        book, failure = _book_or_error(book_id)
        if failure:
            return failure

        payload = request.get_json(silent=True) or {}
        name = (payload.get('name') or '').strip()
        if not name:
            return error('validation', 'A group needs a name.')

        members = payload.get('member_uids') or []
        if not isinstance(members, list):
            return error('validation', 'Members must be a list.')

        uid = str(uuid.uuid4())
        text = build_new_vcard({'FN': name, 'UID': uid})
        vobj = vobject.readOne(text)
        # Apple's spelling: build_new_vcard writes VERSION:3.0, and that is
        # the form the clients people actually sync with understand.
        vgroups.make_group(vobj, name, style='apple')
        vgroups.apply_members(vobj, [str(value) for value in members])
        text = vobj.serialize(validate=False)

        client = current_client()
        cache = CACHE.for_book(g.username, book)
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
            cache.invalidate()
        cache.refresh(client)

        return jsonify({'id': '%s/%s' % (book_id, filename),
                        'book_id': book_id, 'filename': filename,
                        'etag': etag, 'uid': uid, 'name': name,
                        'style': 'apple',
                        'member_uids': [str(value) for value in members]}), 201

    @bp.patch('/books/<book_id>/groups/<filename>')
    @require_session
    def change_group(book_id, filename):
        """Rename a group, or add and remove members.

        add_member_uids and remove_member_uids are the primary operations
        rather than a whole list: sending the full membership of a
        two-hundred-member group would mean losing whatever another client
        added while this one had it open.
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

        payload = request.get_json(silent=True) or {}
        client = current_client()
        current = items.get_card(client, book.path, filename)
        if current is None:
            return error('deleted_elsewhere', 'This group is no longer there.')

        text, _live = current
        try:
            vobj = vobject.readOne(text)
        except Exception:
            return error('validation', 'This group card cannot be read.')
        if not vgroups.is_group(vobj):
            return error('validation', 'That contact is not a group.')

        members = vgroups.read_members(vobj)
        if 'member_uids' in payload:
            members = [str(value) for value in (payload['member_uids'] or [])]
        for uid in payload.get('add_member_uids') or []:
            if str(uid) not in members:
                members.append(str(uid))
        drop = {str(uid) for uid in (payload.get('remove_member_uids') or [])}
        members = [uid for uid in members if uid not in drop]

        data = {'MEMBERS': members}
        name = payload.get('name')
        if name is not None:
            if not str(name).strip():
                return error('validation', 'A group needs a name.')
            data['FN'] = str(name).strip()

        return _apply_and_write(book, filename, etag, data, payload)

    @bp.get('/books/<book_id>/categories')
    @require_session
    def list_categories(book_id):
        """Every label in the book, with how many contacts carry it."""
        book = resolve_book(book_id)
        if book is None:
            return error('not_found', 'No such address book.')

        cache = CACHE.for_book(g.username, book)
        cache.refresh(current_client())

        counts = {}
        for row in cache.rows():
            for label in row.get('categories') or ():
                key = label.strip()
                if key:
                    counts[key] = counts.get(key, 0) + 1

        return jsonify({'categories': [
            {'name': name, 'count': count}
            for name, count in sorted(counts.items(), key=lambda item: item[0].lower())
        ]})

    @bp.put('/books/<book_id>/contacts/<filename>/favourite')
    @require_session
    def set_favourite(book_id, filename):
        """Star a contact, or take the star away.

        Sugar over the labels: a favourite is the configured CATEGORIES
        value. The cost is that starring rewrites the card and bumps REV, so
        it syncs to every device; the gain is that it is visible everywhere
        rather than an extension most clients drop.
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

        payload = request.get_json(silent=True) or {}
        wanted = payload.get('favourite')
        if not isinstance(wanted, bool):
            return error('validation', 'Say whether it is a favourite or not.')

        current = items.get_card(current_client(), book.path, filename)
        if current is None:
            return error('deleted_elsewhere', 'This contact is no longer there.')

        try:
            contact = contact_from_text(current[0], with_photo=False)
        except ValueError:
            return error('validation', 'This card cannot be read.')

        labels = vgroups.with_label(contact['categories'],
                                    config.FAVOURITE_CATEGORY, wanted)
        if labels == contact['categories']:
            # Already as asked; writing would bump REV for nothing.
            return jsonify({'favourite': wanted, 'etag': etag})

        return _apply_and_write(book, filename, etag, {'CATEGORIES': labels},
                                {'favourite': wanted})
