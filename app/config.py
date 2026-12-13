"""Configuration, read from the environment once at import.

Every value here comes from an environment variable and nothing else. In
particular the CardDAV scheme and host are parsed once, here, and are the only
source of scheme and host for every outbound request the application ever
makes. ``app/carddav/urls.py`` explains why that matters and must stay true.
"""

import logging
import os
import secrets
from urllib.parse import urlparse

logger = logging.getLogger('guivcard.config')


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("%s is not a number; using %d.", name, default)
        return default
    if value <= 0:
        logger.warning("%s must be positive; using %d.", name, default)
        return default
    return value


def _choice(name: str, allowed: tuple, default: str) -> str:
    raw = os.environ.get(name, '').strip().lower()
    if not raw:
        return default
    if raw not in allowed:
        logger.warning("%s=%r is not one of %s; using %r.", name, raw, allowed, default)
        return default
    return raw


# ---------------------------------------------------------------------------
# Flask
# ---------------------------------------------------------------------------

#: The example value docker-compose.yml ships with. It is public, so a
#: deployment that kept it would sign its cookies with a key anyone can read;
#: it is treated as no key at all, and the log says so.
EXAMPLE_SECRET_KEY = 'replace-with-the-64-hex-characters-generated-above'

SECRET_KEY = (os.environ.get('SECRET_KEY') or '').strip()
SECRET_KEY_IS_EXAMPLE = SECRET_KEY == EXAMPLE_SECRET_KEY
SECRET_KEY_IS_EPHEMERAL = not SECRET_KEY or SECRET_KEY_IS_EXAMPLE
if SECRET_KEY_IS_EPHEMERAL:
    SECRET_KEY = secrets.token_hex(32)

SECURE_COOKIES = _flag('SECURE_COOKIES')

# An unbounded POST body would be read into memory; with several threads
# serving uploads, that is enough to exhaust the container. Photos are scaled
# down well below this, so the limit only stops abuse.
MAX_CONTENT_LENGTH = _positive_int('MAX_CONTENT_LENGTH_MB', 16) * 1024 * 1024


# ---------------------------------------------------------------------------
# CardDAV endpoint
#
# CARDDAV_URL names the user root (or the principal). A {username} placeholder
# is substituted with the signed-in account's name, which is the only place a
# user-supplied string ever enters a path.
#
#   CARDDAV_URL=http://radicale:5232/
#   CARDDAV_URL=http://radicale:5232/{username}/
#
# A URL that names a single collection still works: discovery notices and says
# so, and CARDDAV_SCOPE=single pins exactly that collection.
# ---------------------------------------------------------------------------

CARDDAV_URL_TEMPLATE = os.environ.get('CARDDAV_URL', '').strip()

_parsed = urlparse(CARDDAV_URL_TEMPLATE)

#: Fixed, trusted components. Never derived from user input, never overridden.
FIXED_SCHEME = _parsed.scheme
FIXED_NETLOC = _parsed.netloc
#: The path template, always rooted and always ending in a slash, because every
#: CardDAV resource we address is either a collection or lives inside one.
FIXED_PATH_TEMPLATE = _parsed.path or '/'
if not FIXED_PATH_TEMPLATE.startswith('/'):
    FIXED_PATH_TEMPLATE = '/' + FIXED_PATH_TEMPLATE
if not FIXED_PATH_TEMPLATE.endswith('/'):
    FIXED_PATH_TEMPLATE += '/'
FIXED_QUERY = _parsed.query
FIXED_FRAGMENT = _parsed.fragment

#: 'discover' walks the principal and lists every address book it finds.
#: 'single' pins the configured collection, exactly as GUIVCard 2.x did.
CARDDAV_SCOPE = _choice('CARDDAV_SCOPE', ('discover', 'single'), 'discover')

#: 'auto' sends Basic and inspects WWW-Authenticate on a 401 before deciding.
CARDDAV_AUTH = _choice('CARDDAV_AUTH', ('auto', 'basic', 'bearer'), 'auto')

#: A cold server, or a large address book on modest hardware, takes well over
#: the 10 seconds this used to allow.
CARDDAV_TIMEOUT = _positive_int('CARDDAV_TIMEOUT', 60)

USER_AGENT = 'GUIVCard/3.0'


# ---------------------------------------------------------------------------
# Cache and index bounds
# ---------------------------------------------------------------------------

#: The parsed cards of every open session live in this process's memory, which
#: is one of the two reasons the app must run as a single worker.
CARD_CACHE_BYTES = _positive_int('CARD_CACHE_MB', 128) * 1024 * 1024

#: Inside this window a list request is served from the cache with no network
#: call at all, not even a ctag check.
FRESH_WINDOW_SECONDS = _positive_int('FRESH_WINDOW_SECONDS', 5)

#: Past this, the index is truncated and the search box switches to the server.
INDEX_MAX_CONTACTS = _positive_int('INDEX_MAX_CONTACTS', 20000)

#: Per contact, so that one enormous NOTE cannot inflate the whole index.
SEARCH_HAYSTACK_MAX = _positive_int('SEARCH_HAYSTACK_MAX', 512)


# ---------------------------------------------------------------------------
# vCard conventions
# ---------------------------------------------------------------------------

#: Favourites ride in CATEGORIES rather than a private X- property, so they
#: reach every other client as a visible label instead of an extension some
#: of them strip. The cost is that toggling one bumps REV and syncs everywhere.
FAVOURITE_CATEGORY = os.environ.get('FAVOURITE_CATEGORY', '').strip() or 'Favorites'


def is_configured() -> bool:
    """False when CARDDAV_URL is missing or unusable."""
    return bool(FIXED_SCHEME and FIXED_NETLOC)


def log_startup() -> None:
    """Say what was configured, without ever naming a credential."""
    if SECRET_KEY_IS_EXAMPLE:
        logger.warning("SECRET_KEY is still the example value from "
                       "docker-compose.yml — ignoring it and generating an "
                       "ephemeral key. Sessions will be lost on restart.")
    elif SECRET_KEY_IS_EPHEMERAL:
        logger.warning("SECRET_KEY not set — generating ephemeral key. "
                       "Sessions will be lost on restart.")
    if not is_configured():
        logger.error("CARDDAV_URL is not set, or has no scheme and host.")
        return
    logger.info("GUIVCard starting. CardDAV scope=%s auth=%s timeout=%ds",
                CARDDAV_SCOPE, CARDDAV_AUTH, CARDDAV_TIMEOUT)
    if '{username}' not in FIXED_PATH_TEMPLATE:
        logger.info("CARDDAV_URL has no {username} placeholder — every account "
                    "will be pointed at the same path.")
    if SECURE_COOKIES:
        logger.info("SECURE_COOKIES enabled — the session cookie requires HTTPS.")
