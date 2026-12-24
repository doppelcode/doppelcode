"""The state folder of a project (.doppel) is looked at once, before a command starts.

There are no links in it, and it is no link itself. What is written there goes to a temporary file with a name of its
own first.

The links here lead from one folder to another in the test's own temporary folder. Fixtures are invented.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_places import folder_link  # noqa: E402
from doppelcode import cli, config, places, trust  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

INSIDE = "is a link, and DoppelCode uses no links in this folder"


def remove_link(link: Path) -> None:
    """The link only, never what it leads to."""
    if link.is_symlink():
        link.unlink()
    elif os.path.lexists(link):
        os.rmdir(link)                                  # a junction


class Base(unittest.TestCase):
    def setUp(self):
        self.name = looked_at.checked_name()
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_state_")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for change in (mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")}),
                       mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value="")):
            change.start()
            self.addCleanup(change.stop)
        self.root = self.tmp / "one"
        self.root.mkdir()
        (self.root / "m.py").write_text("def soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
        self.target = self.tmp / "target"
        self.target.mkdir()

    def link(self, link: Path, target: Path | None = None) -> Path:
        link.parent.mkdir(parents=True, exist_ok=True)
        if not folder_link(link, target or self.target):
            self.skipTest("cannot create a junction / symlink here")
        self.addCleanup(remove_link, link)              # before the temporary folder is cleared
        return link

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = looked_at.Said(), looked_at.Said()
        with looked_at.watch(self.name) as seen, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except looked_at.LookedUp:
                code = None
        self.assertEqual(seen, [], "a name was looked up")
        return code, out.getvalue(), err.getvalue()

    def refused(self, what: str, why: str, *argv: str) -> None:
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"{what} {why}", err)
        self.assertIn("Delete the link", err)
        self.assertNotIn("Traceback", err)


class LinksInside(Base):
    def test_every_command_stops_before_it_starts(self):
        Project(self.root).export()
        self.link(self.root / ".doppel" / "deep" / "more")
        root = str(self.root)
        for argv in (("init", root), ("export", root), ("check", root, "--no-compile"), ("import", root),
                     ("trust", root), ("report", root), ("lookup", root, "soften"),
                     ("translate", root, "--to-twin", "--text", "x")):
            with self.subTest(command=argv[0]):
                self.refused(".doppel/deep/more", INSIDE, *argv)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_in_each_state_folder(self):
        for n, name in enumerate((".doppel", ".cobf", ".doppel.bak")):
            root = self.tmp / f"p{n}"
            self.link(root / name / "more")
            with self.subTest(name=name):
                self.refused(f"{name}/more", INSIDE, "init", str(root))

    def test_a_file(self):
        (self.root / ".doppel").mkdir()
        for name in ("config.json", "leaks.txt"):
            (self.target / name).write_text("{}", encoding="utf-8")
            link = self.root / ".doppel" / name
            try:
                os.symlink(self.target / name, link)
            except OSError:
                self.skipTest("cannot create a symlink to a file here")
            self.addCleanup(remove_link, link)
            with self.subTest(name=name):
                self.refused(f".doppel/{name}", INSIDE, "export", str(self.root))
            remove_link(link)
            self.assertEqual((self.target / name).read_text(encoding="utf-8"), "{}")

    def test_what_the_link_says_is_not_read(self):
        self.link(self.root / ".doppel" / "more")
        with mock.patch.object(places, "_link_text", side_effect=AssertionError("read")):
            self.refused(".doppel/more", INSIDE, "export", str(self.root))

    def test_a_link_to_nothing(self):
        gone = self.tmp / "gone"
        gone.mkdir()
        self.link(self.root / ".doppel" / "more", gone)
        gone.rmdir()
        self.refused(".doppel/more", INSIDE, "export", str(self.root))

    def test_without_the_command_line(self):
        self.link(self.root / ".doppel" / "more")
        for call in (Project, trust.confirm):
            with self.assertRaisesRegex(DoppelError, INSIDE):
                call(self.root)


class TheFolderItself(Base):
    """It is no link either, wherever it leads, and what it says is not read."""

    def test_a_link(self):
        """To another project's state folder: that one stays as it is."""
        two = self.tmp / "two"
        two.mkdir()
        (two / "m.py").write_text("def settle(chunk):\n    return chunk * 3\n", encoding="utf-8")
        Project(two).export()
        kept = {p.name: p.read_bytes() for p in (two / ".doppel").iterdir() if p.is_file()}
        self.assertIn("vault.json", kept)
        for n, name in enumerate((".doppel", ".cobf", ".doppel.bak")):
            root = self.tmp / f"p{n}"
            root.mkdir()
            (root / "m.py").write_text("def soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
            self.link(root / name, two / ".doppel")
            for command in ("init", "export"):
                with self.subTest(name=name, command=command):
                    self.refused(name, INSIDE, command, str(root))
        self.assertEqual({p.name: p.read_bytes() for p in (two / ".doppel").iterdir() if p.is_file()}, kept)

    def test_a_link_to_nothing(self):
        gone = self.tmp / "gone"
        gone.mkdir()
        self.link(self.root / ".doppel", gone)
        gone.rmdir()
        self.refused(".doppel", INSIDE, "export", str(self.root))

    def test_without_the_command_line(self):
        self.link(self.root / ".doppel")
        for call in (Project, trust.confirm):
            with mock.patch.object(places, "_link_text", side_effect=AssertionError("read")), \
                    self.assertRaisesRegex(DoppelError, INSIDE):
                call(self.root)

    def test_a_project_that_is_reached_by_a_link(self):
        """Only the state folder is held to this, not the folder the project is in."""
        link = self.link(self.tmp / "by_link", self.root)
        code, out, err = self.run_cli("export", str(link))
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.root / ".doppel" / "vault.json").is_file())

    def test_no_state_folder(self):
        places.state_folder(self.root)
        places.state_folder(self.tmp / "none")


