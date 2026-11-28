import subprocess
import sys
import tempfile
from pathlib import Path

from tests.conftest import TEST_DB_NAME


def test_session_holds_exclusive_run_lock():
    code = (
        "import fcntl, sys\n"
        f"f = open({str(Path(tempfile.gettempdir()) / f'{TEST_DB_NAME}.lock')!r}, 'w')\n"
        "try:\n"
        "    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n"
        "    sys.exit(3)\n"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 3  # noqa: S603
