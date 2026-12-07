"""Small leaks under strings: scrub.

Earlier rounds hid small-integer entries of a secret table in the text of functions that use the table, and gave
every key of the project's dicts an alias. Left open, found by probing:

* keys made with dict(k=...) stayed readable (dict's keyword arguments were taken as a library call's), and so did
  every f['k'] that reads them;
* the check warning for strings: scrub with protection quoted DoppelCode's own stub text as its example;
* export said nothing about strings: scrub with protection (only check did).

Fixtures are invented.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli
from doppelcode.project import Project, python_dict_keys, python_library_keys

KEYS_PY = '''def feats(x):
    return dict(f2=x, zcr=x * 2)


def show(f):
    return f['f2'] + f['zcr']
'''
LIB_PY = '''import fakelib


def send(u):
    return fakelib.post(dict(user_name=u))
'''
WITHHELD_PY = '''def secret_mix(x):
    return x * 7


def banner():
    print("Tank level meter")
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_1115_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str], config: dict) -> tuple[Path, Path]:
        root, twin = self.tmp / "pk", self.tmp / "twin"
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        return root, twin

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv))
        return code, out.getvalue()


class DictKeywordKeys(Base):
    def test_dict_keywords_are_dict_keys(self):
        self.assertEqual(python_dict_keys(KEYS_PY), {"f2", "zcr"})

    def test_dict_keywords_handed_to_a_library_call_are_library_keys(self):
        self.assertEqual(python_library_keys(LIB_PY, {"fakelib"}), {"user_name"})

    def test_keys_made_with_dict_keywords_get_aliases_and_the_twin_parses(self):
        root, twin = self.project({"m.py": KEYS_PY}, {"strings": "scrub"})
        code, out = self.run_cli("export", str(root), "--out", str(twin))
        self.assertEqual(code, 0, out)
        text = next(twin.glob("*.py")).read_text(encoding="utf-8")
        for key in ("f2", "zcr"):
            self.assertNotRegex(text, rf"\b{key}\b", text)
        rep = Project(root).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))

    def test_a_library_calls_dict_keys_stay(self):
        root, twin = self.project({"m.py": LIB_PY}, {"strings": "scrub"})
        code, out = self.run_cli("export", str(root), "--out", str(twin))
        self.assertEqual(code, 0, out)
        self.assertIn("dict(user_name=", next(twin.glob("*.py")).read_text(encoding="utf-8"))


class ScrubWithProtection(Base):
    CFG = {"strings": "scrub", "core_functions": ["m.py::secret_mix"]}

    def test_export_warns(self):
        root, twin = self.project({"m.py": WITHHELD_PY}, self.CFG)
        code, out = self.run_cli("export", str(root), "--out", str(twin))
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^warning: .*strings: scrub with protected code", out)

    def test_check_example_is_a_user_string_not_the_stub(self):
        root, twin = self.project({"m.py": WITHHELD_PY}, self.CFG)
        self.run_cli("export", str(root), "--out", str(twin))
        rep = Project(root).check(compile_check=False)
        warn = next(w for w in rep.warnings if w.startswith("strings: scrub"))
        self.assertNotIn("body withheld", warn)
        self.assertIn("Tank level meter", warn)

    def test_no_warning_when_strings_are_hidden_by_default(self):
        root, twin = self.project({"m.py": WITHHELD_PY}, {"core_functions": ["m.py::secret_mix"]})
        code, out = self.run_cli("export", str(root), "--out", str(twin))
        self.assertNotIn("strings: scrub with protected code", out)


if __name__ == "__main__":
    unittest.main()
