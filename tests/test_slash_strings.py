"""A string literal with a long row of slashes (a printed separator line) must not stall export, check or import.

The question "is this string a path?" is asked for every string of every file. Its answer decides which strings get
file-shaped aliases, so it must stay exactly the same: the pattern it had before is kept here and compared.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import doppel_home, in_time  # noqa: E402,F401  (the run's temporary per-user folder)

from doppelcode import strhide  # noqa: E402
from doppelcode.project import Project  # noqa: E402

BEFORE = re.compile(r"(?:[A-Za-z]:)?(?:\.{1,2}|[\w.\-]+)?(?:(?:/|\\\\)+(?:\.{1,2}|[\w.\-]+)?)*")
LINE = 'const char *line = "' + "/" * 40 + '!";\n'
CODE = "int falcon_read(void)\n{\n    return 0;\n}\n"


class PathQuestionTests(unittest.TestCase):
    def test_long_rows_end_in_time(self):
        for name, body in {"slashes, then a mark": "/" * 40 + "!", "slashes, then an escape": "/" * 40 + "\\n",
                           "parent folders": "/.." * 40 + "!", "escaped backslashes": "\\\\" * 40 + "!",
                           "a very long row": "/" * 20000 + " "}.items():
            with self.subTest(name):
                self.assertEqual(in_time.call("strhide", "is_path_literal", f'"ab{body}"'), [False])

    def test_same_answer_as_before_for_every_short_string(self):
        paths = 0
        for n in range(7):
            for chars in itertools.product("a.-/\\: ", repeat=n):
                body = "".join(chars)
                old = BEFORE.fullmatch(body) is not None
                paths += old
                if (strhide._PATH_BODY_RE.fullmatch(body) is not None) != old:
                    self.fail(f"{body!r}: before {old}")
        self.assertGreater(paths, 1000)          # the comparison saw both answers

    def test_known_strings(self):
        for body, want in {"data/out.bin": True, "InputFiles//": True, "C:\\\\x\\\\ab.wav": True, "../inc/ab.h": True,
                           "rec_01.dat": True, "ab": False, "a/b": False, "Rate: %d Hz": False, "ab/c d": False,
                           "http://ab": False}.items():
            self.assertIs(strhide.is_path_literal(f'"{body}"'), want, body)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_slashes_")).resolve()
        self.orig, self.twin = self.tmp / "proj", self.tmp / "twin"
        (self.orig / ".doppel").mkdir(parents=True)
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({}), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def source(self, text: str) -> None:
        (self.orig / "main.c").write_text(text, encoding="utf-8")

    def test_export_ends(self):
        self.source(LINE + CODE)
        got = in_time.command("export", self.orig, "--out", self.twin)
        self.assertIsNotNone(got, "export did not end")
        self.assertEqual(got[0], 0, got[1])

    def test_check_ends(self):
        self.source(CODE)
        Project(self.orig, self.twin).export()
        self.source(LINE + CODE)
        self.assertIsNotNone(in_time.command("check", self.orig, "--no-compile"), "check did not end")

    def test_import_ends(self):
        self.source(CODE)
        Project(self.orig, self.twin).export()
        copy = next(self.twin.rglob("*.c"))
        copy.write_text(copy.read_text(encoding="utf-8") + LINE, encoding="utf-8")
        got = in_time.command("import", self.orig, "--dry-run")
        self.assertIsNotNone(got, "import did not end")
        self.assertEqual(got[0], 0, got[1])
        self.assertIn("main.c", got[1])


if __name__ == "__main__":
    unittest.main()
