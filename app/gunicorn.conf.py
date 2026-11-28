"""The server configuration, with the one invariant it must not lose.

GUIVCard keeps two things in the process's memory: the signed-in sessions,
which hold the CardDAV credential, and the cache of parsed cards. A second
worker would see neither, so every other request would bounce the user back
to the login page and serve a stale list.

That used to be a comment beside a command line, where a well-meaning tuning
change could quietly undo it. It is now an assertion that fails at boot.
"""

import os

bind = os.environ.get('BIND', '0.0.0.0:5000')

#: Not configurable. See the module docstring.
workers = 1

#: The work is all waiting on the CardDAV server, so threads cover concurrency.
threads = int(os.environ.get('THREADS', '8'))

#: A large address book on modest hardware takes well over the default 30s.
timeout = int(os.environ.get('WORKER_TIMEOUT', '120'))

accesslog = '-'
errorlog = '-'


def on_starting(server):
    if server.cfg.workers != 1:
        raise RuntimeError(
            "GUIVCard keeps sessions and the card cache in process memory; "
            "run exactly one worker (workers=%r was requested)." % server.cfg.workers
        )
