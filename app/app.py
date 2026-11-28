from flask import Flask, request, render_template, redirect, url_for, session, flash, g, Response
from functools import wraps
import os
import vobject
import logging
import sys
import requests
from urllib.parse import urlparse
import base64
import uuid
import secrets
import threading
import time
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format='%(asctime)s %(levelname)s [%(name)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger('guivcard')
logging.getLogger('urllib3').setLevel(logging.WARNING)

app = Flask(__name__)

secret_key = os.environ.get('SECRET_KEY')
if not secret_key:
    logger.warning("SECRET_KEY not set — generating ephemeral key. Sessions will be lost on restart.")
    secret_key = secrets.token_hex(32)
app.secret_key = secret_key

# The cookie carries an opaque session id and nothing else — the CardDAV
# password stays in this process (see SessionStore below).
# SECURE_COOKIES is off by default because the documented quick start serves
# plain HTTP on a LAN; turn it on when running behind an HTTPS reverse proxy.
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Strict',
    SESSION_COOKIE_SECURE=os.environ.get('SECURE_COOKIES', '').strip().lower() in ('1', 'true', 'yes'),
    # An unbounded POST body would be read into memory; with several threads
    # serving uploads, that is enough to exhaust the container. Photos are
    # scaled down well below this, so the limit only stops abuse.
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)
if app.config['SESSION_COOKIE_SECURE']:
    logger.info("SECURE_COOKIES enabled — the session cookie requires HTTPS.")

# How long to wait for the CardDAV server. A cold server, or a large address
# book on modest hardware, takes well over the 10 seconds this used to allow.
CARDDAV_TIMEOUT = 60

# The app loads nothing from anywhere else: no CDN, no external script, no
# frame. Photos render from data: URLs. Fonts come from Google Fonts, which is
# the one exception, so the stylesheet and font origins are named explicitly.
SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
}


@app.errorhandler(413)
def payload_too_large(_error):
    """MAX_CONTENT_LENGTH rejected the upload before it was read."""
    limit_mb = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
    flash(f"That file is too large. The limit is {limit_mb} MB.", 'error')
    return redirect(url_for('contacts') if is_signed_in() else url_for('login'))


@app.before_request
def generate_csp_nonce():
    """A fresh nonce per response, for the templates' one <script> block.

    This is what lets script-src drop 'unsafe-inline': an injected script
    cannot carry a nonce it has no way to read. The templates also carry no
    inline event handler, which a nonce would not cover.
    """
    g.csp_nonce = secrets.token_urlsafe(16)


@app.context_processor
def inject_csp_nonce():
    return {'csp_nonce': g.get('csp_nonce', '')}


