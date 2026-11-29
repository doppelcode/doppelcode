"""DoppelCode 0.7.0b3: the rename from cobf. New projects use .doppel; projects and twins made with cobf
still work (the .cobf folder, the old stub text, cobf_secrets, $(COBF_PATH_n))."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402
from doppelcode.project import CobfError, DoppelError, Project  # noqa: E402

PY = ('GAIN = 0.973\n\n\ndef scale(x):\n    """Scale."""\n    return x * GAIN\n\n\n'
      'def detect(x):\n    return scale(x) > 1.5\n')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b3_"))
        self.orig, self.twin = self.tmp / "p", self.tmp / "tw"
        self.orig.mkdir()
        (self.orig / "m.py").write_text(PY, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class StateFolderTests(Base):
    def test_new_project_uses_doppel(self):
        Project(self.orig, self.twin).export()
        self.assertTrue((self.orig / ".doppel" / "vault.json").is_file())
        self.assertFalse((self.orig / ".cobf").exists())

    def test_cobf_folder_still_read_with_a_notice(self):
        (self.orig / ".cobf").mkdir()
        (self.orig / ".cobf" / "config.json").write_text(json.dumps({"comments": "hide"}))
        Project(self.orig, self.twin).export()
        self.assertTrue((self.orig / ".cobf" / "vault.json").is_file())   # the old folder stays in use
        self.assertFalse((self.orig / ".doppel").exists())
        self.assertTrue(Project(self.orig).legacy_state)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            cli.main(["check", str(self.orig), "--no-compile"])
        self.assertIn("rename it to .doppel", err.getvalue().lower())
        # renamed by the user: everything continues from .doppel
        (self.orig / ".cobf").rename(self.orig / ".doppel")
        self.assertFalse(Project(self.orig).legacy_state)
        self.assertEqual(Project(self.orig).check(compile_check=False).roundtrip_failures, [])


class LegacyTwinTests(Base):
    """A twin written by cobf 0.7.0b2 (old markers) imports with DoppelCode."""

    def test_old_markers_import(self):
        cfg = {"core_functions": ["m.py::scale"], "secret_symbols": ["GAIN"]}
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps(cfg))
        Project(self.orig, self.twin).export()
        tw = next(p for p in self.twin.glob("*.py") if not p.name.startswith("doppel_"))
        text = tw.read_bytes().decode("utf-8")                              # line endings as written
        self.assertIn("doppel: body withheld (B_0001)", text)
        self.assertIn("from doppel_secrets import", text)
        # turn the twin into what cobf 0.7.0b2 wrote, as the vault's baseline (an old twin, unchanged)
        old = (text.replace("doppel: body withheld", "cobf: body withheld")
               .replace("from doppel_secrets import", "from cobf_secrets import").replace("  # doppel\n", "  # cobf\n"))
        restored = Project(self.orig)._restore(Project(self.orig).reverse_translator(), "python", old.encode(), "m.py")
        self.assertEqual(restored, (self.orig / "m.py").read_bytes())

    def test_old_path_placeholder_restored(self):
        p = Project(self.orig, self.twin)
        p.export()
        p.vault.data.setdefault("abs_paths", {})["COBF_PATH_0001"] = "C:/tools/bin"
        p.vault.save()
        out = Project(self.orig)._restore(Project(self.orig).reverse_translator(), "text",
                                          b"TOOLS = $(COBF_PATH_0001)\n", "build.mk")
        self.assertEqual(out, b"TOOLS = C:/tools/bin\n")

    def test_old_error_name(self):
        self.assertIs(CobfError, DoppelError)


class CommandAliasTests(Base):
    def test_version(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--version"])
        from doppelcode import __version__
        self.assertEqual(out.getvalue().strip(), f"DoppelCode {__version__}")


if __name__ == "__main__":
    unittest.main()
