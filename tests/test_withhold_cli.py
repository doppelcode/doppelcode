"""doppel withhold add / remove.

The editor extension wrote core_functions and core_modules into .doppel/config.json itself, with its own port of
the function parser. The CLI now owns the edit: ``withhold add PROJECT ENTRY...`` and ``withhold remove PROJECT
ENTRY...``. An entry with "::" is a function (file::Symbol, or file::Class for every method of a class), checked with
the CLI's own parser; any other entry is a file or folder (core_modules, a folder written with a trailing "/").
The config is backed up first (config.json.bak) and replaced in one step; adding what is there already changes
nothing and says so. Fixtures are invented.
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

C_SRC = "int mix_gain(int x)\n{\n    return x * 3;\n}\n\nint plain_add(int a, int b)\n{\n    return a + b;\n}\n"
PY_SRC = "class Shaper:\n    def bend(self, x):\n        return x * 2\n\n\ndef flat(x):\n    return x\n"


class WithholdCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_1145_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.root = self.tmp / "pw"
        for rel, text in {"src/mix.c": C_SRC, "dsp/shape.py": PY_SRC, "notes.txt": "x\n"}.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")
        (self.root / ".doppel").mkdir()
        (self.root / ".doppel" / "config.json").write_text(json.dumps({"comments": "hide"}), encoding="utf-8")

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def cfg(self) -> dict:
        return json.loads((self.root / ".doppel" / "config.json").read_text(encoding="utf-8"))

    def test_add_a_function_before_the_first_export(self):
        code, out = self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cfg()["core_functions"], ["src/mix.c::mix_gain"])
        self.assertTrue((self.root / ".doppel" / "config.json.bak").is_file())
        self.assertIn("added", out)

    def test_adding_again_changes_nothing_and_says_so(self):
        self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        before = (self.root / ".doppel" / "config.json").read_bytes()
        code, out = self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        self.assertEqual(code, 0, out)
        self.assertIn("already", out)
        self.assertEqual((self.root / ".doppel" / "config.json").read_bytes(), before)

    def test_a_class_withholds_its_methods_and_a_method_is_found(self):
        code, out = self.run_cli("withhold", "add", str(self.root), "dsp/shape.py::Shaper",
                                 "dsp/shape.py::Shaper.bend")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cfg()["core_functions"], ["dsp/shape.py::Shaper", "dsp/shape.py::Shaper.bend"])

    def test_files_and_folders_go_to_core_modules_normalized(self):
        code, out = self.run_cli("withhold", "add", str(self.root), "dsp", "src\\mix.c")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cfg()["core_modules"], ["dsp/", "src/mix.c"])
        code, out = self.run_cli("withhold", "add", str(self.root), "dsp/")
        self.assertIn("already", out)
        code, out = self.run_cli("withhold", "remove", str(self.root), "dsp\\")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cfg()["core_modules"], ["src/mix.c"])

    def test_remove_a_function(self):
        self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain", "src/mix.c::plain_add")
        code, out = self.run_cli("withhold", "remove", str(self.root), "src/mix.c::mix_gain")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cfg()["core_functions"], ["src/mix.c::plain_add"])
        code, out = self.run_cli("withhold", "remove", str(self.root), "src/mix.c::mix_gain")
        self.assertIn("not withheld", out)

    def test_bad_entries_are_refused_and_nothing_is_written(self):
        for entry in ("../x.c::f", str(self.root / "src" / "mix.c") + "::mix_gain", "src/mix.c::no_such_fn",
                      "notes.txt::x", "src/none.c::f", "missing_folder", "src/mix.c::"):
            with self.subTest(entry=entry):
                code, out = self.run_cli("withhold", "add", str(self.root), entry)
                self.assertEqual(code, 2, out)
                self.assertNotIn("core_functions", self.cfg())
                self.assertNotIn("core_modules", self.cfg())

    def test_one_bad_entry_stops_the_whole_call(self):
        code, out = self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain", "src/mix.c::nope")
        self.assertEqual(code, 2, out)
        self.assertNotIn("core_functions", self.cfg())

    def test_first_protection_says_strings_will_be_hidden(self):
        code, out = self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        self.assertIn('strings', out)
        self.assertIn("hidden", out)

    def test_no_strings_note_when_the_project_sets_strings(self):
        (self.root / ".doppel" / "config.json").write_text(json.dumps({"strings": "scrub"}), encoding="utf-8")
        code, out = self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        self.assertNotIn("hidden from the next export", out)

    def test_json_output_for_the_extension(self):
        raw = io.BytesIO()
        wrapper = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", new=wrapper):
            code = cli.main(["withhold", "add", str(self.root), "src/mix.c::mix_gain", "dsp", "--json"])
        wrapper.flush()
        self.assertEqual(code, 0)
        data = json.loads(raw.getvalue().decode("ascii"))
        self.assertEqual(data["changed"], [{"key": "core_functions", "entry": "src/mix.c::mix_gain"},
                                           {"key": "core_modules", "entry": "dsp/"}])
        self.assertEqual(data["unchanged"], [])
        self.assertTrue(data["strings_hidden"])

    def test_export_after_add_withholds_the_body(self):
        self.run_cli("withhold", "add", str(self.root), "src/mix.c::mix_gain")
        code, out = self.run_cli("export", str(self.root), "--out", str(self.tmp / "twin"))
        self.assertEqual(code, 0, out)
        twin_c = next((self.tmp / "twin").rglob("*.c")).read_text(encoding="utf-8")
        self.assertIn("body withheld", twin_c)
        self.assertNotIn("x * 3", twin_c)


if __name__ == "__main__":
    unittest.main()
