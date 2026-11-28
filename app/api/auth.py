"""Signing in, and knowing whether one is signed in.

Signing in is also discovery: the same PROPFIND that proves the credentials
good carries the principal and, on Radicale, the address book home. So the
interface starts with one round trip and already knows which books exist.
"""

import logging

from flask import g, jsonify, request, session

from .. import security
from ..carddav.client import DavClient
from ..carddav.discovery import AuthenticationFailed, discover
from ..sessions import SESSIONS
from . import api_session_id, error, require_session

logger = logging.getLogger('guivcard.api.session')


def register(bp):

    @bp.post('/session')
    def sign_in():
        payload = request.get_json(silent=True) or {}
        username = (payload.get('username') or '').strip()
        secret = payload.get('password') or ''

        if not username or not secret:
            return error('validation', 'A username and password are both required.')

        client = DavClient(username, secret)
        try:
            found = discover(client, username)
        except AuthenticationFailed:
            logger.warning("Failed sign-in attempt.")
            return error('unauthenticated',
                         'Invalid credentials, or access denied by the CardDAV server.')
        except ValueError as invalid:
            # An unusable username never reaches a URL; see carddav/urls.py.
            logger.warning("Sign-in rejected: %s", invalid)
            return error('unauthenticated',
                         'Invalid credentials, or access denied by the CardDAV server.')

        sid = SESSIONS.create(username, secret)
        if sid is None:
            return error('session_store_full',
                         'The server is handling too many sessions.')
        SESSIONS.set_discovery(sid, found)

        # A fresh cookie and token on sign-in, against session fixation.
        session.clear()
        session['sid'] = sid
        token = security.ensure_csrf_token(session)
        logger.info("User signed in; %d address book(s).", len(found.books))

        return jsonify({
            'username': username,
            'csrf_token': token,
            **found.to_json(),
        })

    @bp.get('/session')
    @require_session
    def current():
        return jsonify({
            'username': g.username,
            'csrf_token': security.ensure_csrf_token(session),
        })

    @bp.delete('/session')
    def sign_out():
        # Revoke server-side, so the credential is gone from memory.
        SESSIONS.destroy(api_session_id())
        session.clear()
        logger.info("User signed out.")
        return '', 204
