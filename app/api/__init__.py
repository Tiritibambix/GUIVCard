"""The JSON API, and the plumbing every endpoint in it shares.

Two conventions hold everywhere under /api:

  * An error body is {"error": "<code>", "message": "<english>", "details": {}}.
    The code is what the interface translates; the message is a diagnostic for
    a log or a bug report and is never what the user is shown. That is what
    keeps the server out of the business of assembling sentences, and it is
    why this application can be translated at all.

  * A write is always conditional. A request that should carry If-Match and
    does not is refused with 428 rather than being allowed to overwrite
    whatever is there now.
"""

import logging
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request, session

from .. import config, security
from ..carddav.client import DavClient, DavError
from ..carddav.discovery import AuthenticationFailed, discover
from ..sessions import SESSIONS

logger = logging.getLogger('guivcard.api')

#: Every error code the API can return. Kept in one place because the
#: interface's translation catalogues are checked against it.
ERROR_CODES = (
    'unauthenticated',
    'csrf',
    'validation',
    'not_found',
    'conflict',
    'deleted_elsewhere',
    'precondition_required',
    'read_only',
    'last_book',
    'too_large',
    'unsupported_media',
    'upstream_error',
    'session_store_full',
    'not_configured',
)

_STATUS_FOR = {
    'unauthenticated': 401,
    'csrf': 403,
    'read_only': 403,
    'validation': 400,
    'unsupported_media': 415,
    'not_found': 404,
    'conflict': 409,
    'deleted_elsewhere': 410,
    'precondition_required': 428,
    'last_book': 409,
    'too_large': 413,
    'upstream_error': 502,
    'session_store_full': 503,
    'not_configured': 503,
}


def error(code: str, message: str, status: int = None, **details):
    """One error, in the shape every endpoint returns."""
    assert code in ERROR_CODES, code
    body = {'error': code, 'message': message}
    if details:
        body['details'] = details
    return jsonify(body), (status or _STATUS_FOR.get(code, 400))


#: What a client is told when it is refused, whatever the exception said. The
#: interface translates the error code and never shows this text, and an
#: exception's own words are a diagnostic for the log, not an answer to send.
INVALID_MESSAGE = 'The request was not valid.'
UPSTREAM_MESSAGE = 'The CardDAV server could not complete the request.'


def invalid_request(failure: Exception):
    """A refusal for something the request carried. The reason is logged."""
    logger.info("Request refused: %s", failure)
    return error('validation', INVALID_MESSAGE)


def api_session_id() -> str:
    return session.get('sid', '')


def current_client() -> DavClient:
    """The signed-in account's connection, built once per request."""
    if 'dav_client' not in g:
        g.dav_client = DavClient(g.username, g.secret)
    return g.dav_client


def current_discovery(force: bool = False):
    """What discovery found for this session, running it if need be."""
    sid = api_session_id()
    found = None if force else SESSIONS.get_discovery(sid)
    if found is None:
        found = discover(current_client(), g.username)
        SESSIONS.set_discovery(sid, found)
    return found


def resolve_book(book_id: str):
    """The Book this id names, or None.

    A book is never addressed by a path the browser supplied: this lookup is
    what keeps the collection path server-derived. An id this session has not
    seen earns one rediscovery before it is refused, so a book created by
    another client is reachable without a sign-out.
    """
    found = current_discovery()
    book = found.by_id(book_id)
    if book is None:
        book = current_discovery(force=True).by_id(book_id)
    return book


def require_session(view):
    """Refuse the request unless a live session backs it."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        record = SESSIONS.get(api_session_id())
        if record is None:
            session.clear()
            return error('unauthenticated', 'Sign in again.')
        g.username = record['username']
        g.secret = record['password']
        return view(*args, **kwargs)

    return wrapped


def create_blueprint() -> Blueprint:
    bp = Blueprint('api', __name__, url_prefix='/api')

    @bp.before_request
    def guard():
        if not config.is_configured() and request.path != '/api/health/live':
            return error('not_configured',
                         'CARDDAV_URL is not set, or has no scheme and host.')
        # Signing in has no token yet; the content-type and origin checks carry
        # it. Everything else needs all three.
        needs_token = not (request.method == 'POST' and request.path == '/api/session')
        code = security.check_api_request(request, session, needs_token=needs_token)
        if code:
            return error(code, 'This request was refused before it was read.')
        return None

    @bp.after_request
    def no_store(response):
        # Contact data is private and must not sit in a shared cache. The photo
        # endpoint overrides this with its own, longer-lived private caching.
        response.headers.setdefault('Cache-Control', 'no-store')
        # A JSON response loads nothing, so it is allowed nothing. Without
        # this it would inherit the page interface's policy, per-request
        # script nonce included, which it has no use for.
        response.headers.setdefault(
            'Content-Security-Policy',
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        return security.apply_headers(response)

    @bp.errorhandler(DavError)
    def upstream_failed(failure: DavError):
        logger.error("Upstream failure: %s", failure)
        return error('upstream_error', UPSTREAM_MESSAGE)

    @bp.errorhandler(AuthenticationFailed)
    def credentials_refused(_failure):
        return error('unauthenticated', 'The CardDAV server refused the credentials.')

    @bp.errorhandler(ValueError)
    def bad_value(failure: ValueError):
        return invalid_request(failure)

    @bp.errorhandler(404)
    def missing(_failure):
        return error('not_found', 'No such endpoint.')

    @bp.errorhandler(405)
    def wrong_method(_failure):
        return error('validation', 'That method is not allowed here.')

    @bp.errorhandler(413)
    def too_large(_failure):
        limit = current_app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
        return error('too_large', 'That file is too large.', limit_mb=limit)

    # Imported here rather than at module scope: each route module imports
    # the helpers above, so importing them earlier would be a cycle.
    from . import auth, books, contacts, groups, health, transfer, writes

    auth.register(bp)
    books.register(bp)
    contacts.register(bp)
    writes.register(bp)
    groups.register(bp)
    transfer.register(bp)
    health.register(bp)
    return bp


def install_app_handlers(flask_app):
    """Answer JSON for an /api path the blueprint never saw.

    A URL that matches no rule is handled by the application, not by the
    blueprint, so without this an unknown endpoint answers an HTML error page
    and a client parsing JSON gets a surprise instead of a code.
    """

    def is_api() -> bool:
        return request.path == '/api' or request.path.startswith('/api/')

    @flask_app.errorhandler(404)
    def not_found(failure):
        if is_api():
            return error('not_found', 'No such endpoint.')
        return failure

    @flask_app.errorhandler(405)
    def method_not_allowed(failure):
        if is_api():
            return error('validation', 'That method is not allowed here.')
        return failure