@app.after_request
def set_security_headers(response):
    nonce = g.get('csp_nonce', '')
    # style-src keeps 'unsafe-inline' for the inline <style> block, which
    # cannot inject script; script-src does not.
    response.headers.setdefault('Content-Security-Policy', (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        f"script-src 'self' 'nonce-{nonce}'; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    ))
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    # HSTS only means anything over HTTPS, and pinning it on a plain-HTTP LAN
    # deployment would be a promise the server cannot keep.
    if app.config['SESSION_COOKIE_SECURE']:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return response

# ---------------------------------------------------------------------------
# CardDAV URL construction
# CARDDAV_URL supports {username} placeholder for multi-user setups:
#   http://radicale:5232/{username}/contacts/
# ---------------------------------------------------------------------------
CARDDAV_URL_TEMPLATE = os.environ.get('CARDDAV_URL', '').rstrip('/')
if not CARDDAV_URL_TEMPLATE:
    logger.error("CARDDAV_URL environment variable is not set.")
else:
    logger.info("GUIVCard starting. CardDAV template configured.")


# Parse the server-side template once at startup into fixed, trusted components.
# scheme, netloc, and the path template are all derived from the env var only —
# never from user input.
_TEMPLATE_PARSED  = urlparse(CARDDAV_URL_TEMPLATE)
_FIXED_SCHEME     = _TEMPLATE_PARSED.scheme    # e.g. "https"
_FIXED_NETLOC     = _TEMPLATE_PARSED.netloc    # e.g. "radicale:5232"
_FIXED_PATH_TMPL  = _TEMPLATE_PARSED.path      # e.g. "/{username}/contacts/"
_FIXED_QUERY      = _TEMPLATE_PARSED.query
_FIXED_FRAGMENT   = _TEMPLATE_PARSED.fragment


def _sanitize_username(username: str) -> str:
    """
    Strip any character that could alter URL structure.
    Only alphanumeric, hyphen, underscore and dot are allowed in a Radicale username.
    Raises ValueError for invalid usernames.
    """
    if not re.match(r'^[A-Za-z0-9._-]+$', username):
        raise ValueError("Username contains invalid characters.")
    return username


def build_user_url(username: str) -> str:
    """
    Assemble the CardDAV URL from purely server-side components.
    scheme, netloc and path structure come from CARDDAV_URL_TEMPLATE (env var).
    username is sanitized to [A-Za-z0-9._-] before being inserted into the path.
    CodeQL taint: username only reaches the path segment, never scheme or netloc.
    """
    safe_username = _sanitize_username(username)  # raises ValueError if invalid

    if '{username}' in _FIXED_PATH_TMPL:
        path = _FIXED_PATH_TMPL.replace('{username}', safe_username)
    else:
        path = _FIXED_PATH_TMPL

    # Re-assemble from fixed server-side parts — user input only in `path`.
    from urllib.parse import urlunparse
    return urlunparse((_FIXED_SCHEME, _FIXED_NETLOC, path, '', _FIXED_QUERY, _FIXED_FRAGMENT))


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------

def generate_csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']


def validate_csrf():
    token = request.form.get('csrf_token')
    if not token or token != session.get('csrf_token'):
        logger.warning("CSRF validation failed")
        return False
    return True


app.jinja_env.globals['csrf_token'] = generate_csrf_token


# ---------------------------------------------------------------------------
# Server-side session store
#
# The CardDAV password never leaves this process. The browser holds only an
# opaque session id in a signed, HttpOnly cookie, so a stolen or inspected
# cookie yields no reusable credential.
#
# Sessions live in memory: they are dropped on restart, and the app must run
# in a single worker process (see the gunicorn flags in the Dockerfile).
# ---------------------------------------------------------------------------

SESSION_IDLE_TIMEOUT = 12 * 3600      # no request for 12 hours ends a session
SESSION_ABSOLUTE_MAX = 7 * 24 * 3600  # 7 days maximum, however active
MAX_SESSIONS_PER_USER = 20
MAX_SESSIONS_TOTAL = 10000


class SessionStore:
    """Thread-safe in-memory session store. Credentials are never logged."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: Dict[str, dict] = {}

    @staticmethod
    def _is_expired(rec: dict, now: float) -> bool:
        return (now - rec['last_seen'] > SESSION_IDLE_TIMEOUT
                or now - rec['created'] > SESSION_ABSOLUTE_MAX)

    def _sweep(self, now: float) -> None:
        """Drop expired sessions. The caller must hold the lock."""
        for sid in [s for s, r in self._sessions.items() if self._is_expired(r, now)]:
            del self._sessions[sid]

    def create(self, username: str, password: str) -> Optional[str]:
        """Open a session and return its id, or None if the store is full."""
        now = time.time()
        sid = secrets.token_urlsafe(32)
        with self._lock:
            self._sweep(now)
            if len(self._sessions) >= MAX_SESSIONS_TOTAL:
                logger.error("Session store full — refusing a new session.")
                return None
            # Past the per-account cap, the oldest sessions of that account go.
            owned = sorted(
                (r['created'], s) for s, r in self._sessions.items()
                if r['username'] == username
            )
            for _, old_sid in owned[:max(0, len(owned) - MAX_SESSIONS_PER_USER + 1)]:
                del self._sessions[old_sid]
            self._sessions[sid] = {
                'username': username,
                'password': password,
                'created': now,
                'last_seen': now,
            }
        return sid

    def get(self, sid: str) -> Optional[dict]:
        """Return the session's credentials and mark it used, or None."""
        if not sid:
            return None
        now = time.time()
        with self._lock:
            rec = self._sessions.get(sid)
            if rec is None:
                return None
            if self._is_expired(rec, now):
                del self._sessions[sid]
                return None
            rec['last_seen'] = now
            return {'username': rec['username'], 'password': rec['password']}

    def destroy(self, sid: str) -> None:
        if not sid:
            return
        with self._lock:
            self._sessions.pop(sid, None)


SESSIONS = SessionStore()


# ---------------------------------------------------------------------------
# Auth — verified against Radicale via PROPFIND
# ---------------------------------------------------------------------------

def check_auth(username: str, password: str) -> bool:
    """Authenticate by PROPFIND against the user's CardDAV collection.
    build_user_url() sanitizes username to [A-Za-z0-9._-] and assembles the URL
    from server-side-only components, cutting the CodeQL taint path.
    """
    if not username or not password:
        return False
    try:
        user_url = build_user_url(username)
    except ValueError as e:
        logger.error(f"Auth rejected — invalid username format: {e}")
        return False
    try:
        resp = requests.request(
            'PROPFIND', user_url,
            auth=(username, password),
            headers={'Depth': '0', 'User-Agent': 'GUIVCard/2.0'},
            timeout=CARDDAV_TIMEOUT
        )
        success = resp.status_code == 207
        logger.info(f"Auth attempt: CardDAV returned {resp.status_code}")
        return success
    except Exception as e:
        logger.error(f"Auth error: {e}")
        return False


def get_user_session() -> requests.Session:
    s = requests.Session()
    # Credentials come from the in-process store, never from the cookie.
    s.auth = (g.username, g.password)
    s.headers.update({'User-Agent': 'GUIVCard/2.0'})
    return s


def get_user_carddav_url() -> str:
    return build_user_url(g.username)


def is_signed_in() -> bool:
    return SESSIONS.get(session.get('sid', '')) is not None


def check_login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        rec = SESSIONS.get(session.get('sid', ''))
        if rec is None:
            session.clear()
            return redirect(url_for('login'))
        g.username = rec['username']
        g.password = rec['password']
        return f(*args, **kwargs)
    return decorated_function


@app.context_processor
def inject_current_user():
    """Templates read `current_user`; the cookie no longer carries the name."""
    return {'current_user': g.get('username')}


# ---------------------------------------------------------------------------
# vCard helpers
#
# These used to live here. They now live in app/vcard/, unchanged, so that the
# API layer and this page can both read and write cards the same way, and so
# that tests/test_vcard_roundtrip.py exercises them where they are rather than
# through a web route. app/carddav/ holds the request side.
# ---------------------------------------------------------------------------

from app.carddav.report import ADDRESSBOOK_QUERY as REPORT_BODY  # noqa: E402
from app.vcard.birthday import normalize_birthday_to_iso  # noqa: E402
from app.vcard.build import build_new_vcard, serialize_updated_vcard  # noqa: E402
from app.vcard.fields import MANAGED_EMAIL_TYPES, MANAGED_TEL_TYPES  # noqa: E402
from app.vcard.parse import (  # noqa: E402
    card_uids,
    parse_contacts_from_report,
    parse_raw_cards_from_report,
)
from app.vcard.sort import sort_contacts  # noqa: E402
from app.vcard.values import as_str as _as_str  # noqa: E402


def fetch_address_book(s: requests.Session, carddav_url: str) -> bytes:
    """Run the addressbook-query REPORT and return its body.

    Shared by the contact list, the export and the import's duplicate check.
    """
    resp = s.request(
        'REPORT', carddav_url,
        headers={'Depth': '1', 'Content-Type': 'application/xml; charset=utf-8'},
        data=REPORT_BODY.encode('utf-8'),
        timeout=CARDDAV_TIMEOUT
    )
    logger.info(f"REPORT -> {resp.status_code}")
    if resp.status_code != 207:
        logger.error(f"REPORT failed: {resp.status_code}")
        raise Exception(f"Could not read the address book (status {resp.status_code}).")
    return resp.content



def _collect_typed_rows(form, field: str, managed: Tuple[str, ...]) -> List[dict]:
    """Read the repeated value/type rows of one multi-valued field.

    The two lists arrive in the order the rows appear, so a value keeps the
    type selected beside it. A row left blank is dropped.
    """
    values = form.getlist(field)
    types = form.getlist(f"{field}_type")
    rows = []
    for index, value in enumerate(values):
        value = value.strip()
        if not value:
            continue
        chosen = types[index].strip().upper() if index < len(types) else ''
        rows.append({'value': value, 'type': chosen if chosen in managed else ''})
    return rows


def collect_vcard_data_from_form(form, files=None) -> dict:
    """Read the editor's fields off the form.

    Every editable field is always present, empty string included: an empty
    value means the user cleared it, which removes that property from the card.
    PHOTO is the exception — it is absent unless a file was uploaded, so an
    unchanged photo is left alone.
    """
    first_name = form.get('first_name', '').strip()
    last_name = form.get('last_name', '').strip()
    bday = form.get('birthday', '').strip()

    data = {
        'FN': f"{first_name} {last_name}".strip(),
        'FIRST_NAME': first_name,
        'LAST_NAME': last_name,
        'EMAILS': _collect_typed_rows(form, 'email', MANAGED_EMAIL_TYPES),
        'TELS': _collect_typed_rows(form, 'phone', MANAGED_TEL_TYPES),
        'ORG': form.get('organization', '').strip(),
        'URL': form.get('url', '').strip(),
        'NOTE': form.get('note', '').strip(),
        'BDAY': normalize_birthday_to_iso(bday) if bday else '',
        'ADR': {
            'street': form.get('street', '').strip(),
            'city': form.get('city', '').strip(),
            'postal': form.get('postal', '').strip(),
            'country': form.get('country', '').strip(),
        },
    }

    if form.get('remove_photo') == '1':
        data['REMOVE_PHOTO'] = True

    if files and 'photo' in files:
        photo_file = files['photo']
        if photo_file and photo_file.filename:
            data['PHOTO'] = photo_file.read()

    return data


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    if not is_signed_in():
        return redirect(url_for('login'))
    return redirect(url_for('contacts'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if is_signed_in():
        return redirect(url_for('contacts'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash('Please enter a username and password.', 'error')
            return render_template('login.html')

        if check_auth(username, password):
            sid = SESSIONS.create(username, password)
            if sid is None:
                flash('The server is handling too many sessions. Try again later.', 'error')
                return render_template('login.html')
            # A fresh cookie and CSRF token on sign-in, against session fixation.
            session.clear()
            session['sid'] = sid
            generate_csrf_token()
            logger.info("User logged in successfully.")
            return redirect(url_for('contacts'))

        logger.warning("Failed login attempt.")
        flash('Invalid credentials or access denied by the CardDAV server.', 'error')
        return render_template('login.html')

    return render_template('login.html')


@app.route('/logout')
def logout():
    # Revoke the session server-side, so its credentials are gone from memory.
    SESSIONS.destroy(session.get('sid', ''))
    session.clear()
    logger.info("User logged out.")
    return redirect(url_for('login'))


@app.route('/health')
@check_login_required
def health_check():
    carddav_url = get_user_carddav_url()
    s = get_user_session()
    status = {'carddav_url': carddav_url, 'is_healthy': False, 'status_code': None, 'error': None}
    try:
        resp = s.request('PROPFIND', carddav_url, headers={'Depth': '1'}, timeout=CARDDAV_TIMEOUT)
        status['is_healthy'] = resp.status_code == 207
        status['status_code'] = resp.status_code
        status['message'] = (
            'Successfully connected to address book.'
            if status['is_healthy']
            else f"Unexpected server response: {resp.status_code}"
        )
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        status['error'] = str(e)
        status['message'] = 'Could not reach the CardDAV server.'
    return render_template('health.html', status=status)


@app.route('/contacts', methods=['GET', 'POST'])
@check_login_required
def contacts():
    s = get_user_session()
    carddav_url = get_user_carddav_url()

    # Sort preference: query string > session > default
    # Read before POST handling so redirect preserves it
    sort_by = request.args.get('sort') or session.get('sort_by', 'first_name')
    valid_sorts = {'first_name', 'last_name', 'org'}
    if sort_by not in valid_sorts:
        sort_by = 'first_name'
    session['sort_by'] = sort_by

    if request.method == 'POST':
        if not validate_csrf():
            flash('Invalid request (CSRF).', 'error')
            return redirect(url_for('contacts', sort=sort_by))
        try:
            vcard_data = collect_vcard_data_from_form(request.form, request.files)
            vcard_content = build_new_vcard(vcard_data)
            filename = f"{base64.urlsafe_b64encode(os.urandom(12)).decode()}.vcf"
            put_url = f"{carddav_url.rstrip('/')}/{filename}"
            resp = s.put(
                put_url,
                data=vcard_content.encode('utf-8'),
                # If-None-Match: * creates only if nothing is already there.
                headers={'Content-Type': 'text/vcard; charset=utf-8', 'If-None-Match': '*'},
                timeout=CARDDAV_TIMEOUT
            )
            if resp.status_code == 412:
                raise Exception("A contact already exists at that address. Try again.")
            if resp.status_code == 413:
                raise Exception(
                    "The CardDAV server refused the contact for its size. "
                    "A smaller photo should fit."
                )
            if resp.status_code not in (201, 204):
                raise Exception(f"Status {resp.status_code}: {resp.text[:200]}")
            flash('Contact created successfully.', 'success')
        except ValueError as e:
            flash(str(e), 'error')
        except Exception as e:
            logger.error(f"Error creating contact: {e}")
            flash(f"Error creating contact: {e}", 'error')
        return redirect(url_for('contacts', sort=sort_by))

    contact_list = []
    try:
        contact_list = parse_contacts_from_report(fetch_address_book(s, carddav_url))
        contact_list = sort_contacts(contact_list, sort_by)
        logger.info(f"Loaded {len(contact_list)} contacts.")
    except Exception as e:
        logger.error(f"Error listing contacts: {e}")
        flash(f"Error: {e}", 'error')

    return render_template(
        'index.html',
        contacts=contact_list,
        sort_by=sort_by,
        email_types=MANAGED_EMAIL_TYPES,
        tel_types=MANAGED_TEL_TYPES,
    )


@app.route('/contacts/export')
@check_login_required
def export_contacts():
    """Download the whole address book as one .vcf file."""
    s = get_user_session()
    try:
        raw_cards = parse_raw_cards_from_report(fetch_address_book(s, get_user_carddav_url()))
    except Exception as e:
        logger.error(f"Export failed: {e}")
        flash(f"Could not export: {e}", 'error')
        return redirect(url_for('contacts'))

    if not raw_cards:
        flash('There is nothing to export.', 'message')
        return redirect(url_for('contacts'))

    # The cards go out as the server stored them, unparsed.
    body = '\r\n'.join(raw_cards) + '\r\n'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d')
    filename = f"contacts-{g.username}-{stamp}.vcf"
    logger.info(f"Exported {len(raw_cards)} contacts.")
    return Response(
        body.encode('utf-8'),
        mimetype='text/vcard; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


@app.route('/contacts/import', methods=['POST'])
@check_login_required
def import_contacts():
    """Add the cards of an uploaded .vcf file that are not already here.

    A card whose UID is already in the book is skipped rather than merged:
    overwriting someone's contact with a stale copy from a file is worse than
    doing nothing, and there is no conflict UI for a bulk operation.
    """
    if not validate_csrf():
        flash('Invalid request (CSRF).', 'error')
        return redirect(url_for('contacts'))

    upload = request.files.get('vcf')
    if not upload or not upload.filename:
        flash('Choose a .vcf file to import.', 'error')
        return redirect(url_for('contacts'))

    s = get_user_session()
    carddav_url = get_user_carddav_url()

    try:
        text = upload.read().decode('utf-8', errors='replace')
        existing = card_uids(parse_raw_cards_from_report(fetch_address_book(s, carddav_url)))
    except Exception as e:
        logger.error(f"Import could not start: {e}")
        flash(f"Could not import: {e}", 'error')
        return redirect(url_for('contacts'))

    added = skipped = failed = 0
    try:
        cards = list(vobject.readComponents(text, ignoreUnreadable=True))
    except Exception as e:
        logger.error(f"Import could not parse the file: {e}")
        flash('That file could not be read as vCard.', 'error')
        return redirect(url_for('contacts'))

    for vobj in cards:
        try:
            if 'uid' in vobj.contents:
                uid = _as_str(vobj.uid.value).strip()
            else:
                uid = str(uuid.uuid4())
                vobj.add('uid').value = uid
            if uid in existing:
                skipped += 1
                continue

            filename = f"{base64.urlsafe_b64encode(os.urandom(12)).decode()}.vcf"
            resp = s.put(
                f"{carddav_url.rstrip('/')}/{filename}",
                data=vobj.serialize(validate=False).encode('utf-8'),
                headers={'Content-Type': 'text/vcard; charset=utf-8', 'If-None-Match': '*'},
                timeout=CARDDAV_TIMEOUT
            )
            if resp.status_code in (201, 204):
                added += 1
                existing.add(uid)
            else:
                failed += 1
                logger.warning(f"Import rejected a card: status {resp.status_code}")
        except Exception as e:
            failed += 1
            logger.warning(f"Import skipped a card: {type(e).__name__}")

    parts = [f"{added} added"]
    if skipped:
        parts.append(f"{skipped} already here")
    if failed:
        parts.append(f"{failed} could not be read")
    flash(f"Import finished: {', '.join(parts)}.", 'error' if failed and not added else 'success')
    logger.info(f"Import: {added} added, {skipped} skipped, {failed} failed.")
    return redirect(url_for('contacts', sort=session.get('sort_by', 'first_name')))


@app.route('/contacts/update', methods=['POST'])
@check_login_required
def update_contact():
    if not validate_csrf():
        flash('Invalid request (CSRF).', 'error')
        return redirect(url_for('contacts'))

    s = get_user_session()
    carddav_url = get_user_carddav_url()

    try:
        contact_id = request.form.get('contact_id', '').strip()
        if not contact_id:
            raise Exception("Missing contact_id")

        # The version the user actually saw and edited. Writing without it
        # would silently overwrite a change synced from another device.
        etag = request.form.get('etag', '').strip()
        if not etag:
            raise Exception(
                "This contact has no version tag, so it cannot be saved safely. "
                "Reload the page and try again."
            )

        contact_url = f"{carddav_url.rstrip('/')}/{contact_id}"

        existing_resp = s.get(contact_url, timeout=CARDDAV_TIMEOUT)
        if existing_resp.status_code != 200:
            raise Exception(f"Could not fetch contact: status {existing_resp.status_code}")

        try:
            # The parsed card is the base for the save: the form's fields are
            # applied onto it, and every other property is written back as-is.
            vobj = vobject.readOne(existing_resp.text)
        except Exception as parse_err:
            raise Exception(f"Could not parse existing vCard: {parse_err}")

        vcard_data = collect_vcard_data_from_form(request.form, request.files)
        vcard_content = serialize_updated_vcard(vobj, vcard_data)

        resp = s.put(
            contact_url,
            data=vcard_content.encode('utf-8'),
            headers={'Content-Type': 'text/vcard; charset=utf-8', 'If-Match': etag},
            timeout=CARDDAV_TIMEOUT
        )
        if resp.status_code == 412:
            flash(
                'This contact was changed somewhere else since you opened this page. '
                'Nothing was saved — reload and make your change again.', 'error'
            )
            return redirect(url_for('contacts', sort=session.get('sort_by', 'first_name')))
        if resp.status_code == 413:
            raise Exception(
                "The CardDAV server refused the contact for its size. "
                "A smaller photo should fit."
            )
        if resp.status_code not in (200, 201, 204):
            raise Exception(f"Status {resp.status_code}: {resp.text[:200]}")

        flash('Contact updated successfully.', 'success')
    except ValueError as e:
        flash(str(e), 'error')
    except Exception as e:
        logger.error(f"Error updating contact: {e}")
        flash(f"Error updating contact: {e}", 'error')

    return redirect(url_for('contacts', sort=session.get('sort_by', 'first_name')))


@app.route('/contacts/<contact_id>/delete', methods=['POST'])
@check_login_required
def delete_contact(contact_id):
    if not validate_csrf():
        flash('Invalid request (CSRF).', 'error')
        return redirect(url_for('contacts'))

    s = get_user_session()
    carddav_url = get_user_carddav_url()

    try:
        etag = request.form.get('etag', '').strip()
        if not etag:
            raise Exception(
                "This contact has no version tag, so it cannot be deleted safely. "
                "Reload the page and try again."
            )

        contact_url = f"{carddav_url.rstrip('/')}/{contact_id}"
        resp = s.delete(contact_url, headers={'If-Match': etag}, timeout=CARDDAV_TIMEOUT)
        if resp.status_code == 412:
            flash(
                'This contact was changed somewhere else since you opened this page. '
                'Nothing was deleted — reload to see the current version.', 'error'
            )
            return redirect(url_for('contacts', sort=session.get('sort_by', 'first_name')))
        if resp.status_code not in (200, 204):
            raise Exception(f"Status {resp.status_code}")
        flash('Contact deleted.', 'success')
    except Exception as e:
        logger.error(f"Error deleting contact: {e}")
        flash(f"Error deleting contact: {e}", 'error')

    return redirect(url_for('contacts', sort=session.get('sort_by', 'first_name')))


if __name__ == '__main__':
    # Development only — production runs via gunicorn (see Dockerfile)
    app.run(host='0.0.0.0', port=5000, debug=False)