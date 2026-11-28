"""Safe URL assembly for every outbound CardDAV request.

This module is load-bearing for the application's SSRF posture, and the rules
below are the reason a static analyser can prove no user-controlled string ever
reaches the scheme, the host, or the structure of a path.

  1. config.FIXED_SCHEME and config.FIXED_NETLOC are parsed once from
     CARDDAV_URL and are the *only* source of scheme and host. No function here
     accepts a full URL from anywhere else, and nothing in the application
     issues a request to a URL it did not get from this module.

  2. sanitize_username keeps its original allowlist, and {username} in the
     configured path template stays the only place a string supplied by a
     person enters a path.

  3. Every DAV:href the *server* returns is laundered by normalize_href, which
     keeps the path only, rejects anything that does not survive normalisation,
     and requires the result to sit under the discovered home set. That last
     check is what stops a hostile or misconfigured server from walking the
     application into another account's collection.

  4. Client input never contributes a path segment. A book id is a lookup in
     the per-session discovery map, and a filename must both pass
     safe_filename *and* already be a member of that book's cached index. The
     string that finally reaches a URL therefore came from the server, not from
     the browser.

  5. safe_filename validates the decoded name. Werkzeug has already
     percent-decoded a path segment by the time a view sees it, so the value
     checked here is the decoded form, and it is deliberately *not* a character
     allowlist: DAVx5 writes urn:uuid:....vcf and Apple writes names carrying
     ':' and '@'. An [A-Za-z0-9._-] allowlist would make those contacts
     permanently uneditable. Re-encoding happens on the way out.
"""

import posixpath
import re
from urllib.parse import quote, unquote, urlparse, urlunparse

from .. import config


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def sanitize_username(username: str) -> str:
    """
    Strip any character that could alter URL structure.
    Only alphanumeric, hyphen, underscore and dot are allowed in a Radicale username.
    Raises ValueError for invalid usernames.
    """
    if not re.match(r'^[A-Za-z0-9._-]+$', username):
        raise ValueError("Username contains invalid characters.")
    return username


#: Anything but a path separator or a NUL, ending in .vcf. See rule 5 above.
_FILENAME_RE = re.compile(r'[^/\\\x00]{1,251}\.vcf\Z', re.IGNORECASE)


def safe_filename(name: str) -> str:
    """Validate one address-book item name. Raises ValueError if unusable.

    The name is checked as received, which is the decoded form: a literal
    '%2f' inside a filename is part of the filename, not a separator, and
    decoding again here would turn one into the other.
    """
    if not isinstance(name, str) or not name:
        raise ValueError("Missing contact id.")
    if name != name.strip():
        raise ValueError("Contact id has surrounding whitespace.")
    if name in ('.', '..') or '..' in name.split('/'):
        raise ValueError("Contact id is not a file name.")
    if any(ord(char) < 0x20 or ord(char) == 0x7f for char in name):
        raise ValueError("Contact id contains a control character.")
    if not _FILENAME_RE.match(name):
        raise ValueError("Contact id is not a .vcf file name.")
    return name


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def _segments(path: str) -> list:
    return [segment for segment in path.split('/') if segment]


def is_descendant(path: str, root: str) -> bool:
    """True when path is root itself or sits beneath it.

    Compared segment by segment, so '/alice2/' is not a descendant of
    '/alice/' the way a plain string prefix would wrongly claim.
    """
    return _segments(path)[:len(_segments(root))] == _segments(root)


def normalize_href(href: str, root: str = '/') -> str:
    """Launder one href the server returned, or raise ValueError.

    Returns a decoded, absolute, normalised path. A collection keeps its
    trailing slash, because that is how CardDAV distinguishes one.
    """
    if not isinstance(href, str) or not href.strip():
        raise ValueError("Empty href.")

    parsed = urlparse(href.strip())
    if parsed.scheme or parsed.netloc:
        if parsed.scheme != config.FIXED_SCHEME or parsed.netloc != config.FIXED_NETLOC:
            raise ValueError("Href points somewhere other than the configured server.")

    path = unquote(parsed.path)
    if not path.startswith('/'):
        raise ValueError("Href is not an absolute path.")
    if '\\' in path or '\x00' in path:
        raise ValueError("Href contains a backslash or a NUL.")

    normalized = posixpath.normpath(path)
    if path.endswith('/') and not normalized.endswith('/'):
        normalized += '/'
    if normalized != path:
        # '..', '.', or a doubled slash. The server has no business sending
        # one, and resolving it on its behalf is how a traversal gets through.
        raise ValueError("Href is not in normal form.")

    if not is_descendant(normalized, root):
        raise ValueError("Href is outside the discovered address book home.")

    return normalized


def as_collection(path: str) -> str:
    """A collection path always ends in a slash."""
    return path if path.endswith('/') else path + '/'


# ---------------------------------------------------------------------------
# URL assembly - the only place a request URL is ever built
# ---------------------------------------------------------------------------

def _assemble(path: str, keep_query: bool = False) -> str:
    """Re-assemble from fixed server-side parts; only path varies.

    CodeQL taint: the caller's contribution reaches the path segment and
    nothing else. Scheme and host come from the parsed environment variable.
    """
    return urlunparse((
        config.FIXED_SCHEME,
        config.FIXED_NETLOC,
        quote(path, safe='/'),
        '',
        config.FIXED_QUERY if keep_query else '',
        config.FIXED_FRAGMENT if keep_query else '',
    ))


def principal_path(username: str) -> str:
    """The configured path template with the account's name substituted in."""
    safe = sanitize_username(username)  # raises ValueError if invalid
    template = config.FIXED_PATH_TEMPLATE
    if '{username}' in template:
        return template.replace('{username}', safe)
    return template


def build_principal_url(username: str) -> str:
    """Where discovery starts: the configured root for this account."""
    return _assemble(principal_path(username), keep_query=True)


def build_collection_url(path: str) -> str:
    """A collection, addressed by a path this module has already laundered."""
    return _assemble(as_collection(path))


def build_item_url(collection_path: str, filename: str) -> str:
    """One card inside a collection.

    collection_path comes from discovery; filename must have passed
    safe_filename and the caller's index-membership check.
    """
    safe = safe_filename(filename)
    return _assemble(posixpath.join(as_collection(collection_path), safe))
