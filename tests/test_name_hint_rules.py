"""Name hints next to kept library names, stored real text, and old twin names.

A real name part counts only as a hint when any identifier the twin keeps merely starts or ends with it
("zorb" of a real name, next to a kept library name "zorbline"). Not changed yet: the same rule makes "span" a hint
next to "columnspan" (an option of a GUI toolkit), and no rule found tells the two apart. The rule
stays for now (a limitation in the README); the case stays here as an expected failure.
A name space change must never touch stored real text (strings, secret texts); and the state folder holds
real names (the vault, the new leaks list), so it gets an ignore file that keeps everything but the config out of
version control. An old twin name from before a name space change reads back to the real name.
Fixtures are invented.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli
from doppelcode.project import Project
from doppelcode.prompt import PromptTranslator
from doppelcode.trust import which


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_v2low_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str], config: dict | None = None, name: str = "pv") -> Path:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        if config is not None:
            (root / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        return root


class LibraryWordWholeParts(Base):
    # a part counts when two renamed names have it (zorb_calibrate, zorb_reset)
    SRC = ("import extlib\n\n\ndef zorb_calibrate(x):\n    # the zorb stage\n    return extlib.zorbline(x)\n\n\n"
           "def zorb_reset():\n    return 0\n")
    CFG = {"comments": "scrub"}

    @unittest.expectedFailure           # open, see the module docstring
    def test_a_kept_name_that_only_starts_with_a_part_does_not_hide_it(self):
        root = self.project({"m.py": self.SRC}, self.CFG)
        Project(root, self.tmp / "twin").export()
        p = Project(root)
        self.assertIn("zorbline", p.vault.data["twin_idents"], "fixture: the library name is kept")
        rep = p.check(compile_check=False)
        self.assertTrue(any("zorb" in leak for leak in rep.leaks), rep.leaks)

    def test_a_whole_part_of_a_kept_name_is_still_a_hint(self):
        src = self.SRC.replace("extlib.zorbline", "extlib.zorb_line")
        root = self.project({"m.py": src}, self.CFG)
        Project(root, self.tmp / "twin").export()
        rep = Project(root).check(compile_check=False)
        self.assertFalse(any("zorb" in leak for leak in rep.leaks), rep.leaks)


class NameSpaceKeepsRealText(Base):
    SRC = ('#include <stdio.h>\nstatic const int gain_table[4] = {311, 577, 911, 1213};\n'
           'int fn_tick(int i)\n{\n    printf("fn_1_0004 failed\\n");\n    return gain_table[i];\n}\n')

    def test_renumbering_leaves_stored_strings_and_secrets_alone(self):
        root = self.project({"m.c": self.SRC}, {"strings": "hide", "secret_symbols": ["gain_table"]})
        Project(root, self.tmp / "twin").export(name_space=1)
        before = json.loads((root / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        Project(root, self.tmp / "twin").export(name_space=2)
        after = json.loads((root / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(before["strings"].values()), sorted(after["strings"].values()))
        self.assertIn('"fn_1_0004 failed\\n"', list(after["strings"].values()))
        self.assertEqual(sorted(m["literal"] for m in before["secrets"].values()),
                         sorted(m["literal"] for m in after["secrets"].values()))
        self.assertEqual(sorted(before.get("secret_texts", {})), sorted(after.get("secret_texts", {})))
        self.assertTrue(all(v.startswith("K_2_") for v in after["secret_sites"].values()), after["secret_sites"])


class FormerNames(Base):
    def test_an_old_twin_name_reads_back_after_a_name_space_change(self):
        root = self.project({"m.c": "int valve_open(int x)\n{\n    return x;\n}\n"})
        Project(root, self.tmp / "twin").export(name_space=1)
        old = Project(root).vault.words["valve_open"]
        Project(root, self.tmp / "twin").export(name_space=2)
        p = Project(root)
        self.assertNotEqual(p.vault.words["valve_open"], old)
        with mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            self.assertEqual(PromptTranslator(p).to_original(f"call {old} first").text, "call valve_open first")


class StateFolderIgnore(Base):
    def test_init_and_export_write_the_ignore_file(self):
        root = self.tmp / "pi"
        (root / "src").mkdir(parents=True)
        (root / "src" / "a.c").write_text("int lamp_dim(int x)\n{\n    return x;\n}\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["init", str(root)]), 0)
        ignore = (root / ".doppel" / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("*\n", ignore)
        self.assertIn("!config.json", ignore)
        root2 = self.project({"a.c": "int lamp_dim(int x)\n{\n    return x;\n}\n"}, name="pj")
        Project(root2, self.tmp / "twin2").export()
        self.assertTrue((root2 / ".doppel" / ".gitignore").is_file())

    def test_an_existing_ignore_file_is_not_changed(self):
        root = self.project({"a.c": "int lamp_dim(int x)\n{\n    return x;\n}\n"})
        (root / ".doppel" / ".gitignore").write_text("vault.json\n", encoding="utf-8")
        Project(root, self.tmp / "twin").export()
        self.assertEqual((root / ".doppel" / ".gitignore").read_text(encoding="utf-8"), "vault.json\n")

    @unittest.skipUnless(which("git"), "needs git")
    def test_version_control_sees_only_the_config(self):
        root = self.project({"a.c": "int lamp_dim(int x)\n{\n    return x;\n}\n"}, {"comments": "hide"})
        git = which("git")
        subprocess.run([git, "init", "-q", str(root)], check=True, capture_output=True)
        Project(root, self.tmp / "twin").export()
        Project(root).check(compile_check=False)
        out = subprocess.run([git, "status", "--porcelain", "--untracked-files=all"], cwd=root, check=True,
                             capture_output=True, text=True).stdout
        state = sorted(line[3:] for line in out.splitlines() if ".doppel/" in line)
        self.assertEqual(state, [".doppel/.gitignore", ".doppel/config.json"], out)


if __name__ == "__main__":
    unittest.main()