class TemporaryFiles(Base):
    """A file with a likely temporary name is not touched, and nothing is left behind."""

    def still_mine(self, path: Path) -> None:
        self.assertTrue(path.is_file(), f"{path.name}, a file of the user, is gone")
        self.assertEqual(path.read_text(encoding="utf-8"), "mine")

    def test_when_the_config_is_written(self):
        state = self.root / ".doppel"
        state.mkdir()
        (state / "config.json").write_text(json.dumps({"comments": "hide"}), encoding="utf-8")
        (state / "config.tmp").write_text("mine", encoding="utf-8")
        steps = [(lambda: config.set_config_value(self.root, "strings", "hide"),
                  {"comments": "hide", "strings": "hide"}),
                 (lambda: config.restore_config(self.root, {"comments": "keep"}), {"comments": "keep"})]
        for step, want in steps:
            step()
            self.assertEqual(json.loads((state / "config.json").read_text(encoding="utf-8")), want)
            self.still_mine(state / "config.tmp")
        self.assertEqual(sorted(p.name for p in state.iterdir()), ["config.json", "config.json.bak", "config.tmp"])

    def test_when_the_vault_is_written(self):
        (self.root / ".doppel").mkdir()
        (self.root / ".doppel" / "vault.tmp").write_text("mine", encoding="utf-8")
        Project(self.root).export()
        self.still_mine(self.root / ".doppel" / "vault.tmp")
        self.assertEqual([p.name for p in (self.root / ".doppel").glob("*.tmp")], ["vault.tmp"])

    def test_when_a_confirmation_is_written(self):
        """In the user's own folder."""
        home = self.tmp / "home"
        home.mkdir()
        (home / "trust.tmp").write_text("mine", encoding="utf-8")
        trust.remember_twin(self.root, self.target)
        self.assertTrue(trust.twin_confirmed(self.root, self.target))
        self.still_mine(home / "trust.tmp")
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["trust.json", "trust.tmp"])
        if os.name != "nt":
            self.assertEqual((home / "trust.json").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
