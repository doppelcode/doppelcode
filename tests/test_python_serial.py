"""doppel check on a Python tool that reads a serial line in a worker thread.

* "N file(s) compared as syntax trees, DIFFER" must not appear while the round trip is OK: the output strings the
  twin hides (hide_output_strings: print, logging) are normalized before the comparison, as hidden strings are; a
  real difference names its file, line and the first node that differs (original and twin).
* No false leaks from library words: words of the serial library (``port`` and ``baudrate``, keyword arguments
  and attributes; ``xoff``, the end of its ``xonxoff`` option) that the project's own names, or its codename folder
  ``ZelPort_Frames``, contain as a part. A word the twin keeps as a library name tells nothing about the project: a
  hint, not a leak. A part only the project's names have stays a leak. Without the library rule each of them would
  be a leak (the last test), so the assertions are not true by accident.
Fixtures are invented.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from doppelcode.project import Project  # noqa: E402

TOOL = '''import logging
import threading
import serial

log = logging.getLogger(__name__)


class FrameLogger:
    def __init__(self):
        self.port = None
        self.baudrate = 115200
        self.daemon = True
        self.worker = None
        self.link = None

    def open(self, port):
        baudrate = int(self.baudrate)
        self.link = serial.Serial(port=port, baudrate=baudrate, timeout=0.1, xonxoff=False)
        self.link.port = port
        self.link.baudrate = baudrate
        self.port = port
        print(f"Opened {port} at {baudrate}")
        log.info("line up on %s", port)
        self.worker = threading.Thread(target=self.pump, daemon=self.daemon)
        self.worker.start()

    def pump(self):
        daemon = self.worker.daemon
        print("daemon is", daemon)
        self.link.write(b"R1" if daemon else b"R0")


class FrameStats:
    def __init__(self):
        self.port_count = 0
        self.port_title = "Port"
        self.baudrate_seen = []
        self.baudrate_entry = 0
        self.xoff_count = 0
        self.xoff_level = 3
        self.xoff_title = "XOFF level"
        self.daemon_state = False
        self.daemon_title = "Worker"
        self.quasar_gain = 2
        self.quasar_offset = "Quasar offset"
'''

# the serial library's words: keyword arguments and attributes (port, baudrate), the end of an option (xonxoff)
LIBRARY_WORDS = ("port", "baudrate", "xoff")


class SerialToolCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_serial_")).resolve()
        self.root = self.tmp / "ZelPort_Frames"
        self.root.mkdir()
        (self.root / "frame_logger.py").write_text(TOOL, encoding="utf-8")
        # as doppel init writes a new project's config: output strings hidden
        (self.root / ".doppel").mkdir()
        (self.root / ".doppel" / "config.json").write_text('{"hide_output_strings": true}', encoding="utf-8")
        Project(self.root, self.tmp / "tw").export()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_hidden_output_strings_are_no_syntax_difference(self):
        self.assertTrue(Project(self.root).cfg.get("hide_output_strings"))
        rep = Project(self.root).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual((rep.python_checked, rep.python_differ), (1, []))

    def test_a_real_difference_names_file_line_and_node(self):
        twin = next((self.tmp / "tw").glob("*.py"))
        twin.write_text(twin.read_text(encoding="utf-8").replace("timeout=0.1", "timeout=0.2"), encoding="utf-8")
        rep = Project(self.root).check(compile_check=True)
        self.assertEqual(len(rep.python_differ), 1, rep.python_differ)
        line = TOOL.splitlines().index(
            "        self.link = serial.Serial(port=port, baudrate=baudrate, timeout=0.1, xonxoff=False)") + 1
        self.assertEqual(rep.python_differ[0], f"frame_logger.py:{line}: the twin's syntax tree differs from the "
                                               "original: `0.1` in the original, `0.2` in the twin")

    @staticmethod
    def leak_words(rep) -> set[str]:
        return {w.split("'")[1] for _rel, _line, items in rep.leak_items for k, w in items if k == "name part"}

    def test_library_api_words_are_not_leaks(self):
        rep = Project(self.root).check(compile_check=False)
        for lib in LIBRARY_WORDS:
            self.assertNotIn(lib, self.leak_words(rep), rep.leaks)
            self.assertIn(lib, rep.part_hint_words, "reported as a hint, not dropped")
        self.assertIn("quasar", self.leak_words(rep), "a part only the project's names have stays a leak")

    def test_without_the_library_rule_they_would_be_leaks(self):
        with mock.patch.object(Project, "_library_words", lambda self, parts: set()):
            rep = Project(self.root).check(compile_check=False)
        for lib in LIBRARY_WORDS:
            self.assertIn(lib, self.leak_words(rep), rep.leaks)


if __name__ == "__main__":
    unittest.main()
