"""The files of a project: which entries the scan returns, which it leaves out, and that it names those.

A link is judged by what it says before anything behind it is looked at. The links here lead to the test's own
temporary folder; what a link says is replaced where a test needs another text. The tests of links on this computer
and of the order say how the scan always worked: they are green before the change too. One is not on Windows:
``test_a_link_back_to_the_project``. Fixtures are invented.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_state_folder import Base, remove_link  # noqa: E402
from doppelcode import places  # noqa: E402
from doppelcode.project import Project  # noqa: E402

WINDOWS = os.name == "nt"
AWAY = "a link to a place that is not on this computer"
INNER = "def settle(chunk):\n    return chunk * 3\n"
JUNCTION, OTHER_KIND = 0xA0000003, 0xA000001D           # numbers Windows gives to kinds of links


class Links(Base):
    """Helpers only."""

    def setUp(self):
        super().setUp()
        (self.target / "inner.py").write_text(INNER, encoding="utf-8")

    def symlink(self, link: Path, target: Path) -> Path:
        try:
            os.symlink(target, link, target_is_directory=target.is_dir())
        except OSError:
            self.skipTest("cannot create a symlink here")
        self.addCleanup(remove_link, link)
        return link

    @staticmethod
    def says(link: Path, text: str):
        """What this link says is replaced; every other link is read as always."""
        real = places._link_text
        return mock.patch.object(places, "_link_text", side_effect=lambda p: text if Path(p) == link else real(p))

    @staticmethod
    def followed():
        """The switch off: links to places on this computer outside the project are followed."""
        return mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", False, create=True)

    def to_nothing(self, link: Path) -> Path:
        """A folder link whose folder is gone."""
        gone = self.tmp / f"gone_{link.name}"
        gone.mkdir()
        self.link(link, gone)
        gone.rmdir()
        return link

    @staticmethod
    @contextlib.contextmanager
    def other_kind(link: Path):
        """``link`` plays a link that another system on this computer made and Windows cannot follow: what it says
        cannot be read, and every junction of the test has the number of that kind. No real entry of that kind is made."""
        text, number = places._link_text, lambda st: getattr(st, "st_reparse_tag", 0)

        def says(p):
            if Path(p) == link:
                raise places.NotHere("a link that cannot be read")
            return text(p)
        with mock.patch.object(places, "_link_text", side_effect=says), \
                mock.patch.object(places, "_reparse_tag", create=True,
                                  side_effect=lambda st: OTHER_KIND if number(st) == JUNCTION else number(st)):
            yield

    def config(self, **values) -> None:
        (self.root / ".doppel").mkdir(exist_ok=True)
        (self.root / ".doppel" / "config.json").write_text(json.dumps(values), encoding="utf-8")

    def scanned(self) -> list[str]:
        return [f.rel for f in Project(self.root).scan()[0]]

    def left_out(self, shown: str, link: Path) -> None:
        """The entry ``shown`` is left out and named when ``link`` leads to another place."""
        for text in looked_at.other_places("lib"):
            with self.subTest(text=text), self.says(link, text):
                code, out, err = self.run_cli("export", str(self.root))
                self.assertEqual(code, 0, out + err)
                self.assertIn(f"not exported: {shown}: {AWAY}", out)
                self.assertEqual(list(Project(self.root).vault.baseline), ["m.py"])
                for more in ([], ["--no-compile"]):
                    code, out, err = self.run_cli("check", str(self.root), *more)
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("this is no full check", out)
                    self.assertIn(f"\n  {shown}: {AWAY}", out)


class Entries(Links):
    @unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
    def test_a_folder_link_to_another_place(self):
        self.left_out("lib", self.link(self.root / "lib"))

    @unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
    def test_a_file_link_to_another_place(self):
        self.left_out("more.py", self.symlink(self.root / "more.py", self.target / "inner.py"))

    @unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
    def test_a_link_on_the_way(self):
        """The link in the project leads to a place on this computer, the link it leads to does not."""
        behind = self.link(self.tmp / "behind")
        self.link(self.root / "lib", behind)
        self.left_out("lib", behind)

    @unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
    def test_an_ignored_link_does_not_block(self):
        self.config(ignore=["lib"])
        link = self.link(self.root / "lib")
        with self.says(link, looked_at.other_places("lib")[0]):
            code, out, err = self.run_cli("export", str(self.root))
            self.assertEqual(code, 0, out + err)
            self.assertNotIn(AWAY, out)
            code, out, err = self.run_cli("check", str(self.root), "--no-compile")
            self.assertEqual(code, 0, out + err)

    def test_a_file_link_on_this_computer_with_the_switch_off(self):
        self.symlink(self.root / "more.py", self.target / "inner.py")
        with self.followed():
            self.assertEqual(self.scanned(), ["m.py", "more.py"])

    @unittest.skipUnless(WINDOWS, "a junction")
    def test_a_junction_on_this_computer_with_the_switch_off(self):
        self.link(self.root / "lib")
        with self.followed():
            self.assertEqual(self.scanned(), ["lib/inner.py", "m.py"])

    def test_a_symlink_to_a_folder_is_not_walked(self):
        self.symlink(self.root / "lib", self.target)
        self.assertEqual(self.scanned(), ["m.py"])

    def test_a_link_to_nothing(self):
        gone = self.tmp / "gone"
        gone.mkdir()
        self.link(self.root / "lib", gone)
        gone.rmdir()
        self.assertEqual(self.scanned(), ["m.py"])

    @unittest.skipUnless(WINDOWS, "a kind of link")
    def test_a_link_windows_cannot_follow(self):
        """It counts as a link to nothing; in the state folder it is refused like every link."""
        link = self.to_nothing(self.root / "lib")
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            with self.subTest(command=argv[0]), self.other_kind(link):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn(AWAY, out)
                self.assertNotIn("no full check", out)
        inside = self.to_nothing(self.root / ".doppel" / "more")
        with self.other_kind(inside):
            self.refused(".doppel/more", "is a link, and", "export", str(self.root))

    def test_a_link_back_to_the_project(self):
        """Its files are there once. On Windows such a link was walked again and again until the names got too long."""
        self.link(self.root / "again", self.root)
        self.assertEqual(self.scanned(), ["m.py"])

    def test_the_same_files_in_the_same_order(self):
        for rel in ("a b.py", "a-b.py", "a.py", "a/b.py", "a/b-c/d.py", "a/b c/d.py", "a.b/c.py", "A2.py", "Z.py",
                    "_x.py", "b/a/a.py", "b/a.py", "b1/a.py"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x = 1\n", encoding="utf-8")
        want = [p.relative_to(self.root).as_posix() for p in sorted(self.root.rglob("*")) if p.is_file()]
        self.assertEqual(len(want), 14)
        self.assertEqual(self.scanned(), want)


@unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
class NamedLinks(Links):
    """A link that is left out for a reason that is no failure of its own: export and check name it in one line, and
    the exit code is what it was without that line."""

    def named(self, link: Path, why: str, way) -> None:
        shown = link.relative_to(self.root).as_posix()
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            with self.subTest(command=argv[0]), way:
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                lines = [ln for ln in out.splitlines() if ln.startswith("links:")]
                self.assertEqual(len(lines), 1, out)
                self.assertIn(why, lines[0])
                self.assertTrue(lines[0].endswith(f": {shown}"), lines[0])

    def elsewhere(self):
        """Every link of the project says another place."""
        return mock.patch.object(places, "_link_text", return_value=looked_at.other_places("lib")[0])

    def test_on_the_ignore_list(self):
        self.config(ignore=["lib"])
        self.named(self.link(self.root / "lib"), "on the ignore list", self.elsewhere())

    def test_in_a_build_output_folder(self):
        (self.root / "made").mkdir()
        (self.root / "made" / "m.o").write_bytes(b"\x7fELF" + bytes(60))
        self.named(self.link(self.root / "made" / "lib"), "in a build output folder", self.elsewhere())

    def test_in_a_folder_with_a_twin_marker(self):
        """Such a folder is passed over, with a link or without one."""
        (self.root / "old").mkdir()
        (self.root / "old" / ".doppel-twin").write_text("{}\n", encoding="utf-8")
        self.named(self.link(self.root / "old" / "lib"), "old/.doppel-twin", self.elsewhere())

    def test_a_link_windows_cannot_follow(self):
        link = self.to_nothing(self.root / "lib")
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            with self.subTest(command=argv[0]), self.other_kind(link):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertRegex(out, r"(?m)^links: +1 not followed \(.*Windows cannot follow.*\): lib$")

    def test_many(self):
        """Not every name fits in the line: it says how many more there are."""
        self.config(ignore=["lib*"])
        for n in range(12):
            self.link(self.root / f"lib{n:02}")
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            with self.subTest(command=argv[0]), self.elsewhere():
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertRegex(out, r"(?m)^links: +12 not followed .*lib09 \(\+2 more\)$")

    def test_a_name_that_holds_a_line_separator(self):
        """A name cannot add a line of its own to what a command says."""
        self.link(self.root / "lib\u2028two")
        for ignore, code, export, check in (
                (["lib*"], 0, "): lib two", "): lib two"),
                ([], 1, f"not exported: lib two: {AWAY}", f"  lib two: {AWAY}")):
            self.config(ignore=ignore)
            for argv, want, text in ((("export", str(self.root)), 0, export),
                                     (("check", str(self.root), "--no-compile"), code, check)):
                with self.elsewhere():
                    got, out, err = self.run_cli(*argv)
                self.assertEqual(got, want, out + err)
                self.assertIn(text, out)
                self.assertNotIn("\u2028", out + err)
        self.assertEqual(places.one_line("a\r\nb\u2029c\x1b[2K\udcff"), "a  b c [2K\\udcff")


class OutsideTheProject(Links):
    """The one switch for links to places on this computer outside the project."""

    def test_the_switch_is_on(self):
        self.assertIs(places.LEAVE_OUT_LINKS_OUTSIDE, True)

    @unittest.skipUnless(WINDOWS, "elsewhere such a folder link was never walked")
    def test_what_the_commands_say(self):
        """The link is named and check does not pass; on the ignore list it is only named."""
        self.link(self.root / "lib")
        line = f"lib: {places.LINK_OUTSIDE}"
        code, out, err = self.run_cli("export", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"not exported: {line}", out)
        self.assertEqual(list(Project(self.root).vault.baseline), ["m.py"])
        code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"\n  {line}", out)
        self.config(ignore=["lib"])
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 0, out + err)
            self.assertRegex(out, r"(?m)^links: +1 not followed \(on the ignore list.*\): lib$")

    def test_the_switch(self):
        inside = self.root / "sub"
        inside.mkdir()
        (inside / "s.py").write_text("x = 1\n", encoding="utf-8")
        self.link(self.root / "lib")
        self.link(self.root / "same", inside)
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True, create=True):   # code before the switch too
            proj = Project(self.root)
            got = [f.rel for f in proj.scan()[0]]
        self.assertEqual(got, ["m.py", "same/s.py", "sub/s.py"] if WINDOWS else ["m.py", "sub/s.py"])
        self.assertEqual(proj.not_exported, [f"lib: {places.LINK_OUTSIDE}"])

    def test_the_switch_and_a_link_to_nothing(self):
        """It brings nothing in: it is named, and check can pass."""
        self.to_nothing(self.root / "lib")
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            with self.subTest(command=argv[0]), mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("not exported: lib", out)
                self.assertRegex(out, r"(?m)^links: +1 not followed \(a link to nothing\): lib$")

    def test_the_switch_and_a_place_that_does_not_answer(self):
        """It cannot be told whether something is there: it counts as outside."""
        link, real = self.to_nothing(self.root / "lib"), os.stat

        def closed(p, *more, **named):
            if not isinstance(p, int) and Path(os.fsdecode(p)) == link:
                raise PermissionError(13, "closed", str(p))
            return real(p, *more, **named)
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True), mock.patch.object(os, "stat", closed):
            proj = Project(self.root)
            proj.scan()
        self.assertEqual(proj.not_exported, [f"lib: {places.LINK_OUTSIDE}"])

    def test_the_switch_and_a_not_found_that_is_no_answer(self):
        """Windows also says "not found" for a computer or a share that does not answer: only its numbers 2 and 3 mean
        that nothing is there."""
        link, real = self.to_nothing(self.root / "lib"), os.stat
        for number in (53, 67):
            class NoAnswer(FileNotFoundError):
                winerror = number

            def silent(p, *more, **named):
                if not isinstance(p, int) and Path(os.fsdecode(p)) == link:
                    raise NoAnswer(2, "not found", str(p))
                return real(p, *more, **named)
            with self.subTest(number=number), mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True), \
                    mock.patch.object(os, "stat", silent):
                proj = Project(self.root)
                proj.scan()
                self.assertEqual(proj.not_exported, [f"lib: {places.LINK_OUTSIDE}"])

    FILE_LINK = r"(?m)^links: +1 not followed \(to a file outside the project that export does not take by its name\): "

    @staticmethod
    def plays(kind: str):
        """Not every Windows user may make a link to a file: a folder link plays one, and this is what it leads to."""
        return mock.patch.object(places, "outside_file", return_value=kind, create=True)

    def passes(self, shown: str) -> None:
        for argv in (("export", str(self.root)), ("check", str(self.root), "--no-compile")):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("not exported: ", out)
            self.assertRegex(out, self.FILE_LINK + shown + "$")

    def fails(self, shown: str) -> None:
        code, out, err = self.run_cli("export", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"not exported: {shown}: {places.LINK_OUTSIDE}", out)
        code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"\n  {shown}: {places.LINK_OUTSIDE}", out)

    def test_a_program_of_an_environment(self):
        """Export would not take it without the link either: it is named, and check can pass."""
        self.link(self.root / ".venv" / "bin" / "python")
        with self.plays("program"):
            self.passes(r"\.venv/bin/python")

    def test_a_code_file_out_of_the_project(self):
        """Export would take it by its name: check does not pass."""
        for name in ("more.py", "more.c"):
            link = self.link(self.root / name)
            with self.subTest(name=name), self.plays("file"):
                self.fails(name)
            remove_link(link)

    def test_a_data_file_out_of_the_project(self):
        """It counts when the settings hand data files over, and for "build" when a build file names it."""
        self.link(self.root / "table.dat")
        line = [f"table.dat: {places.LINK_OUTSIDE}"]
        for kind, data, makefile, want in (("file", "none", "table.dat", []), ("file", "copy", "", line),
                                           ("program", "copy", "", []), ("file", "build", "other.dat", []),
                                           ("file", "build", "table.dat", line)):
            self.config(data_files=data)
            (self.root / "Makefile").write_text(f"all:\n\tcat {makefile}\n", encoding="utf-8")
            with self.subTest(kind=kind, data=data, makefile=makefile), self.plays(kind):
                proj = Project(self.root)
                proj.scan()
                self.assertEqual(proj.not_exported, want)

    @unittest.skipUnless(WINDOWS, "elsewhere such a folder link was never walked")
    def test_a_folder_out_of_the_project(self):
        """Also one that a tool made: a package linked in from a neighbour folder."""
        for name in ("node_modules", "packages/neighbour"):
            link = self.link(self.root / name)
            with self.subTest(name=name):
                self.fails(name)
            remove_link(link)

    def test_real_links_to_files(self):
        far = self.target / "python3"
        far.write_bytes(b"\x7fELF" + bytes(60))
        far.chmod(0o755)
        (self.root / ".venv" / "bin").mkdir(parents=True)
        self.symlink(self.root / ".venv" / "bin" / "python", far)
        self.passes(r"\.venv/bin/python")
        self.symlink(self.root / "more.py", self.target / "inner.py")
        self.fails("more.py")

    @unittest.skipUnless(WINDOWS, "a disk in a folder")
    def test_the_switch_and_a_disk_in_a_folder(self):
        """What such an entry says is replaced: it names a disk without a letter."""
        link = self.link(self.root / "lib")
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True), \
                self.says(link, "\\\\?\\Volume{00000000-0000-0000-0000-000000000000}\\"):
            proj = Project(self.root)
            proj.scan()
        self.assertEqual(proj.not_exported, [f"lib: {places.LINK_OUTSIDE}"])

    @unittest.skipUnless(WINDOWS, "a drive made for a folder, a short name")
    def test_the_switch_and_another_name_of_the_project_folder(self):
        inside = self.root / "sub"
        inside.mkdir()
        same, away = self.link(self.root / "same", inside), self.link(self.root / "lib")
        other, real = Path("Q:\\other name"), os.path.realpath
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True), \
                mock.patch.object(places.os.path, "realpath", side_effect=lambda p, **more: str(self.root)
                                  if Path(p) == other else real(p, **more)):
            self.assertEqual(places._link_in_project(same, other), (inside, ""))
            self.assertEqual(places._link_in_project(away, other), (None, places.LINK_OUTSIDE))

    @unittest.skipUnless(WINDOWS, "a kind of link")
    def test_the_switch_and_a_link_windows_cannot_follow(self):
        link = self.to_nothing(self.root / "lib")
        for on in (True, False):
            with self.subTest(on=on), mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", on), self.other_kind(link):
                code, out, err = self.run_cli("export", str(self.root))
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("not exported: lib", out)
                self.assertRegex(out, r"(?m)^links: +1 not followed \(a link that Windows cannot follow\): lib$")


if __name__ == "__main__":
    unittest.main()
