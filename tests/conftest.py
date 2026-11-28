"""Shared test setup.

app.config reads the environment once at import, so the variables a test needs
must be in place before any app module is imported. conftest.py runs first,
which is why this lives here rather than in a fixture.
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# A host that cannot resolve, so a test that accidentally reaches the network
# fails fast and loudly instead of hanging or hitting something real.
os.environ.setdefault('CARDDAV_URL', 'http://radicale.invalid:5232/{username}/')
os.environ.setdefault('SECRET_KEY', 'test-secret-key-not-used-anywhere-real')
os.environ.setdefault('CARDDAV_TIMEOUT', '5')

# The round-trip suite predates pytest: its test_* functions report failures
# through a module-level list and a check() printer instead of asserting, so
# letting pytest collect them would make every one of them pass regardless of
# the result. tests/test_vcard_suite.py runs it properly, as its own process.
collect_ignore = ['test_vcard_roundtrip.py']
