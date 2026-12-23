"""The tests that import this module use a temporary per-user folder, never the user's own (DOPPELCODE_HOME, or
~/.doppelcode). It is set on the first import, holds for the commands the tests start too, and is removed at the end
of the run."""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

TEST_HOME = Path(tempfile.mkdtemp(prefix="doppel_test_home_")).resolve()
os.environ["DOPPELCODE_HOME"] = str(TEST_HOME)
atexit.register(shutil.rmtree, TEST_HOME, True)
