"""Run the vCard round-trip suite and believe its exit code.

tests/test_vcard_roundtrip.py is the specification of what preserving a card
means, and it is deliberately framework-free: a module-level FAILURES list, a
check() printer, and an explicit registry in main(). It runs as a separate
process so its sys.path handling and its global state cannot leak into the
rest of the suite, and so its own exit code is what decides the result.
"""

import subprocess
import sys
from pathlib import Path

SUITE = Path(__file__).with_name('test_vcard_roundtrip.py')


def test_the_round_trip_suite_passes():
    completed = subprocess.run(
        [sys.executable, str(SUITE)],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    assert completed.returncode == 0, (
        'the vCard round-trip suite reported failures:\n'
        + (completed.stdout or '')[-4000:]
        + (completed.stderr or '')[-2000:]
    )
