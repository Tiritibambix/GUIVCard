"""Server-side session store.

Moved from app/app.py. The CardDAV credential never leaves this process: the
browser holds only an opaque session id in a signed, HttpOnly cookie, so a
stolen or inspected cookie yields no reusable credential.

Sessions live in memory. They are dropped on restart, and the application must
run in a single worker process — app/gunicorn.conf.py enforces that rather
than asking politely.

What is new is the book registry. A session also remembers what discovery
found for that account, which is what lets the API address a collection by an
opaque id: the path that reaches a URL came from the server, never from the
browser. app/carddav/urls.py explains why that matters.
"""

import logging
import secrets
import threading
import time
from typing import Dict, Optional

logger = logging.getLogger('guivcard.sessions')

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
                'discovery': None,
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

    def count(self) -> int:
        """How many sessions are open, for the health endpoint."""
        with self._lock:
            return len(self._sessions)

    # -- the book registry -------------------------------------------------

    def set_discovery(self, sid: str, discovery) -> None:
        """Remember what discovery found for this session."""
        if not sid:
            return
        with self._lock:
            rec = self._sessions.get(sid)
            if rec is not None:
                rec['discovery'] = discovery

    def get_discovery(self, sid: str):
        """What discovery found, or None if this session has not run it yet."""
        if not sid:
            return None
        with self._lock:
            rec = self._sessions.get(sid)
            return rec['discovery'] if rec else None


SESSIONS = SessionStore()
