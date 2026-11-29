"""DoppelCode (then cobf) 0.7.0b2: defaults that work on a first try (Beta_Final_Fixes_Request, items 1 to 4)."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode.config import write_default_config  # noqa: E402
from doppelcode.project import Project  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b2_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str], config: dict | None) -> tuple[Path, Path, Project]:
        orig, twin = self.tmp / "p", self.tmp / "p_twin"
        for rel, text in files.items():
            (orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (orig / rel).write_text(text, encoding="utf-8", newline="")
        if config is not None:
            (orig / ".doppel").mkdir(exist_ok=True)
            (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        proj = Project(orig, twin)
        proj.export()
        return orig, twin, proj


CMAKE = {"gain.c": "int gain_apply(int x) { return x * 2; }\n",
         "CMakeLists.txt": "project(gain C)\nadd_library(gain STATIC gain.c)\nadd_executable(gain-demo gain.c)\n"}


class CMakeDefaultTests(Base):
    """Item 1 (P12) and item 4: a CMake project keeps file names and target names by default."""

    def test_empty_config(self):
        orig, twin, proj = self.project(CMAKE, None)
        self.assertTrue((twin / "gain.c").is_file())
        self.assertRegex((twin / "gain.c").read_text(encoding="utf-8"), r"int fn_\d{4}\(")
        cm = (twin / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("add_library(gain STATIC gain.c)", cm)            # item 4: the target keeps its name
        self.assertIn("add_executable(gain-demo gain.c)", cm)
        self.assertTrue(any("CMake build found" in n and '"rename_files": true' in n for n in proj.auto_notes))
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])

    def test_init_config_still_automatic(self):
        (self.tmp / "p").mkdir()
        write_default_config(self.tmp / "p")
        orig, twin, _ = self.project(CMAKE, None)
        self.assertTrue((twin / "gain.c").is_file())

    def test_explicit_true_wins(self):
        orig, twin, proj = self.project(CMAKE, {"rename_files": True})
        self.assertFalse((twin / "gain.c").exists())
        self.assertEqual(proj.auto_notes, [])

    def test_no_build_no_change(self):
        _, twin, proj = self.project({"gain.c": CMAKE["gain.c"]}, None)
        self.assertFalse((twin / "gain.c").exists())
        self.assertEqual(proj.auto_notes, [])


PYTEST = {
    "pyproject.toml": '[project]\nname = "tones"\n[project.optional-dependencies]\ntest = ["pytest"]\n',
    "tones/__init__.py": "", "tones/scale.py": "def semitones(name, octave):\n    return octave * 12\n",
    "tests/conftest.py": ("import pytest\n\n\ndef pytest_configure(config):\n"
                          "    config.addinivalue_line('markers', 'slow: slow tests')\n\n\n"
                          "@pytest.fixture\ndef octave_size():\n    return 12\n"),
    "tests/test_scale.py": ("from tones.scale import semitones\n\n\ndef test_octave(octave_size, tmp_path):\n"
                            "    assert semitones('A', 1) == octave_size\n\n\nclass TestScale:\n"
                            "    def test_zero(self, monkeypatch):\n        assert semitones('C', 0) == 0\n"),
}


class PytestDefaultTests(Base):
    """Item 2 (P9): pytest finds tests, hooks and fixtures by name; they stay by default."""

    def test_names_kept(self):
        orig, twin, proj = self.project(PYTEST, None)
        test_file = next(twin.rglob("test_scale.py"))
        text = test_file.read_text(encoding="utf-8")
        for kept in ("def test_octave(", "tmp_path", "class TestScale", "def test_zero(self, monkeypatch)"):
            self.assertIn(kept, text)
        self.assertNotIn("semitones", text)                              # the project's own names: renamed
        conf = next(twin.rglob("conftest.py")).read_text(encoding="utf-8")
        self.assertIn("def pytest_configure(config):", conf)
        self.assertTrue(any("pytest found" in n for n in proj.auto_notes))
        self.assertEqual(Project(orig).check(compile_check=True).python_differ, [])

    def test_switch_off(self):
        _, twin, proj = self.project(PYTEST, {"keep_test_names": False})
        self.assertFalse(list(twin.rglob("test_scale.py")))
        self.assertFalse([n for n in proj.auto_notes if "pytest" in n])


class ShebangScriptTests(Base):
    """Item 3 (P10): scripts without an extension that start with '#!' are copied as text."""

    def test_script_copied(self):
        files = {"gain.c": CMAKE["gain.c"],
                 "scripts/mkdocs": "#!/usr/bin/env perl\n# make the man pages\nmy $f = 'gain_apply';\nprint $f;\n",
                 "scripts/blob": "not a script\n"}
        orig, twin, _ = self.project(files, {"comments": "hide"})
        script = twin / "scripts" / "mkdocs"
        self.assertTrue(script.is_file())
        self.assertTrue(script.read_text(encoding="utf-8").startswith("#!/usr/bin/env perl"))
        self.assertRegex(script.read_text(encoding="utf-8"), r"'fn_\d{4}'")   # names translated
        self.assertFalse((twin / "scripts" / "blob").exists())
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])


class BuildInputTests(Base):
    """Text files a build file names are build inputs (curl docs: symbols-in-versions, mainpage.idx)."""

    FILES = dict(CMAKE)
    FILES["CMakeLists.txt"] += ("add_custom_command(OUTPUT syms.md COMMAND perl ${CMAKE_SOURCE_DIR}/mksyms.pl "
                                "${CMAKE_SOURCE_DIR}/symbols-in-versions mainpage.idx)\n")
    FILES.update({"symbols-in-versions": "CURLOPT_URL 7.1\n", "mainpage.idx": "gain.c\n",
                  "mksyms.pl": "#!/usr/bin/perl\nprint 'gain';\n", "unrelated-notes": "x\n"})

    def test_none_lists_them(self):
        orig, twin, proj = self.project(self.FILES, None)                 # data_files: none (default)
        for name in ("symbols-in-versions", "mainpage.idx"):
            self.assertFalse((twin / name).exists(), name)
        self.assertTrue((twin / "mksyms.pl").is_file())                    # a script: always copied
        listing = (orig / ".doppel" / "build_inputs.txt").read_text(encoding="utf-8")
        self.assertIn("symbols-in-versions", listing)
        self.assertEqual(len([n for n in proj.auto_notes if '"data_files": "build"' in n]), 1)

    def test_build_copies_them(self):
        orig, twin, proj = self.project(self.FILES, {"data_files": "build"})
        for name in ("symbols-in-versions", "mainpage.idx", "mksyms.pl"):
            self.assertTrue((twin / name).is_file(), name)
        self.assertFalse((twin / "unrelated-notes").exists())
        self.assertFalse([n for n in proj.auto_notes if "not copied" in n])
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])


if __name__ == "__main__":
    unittest.main()
