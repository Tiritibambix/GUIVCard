"""Security headers, and the three layers that stand in for CSRF on an API.

The page-based interface posted a hidden form field. A JSON API cannot rely on
that, so an unsafe request has to clear three bars instead:

  1. A token in the X-CSRF-Token header, compared against the one held in the
     signed session cookie. A cross-site form cannot set a header.
  2. Content-Type: application/json. A cross-site HTML form can only send
     form-encoded, multipart or plain text, so this alone stops the classic
     form-submission attack — including on sign-in, which has no token yet.
  3. Sec-Fetch-Site absent or same-origin. Modern browsers set it and cannot
     be talked out of it; an older one simply falls back to the first two.

The cookie stays SameSite=Strict on top of all three.
"""

import logging
import secrets

from . import config

logger = logging.getLogger('guivcard.security')

CSRF_HEADER = 'X-CSRF-Token'
CSRF_SESSION_KEY = 'csrf_token'

# The application loads nothing from anywhere else: no CDN, no external script,
# no frame.
SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
}

#: Methods that may not change anything, and so need no token.
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})


def cookie_settings() -> dict:
    """Flask's cookie configuration. SECURE_COOKIES is off by default because
    the documented quick start serves plain HTTP on a LAN; turn it on behind
    an HTTPS reverse proxy."""
    return {
        'SESSION_COOKIE_HTTPONLY': True,
        'SESSION_COOKIE_SAMESITE': 'Strict',
        'SESSION_COOKIE_SECURE': config.SECURE_COOKIES,
        'MAX_CONTENT_LENGTH': config.MAX_CONTENT_LENGTH,
    }


def apply_headers(response):
    """Add the headers that are the same for every response."""
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    # HSTS only means anything over HTTPS, and pinning it on a plain-HTTP LAN
    # deployment would be a promise the server cannot keep.
    if config.SECURE_COOKIES:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return response


def ensure_csrf_token(session) -> str:
    """The session's token, minted on first use."""
    if CSRF_SESSION_KEY not in session:
        session[CSRF_SESSION_KEY] = secrets.token_hex(32)
    return session[CSRF_SESSION_KEY]


def validate_form_csrf(form, session) -> bool:
    """The page interface's check: a hidden field matching the session."""
    token = form.get('csrf_token')
    if not token or not secrets.compare_digest(token, session.get(CSRF_SESSION_KEY, '')):
        logger.warning("CSRF validation failed")
        return False
    return True


def same_site(request) -> bool:
    """Whether the browser says this request came from our own origin.

    An absent header is accepted: a browser that does not send it is not
    evidence of anything, and layers 1 and 2 still apply.
    """
    site = request.headers.get('Sec-Fetch-Site', '').strip().lower()
    return site in ('', 'same-origin', 'none')


def is_json_request(request) -> bool:
    """A content type a cross-site HTML form cannot produce."""
    mimetype = (request.mimetype or '').lower()
    return mimetype == 'application/json'


def check_api_request(request, session, needs_token: bool = True):
    """Vet one unsafe API request. Returns an error code, or None if it passes.

    Returned rather than raised so the caller decides the status and shape of
    the body; the codes are the ones the interface translates.
    """
    if request.method in SAFE_METHODS:
        return None
    if not same_site(request):
        logger.warning("Rejected a cross-site %s to %s", request.method, request.path)
        return 'csrf'
    # Only a request that carries a body can be a form submission, and an
    # upload is multipart by necessity. A bodyless DELETE is fine: an HTML
    # form cannot issue one at all, and the header token below still applies.
    if request.content_length and not request.files and not is_json_request(request):
        return 'unsupported_media'
    if needs_token:
        sent = request.headers.get(CSRF_HEADER, '')
        held = session.get(CSRF_SESSION_KEY, '')
        if not sent or not held or not secrets.compare_digest(sent, held):
            logger.warning("Rejected %s to %s: CSRF token mismatch",
                           request.method, request.path)
            return 'csrf'
    return None
