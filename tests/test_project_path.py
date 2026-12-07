"""A project path that is not a folder stops every command with one clear line (no traceback,
nothing created, not even under the current folder); the "new config" warning only when an earlier config existed."""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402

COMMANDS = {
    "init": ["init"], "export": ["export"], "import": ["import"], "check": ["check"], "report": ["report"],
    "secrets": ["secrets", "list"], "withhold": ["withhold", "list"], "trust": ["trust"],
    "lookup": ["lookup", None, "x"], "translate": ["translate", None, "--to-twin", "--text", "x"],
}


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as e:                 # argparse
            code = int(e.code or 0)
    return code, out.getvalue(), err.getvalue()


class ProjectPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_path_")).resolve()
        self.cwd = os.getcwd()
        os.chdir(self.tmp)                      # a relative path must not create anything here
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def argv(self, cmd: str, project: str) -> list[str]:
        a = list(COMMANDS[cmd])
        if None in a:
            a[a.index(None)] = project
        else:
            a.insert(1 if cmd not in ("secrets", "withhold") else 2, project)
        return a

    def check_refused(self, cmd: str, project: str, why: str) -> None:
        code, out, err = run(self.argv(cmd, project))
        self.assertEqual(code, 2, (cmd, out, err))
        self.assertEqual(err.strip().splitlines(), [f"error: {why}: {project}"], (cmd, err))
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["afile.txt"] if (self.tmp / "afile.txt").exists()
                         else [], f"{cmd} created something")

    def test_every_command_refuses_a_missing_folder(self):
        for cmd in COMMANDS:
            with self.subTest(cmd=cmd):
                self.check_refused(cmd, "<D:\\work\\Projects\\Tool>", "project folder not found")
                self.check_refused(cmd, str(self.tmp / "no_such_project"), "project folder not found")

    def test_every_command_refuses_a_file(self):
        (self.tmp / "afile.txt").write_text("x", encoding="utf-8")
        for cmd in COMMANDS:
            with self.subTest(cmd=cmd):
                self.check_refused(cmd, str(self.tmp / "afile.txt"), "not a folder")


class NewConfigWarningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_init_")).resolve()
        self.root = self.tmp / "tool"
        self.root.mkdir()
        (self.root / "m.py").write_text("def scale(v):\n    return v * 2\n", encoding="utf-8")
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_first_init_says_nothing_about_an_earlier_config(self):
        code, out, _err = run(["init", str(self.root)])
        self.assertEqual(code, 0)
        self.assertNotIn("back to defaults", out)
        self.assertNotIn("WARNING", out)

    def test_a_removed_config_is_reported_with_the_restore_command(self):
        run(["init", str(self.root)])
        self.assertEqual(run(["export", str(self.root), "--out", str(self.tmp / "tw")])[0], 0)
        shutil.rmtree(self.root / ".doppel")
        code, out, _err = run(["init", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("WARNING:   new config: exclusions and sensitive terms are back to defaults - add them again", out)
        self.assertIn("--restore", out)


if __name__ == "__main__":
    unittest.main()
