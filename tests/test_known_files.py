"""Files the vault knows, when a link stands in their place later: they are judged like the entries of a scan before
anything opens them. ``check`` names them and does not count them as checked; ``import`` names them and writes nothing.

Each test runs for a link to a place outside the project with the switch on, and on Windows also for a link to another
place (what the link says is replaced). ``watch`` shows that nothing below the link was opened. Fixtures are invented.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_scan_entries import INNER, WINDOWS, Links  # noqa: E402
from tests.test_state_folder import remove_link  # noqa: E402
from doppelcode import cli, places  # noqa: E402
from doppelcode.project import Project, _has_files  # noqa: E402
from doppelcode.prompt import PromptTranslator  # noqa: E402
from doppelcode.workset import SetTranslator  # noqa: E402


class KnownFiles(Links):
    def setUp(self):
        super().setUp()
        self.lib = self.root / "lib"
        self.lib.mkdir()
        (self.lib / "inner.py").write_text(INNER, encoding="utf-8")
        Project(self.root).export()
        self.twin = Project(self.root).twin
        self.edited = self.twin_file("lib/inner.py")

    def twin_file(self, rel: str) -> Path:
        vault = json.loads((self.root / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        return self.twin / vault["baseline"][rel]["twin"]

    @staticmethod
    def add_line(path: Path) -> None:
        with open(path, "ab") as f:
            f.write(b"\n\nADDED = 1\n")

    def swap(self) -> Path:
        """The folder is taken away and a link to another folder with the same file stands there."""
        (self.lib / "inner.py").unlink()
        self.lib.rmdir()
        return self.link(self.lib)

    def ways(self, link: Path) -> list[tuple[str, object]]:
        found = [("outside", mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True))]
        if WINDOWS:
            found.append(("elsewhere", self.says(link, looked_at.other_places("lib")[0])))
        return found

    def run_closed(self, below: Path, *argv: str) -> tuple[int, str, str]:
        """Runs a command; fails when something below the link was opened."""
        out, err = looked_at.Said(), looked_at.Said()
        with looked_at.watch(str(below)) as seen, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except looked_at.LookedUp:
                code = None
        self.assertEqual(seen, [], "a file behind the link was opened")
        self.assertNotIn("Traceback", err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def untouched(self) -> None:
        self.assertEqual((self.target / "inner.py").read_text(encoding="utf-8"), INNER)
        self.assertEqual([p.name for p in self.target.iterdir()], ["inner.py"])

    def test_check(self):
        for label, way in self.ways(self.swap()):
            with self.subTest(label), way:
                code, out, err = self.run_closed(self.lib / "inner.py", "check", str(self.root))
                self.assertEqual(code, 1, out + err)
                self.assertIn("NOT CHECKED lib/inner.py: a link to a place", out)
                self.assertIn("python:      1 file(s) compared", out)
                self.assertIn("this is no full check", out)
                self.assertIn("\n  lib/inner.py: a link to a place", out)
                code, out, err = self.run_closed(self.lib / "inner.py", "check", str(self.root), "--no-compile")
                self.assertEqual(code, 1, out + err)
                self.assertIn("\n  lib/inner.py: a link to a place", out)

    def test_import(self):
        self.add_line(self.edited)
        (self.edited.parent / "added.py").write_text("ADDED = 1\n", encoding="utf-8")
        link = self.swap()
        for label, way in self.ways(link):
            for more in ([], ["--dry-run"], ["--preview", str(self.tmp / f"shown-{label}")],
                         ["--to", str(self.tmp / f"review-{label}")]):
                with self.subTest(label, more=more), way:
                    code, out, err = self.run_closed(self.lib / "inner.py", "import", str(self.root), *more)
                    self.assertEqual(code, 1, out + err)
                    self.assertRegex(out, r"NOT IMPORTED +lib/inner\.py  \(a link to a place")
                    self.assertRegex(out, r"NOT IMPORTED +lib/added\.py  \(a link to a place")
                    self.untouched()

    def test_import_of_a_deletion(self):
        self.edited.unlink()
        for label, way in self.ways(self.swap()):
            with self.subTest(label), way:
                code, out, err = self.run_closed(self.lib / "inner.py", "import", str(self.root), "--apply-deletes")
                self.assertEqual(code, 1, out + err)
                self.assertRegex(out, r"NOT IMPORTED +lib/inner\.py  \(a link to a place")
                self.untouched()

    def test_import_of_a_preview_made_before(self):
        self.add_line(self.edited)
        shown = self.tmp / "shown"
        code, out, err = self.run_cli("import", str(self.root), "--preview", str(shown))
        self.assertEqual(code, 0, out + err)
        for label, way in self.ways(self.swap()):
            with self.subTest(label), way:
                code, out, err = self.run_closed(self.lib / "inner.py", "import", str(self.root), "--from-preview",
                                                 str(shown))
                self.assertEqual(code, 2, out + err)
                self.assertIn("lib/inner.py: a link to a place", err)
                self.untouched()

    def test_import_into_a_file_link(self):
        """The file itself is a link, or the file next to it that a conflict would be written to."""
        self.add_line(self.twin_file("m.py"))
        own = self.root / "m.py"
        for name in ("m.py.doppel-incoming", "m.py.doppel-merge", "m.py"):
            link = self.root / name
            if link == own:
                own.unlink()
            self.symlink(link, self.target / "inner.py")
            for label, way in self.ways(link):
                with self.subTest(label, name=name), way:
                    code, out, err = self.run_cli("import", str(self.root))
                    self.assertEqual(code, 1, out + err)
                    self.assertRegex(out, r"NOT IMPORTED +m\.py  \(a link to a place")
                    self.untouched()
            if link != own:
                os.unlink(link)

    def test_withhold_add(self):
        """The name comes from the user, the link from the project."""
        settings = self.root / ".doppel" / "config.json"

        def kept() -> bytes | None:
            return settings.read_bytes() if settings.is_file() else None
        before = kept()
        for label, way in self.ways(self.swap()):
            for name in ("lib/inner.py::settle", "lib/inner.py", "lib/"):
                with self.subTest(label, name=name), way:
                    code, out, err = self.run_closed(self.lib / "inner.py", "withhold", "add", str(self.root), name)
                    self.assertEqual(code, 2, out + err)
                    self.assertIn("a link to a place", err)
                    self.assertEqual(kept(), before)
        with self.followed():                                   # the switch off
            code, out, err = self.run_cli("withhold", "add", str(self.root), "lib/inner.py::settle", "lib/")
        self.assertEqual(code, 0, out + err)

    SEEN = (r"(?m)^seen: +1 file\(s\) behind a link that is left out were already in the twin, so the AI may have seen "
            r"their content: lib/inner\.py$")

    def test_a_known_file_behind_a_link_to_nothing(self):
        """The link alone is no failure. The twin still has the file: it is named until the next export takes it out."""
        (self.lib / "inner.py").unlink()
        self.lib.rmdir()
        self.to_nothing(self.lib)
        here, root = self.lib / "inner.py", str(self.root)
        code, out, err = self.run_closed(here, "check", root)
        self.assertIn("NOT CHECKED lib/inner.py: a link to nothing", out, err)
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, self.SEEN)
        self.add_line(self.edited)
        code, out, err = self.run_closed(here, "import", root)
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"NOT IMPORTED +lib/inner\.py  \(a link to nothing")
        self.assertFalse((self.tmp / "gone_lib").exists())
        for argv in (("import", root, "--discard"), ("export", root), ("check", root, "--no-compile")):
            code, out, err = self.run_closed(here, *argv)
            self.assertEqual(code, 0, out + err)
        self.assertNotRegex(out, r"(?m)^seen:")

    def test_a_data_file_in_the_twin_is_named_too(self):
        """The vault has it by its twin name only."""
        self.config(data_files="copy")
        (self.lib / "__init__.py").write_bytes(b"")
        (self.lib / "table.msgpack").write_bytes(b"\x81\xa1a\x01")
        Project(self.root).export()
        self.assertEqual(len(list(self.twin.rglob("*.msgpack"))), 1)
        (self.lib / "__init__.py").unlink()
        (self.lib / "table.msgpack").unlink()
        self.swap()
        code, out, err = self.run_closed(self.lib / "inner.py", "check", str(self.root), "--no-compile")
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"(?m)^seen: .*lib/table\.msgpack")

    def test_a_twin_that_holds_such_a_file(self):
        """An older version exported it: nothing goes back through the link, and the next export takes it away."""
        shown = f"lib/inner.py: {places.LINK_OUTSIDE}"
        self.swap()
        code, out, err = self.run_closed(self.lib / "inner.py", "check", str(self.root))
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"\n  {shown}", out)
        self.assertRegex(out, self.SEEN)
        code, out, err = self.run_closed(self.lib / "inner.py", "export", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, self.SEEN)
        self.assertIn(f"not exported: lib: {places.LINK_OUTSIDE}", out)
        self.assertIn("removed from twin: lib/inner.py", out)
        self.assertFalse(self.edited.exists())
        self.untouched()

    def test_a_twin_that_holds_such_a_file_with_a_change(self):
        """The change cannot be imported, and export does not drop it by itself."""
        self.add_line(self.edited)
        self.swap()
        code, out, err = self.run_closed(self.lib / "inner.py", "export", str(self.root))
        self.assertEqual(code, 2, out + err)
        self.assertIn("were not imported yet", err)
        self.assertRegex(err, self.SEEN)
        code, out, err = self.run_closed(self.lib / "inner.py", "import", str(self.root))
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"NOT IMPORTED +lib/inner\.py  \(a link to a place outside the project")
        self.assertIn(b"ADDED = 1", self.edited.read_bytes())
        for argv in (("import", str(self.root), "--discard"), ("export", str(self.root))):
            code, out, err = self.run_closed(self.lib / "inner.py", *argv)
            self.assertEqual(code, 0, out + err)
        self.assertFalse(self.edited.exists())
        self.untouched()

    @unittest.skipUnless(WINDOWS, "a kind of link")
    def test_a_link_windows_cannot_follow(self):
        self.add_line(self.edited)
        (self.lib / "inner.py").unlink()
        self.lib.rmdir()
        link = self.to_nothing(self.lib)
        with self.other_kind(link):
            code, out, err = self.run_closed(self.lib / "inner.py", "check", str(self.root))
            self.assertIn("NOT CHECKED lib/inner.py: a link that Windows cannot follow", out, err)
            code, out, err = self.run_closed(self.lib / "inner.py", "import", str(self.root))
            self.assertEqual(code, 1, out + err)
            self.assertRegex(out, r"NOT IMPORTED +lib/inner\.py  \(a link that Windows cannot follow")

    def test_a_link_inside_the_project_is_written_as_before(self):
        self.add_line(self.edited)
        (self.lib / "inner.py").unlink()
        self.lib.rmdir()
        inside = self.root / "real"
        inside.mkdir()
        (inside / "inner.py").write_text(INNER, encoding="utf-8")
        self.link(self.lib, inside)
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", True):
            code, out, err = self.run_cli("import", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertIn("ADDED = 1", (inside / "inner.py").read_text(encoding="utf-8"))


@unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
class LinkInTheTwin(Links):
    """The AI works in the twin. With a link to another place in it no command opens anything of the twin: it stops
    and names the link. Links on this computer: test_security.py."""

    def setUp(self):
        super().setUp()
        (self.root / "lib").mkdir()
        (self.root / "lib" / "inner.py").write_text(INNER, encoding="utf-8")
        Project(self.root).export()
        self.twin = Project(self.root).twin
        baseline = json.loads((self.root / ".doppel" / "vault.json").read_text(encoding="utf-8"))["baseline"]
        self.inner = self.twin / baseline["lib/inner.py"]["twin"]

    def stops(self, link: Path, *argv: str) -> None:
        shown = link.relative_to(self.twin).as_posix()
        with self.subTest(argv=argv), self.says(link, looked_at.other_places("lib")[0]):
            out, err = looked_at.Said(), looked_at.Said()
            with looked_at.watch(str(link / "inner.py")) as seen, contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    code = cli.main([argv[0], str(self.root), *argv[1:]])
                except looked_at.LookedUp:
                    code = None
            self.assertEqual(seen, [], "a file behind the link was opened")
            self.assertEqual(code, 2, out.getvalue() + err.getvalue())
            self.assertIn("holds a link to a place that is not on this computer", err.getvalue())
            self.assertIn(shown, err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual((self.target / "inner.py").read_text(encoding="utf-8"), INNER)
        self.assertEqual((self.root / "lib" / "inner.py").read_text(encoding="utf-8"), INNER)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [".doppel", "lib", "m.py"])

    def test_every_command_that_opens_the_twin(self):
        shown = self.tmp / "shown"
        with open(self.inner, "ab") as f:
            f.write(b"\n\nADDED = 1\n")
        code, out, err = self.run_cli("import", str(self.root), "--preview", str(shown))
        self.assertEqual(code, 0, out + err)
        link = self.link(self.twin / "more")
        for argv in (("check",), ("check", "--no-compile"), ("import",), ("import", "--dry-run"),
                     ("import", "--from-preview", str(shown)), ("import", "--discard"), ("export",),
                     ("export", "--force")):
            self.stops(link, *argv)

    def test_a_link_windows_cannot_follow(self):
        """It counts as a link to nothing: it is not opened, import names it, and no command stops for it."""
        link = self.to_nothing(self.twin / "more" / "tool")
        root = str(self.root)
        for argv in (("check", root, "--no-compile"), ("import", root, "--dry-run"), ("import", root, "--discard"),
                     ("import", root), ("export", root)):
            with self.subTest(argv=argv[::2]), self.other_kind(link):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                if argv[0] == "import":
                    self.assertRegex(out, r"IGNORED \(link\) +more/tool ")
        folder = self.inner.parent
        self.inner.unlink()
        folder.rmdir()
        self.to_nothing(folder)
        with self.other_kind(folder):
            code, out, err = self.run_cli("export", root, "--force")
        self.assertEqual(code, 2, out + err)
        self.assertIn("refusing to write", err)

    def test_a_link_further_down(self):
        self.stops(self.link(self.inner.parent / "more"), "check", "--no-compile")

    def test_a_link_behind_a_link(self):
        """The first link leads to a folder on this computer, the link in that folder does not."""
        behind = self.tmp / "behind"
        behind.mkdir()
        self.link(behind / "more")
        self.link(self.twin / "first", behind)
        real = places._link_text
        away = looked_at.other_places("lib")[0]
        with mock.patch.object(places, "_link_text",
                               side_effect=lambda p: away if Path(p).name == "more" else real(p)):
            code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 2, out + err)
        self.assertIn("first/more", err)

    def test_the_place_of_a_known_file(self):
        """Not taken for a deleted file: the file of the project stays."""
        folder = self.inner.parent
        self.inner.unlink()
        folder.rmdir()
        link = self.link(folder)
        for argv in (("import", "--apply-deletes"), ("import", "--discard"), ("export", "--force"), ("check",)):
            self.stops(link, *argv)

    def test_the_place_of_the_marker(self):
        marker = self.twin / ".doppel-twin"
        marker.unlink()
        link = self.symlink(marker, self.target / "inner.py")
        for argv in (("import",), ("import", "--discard"), ("export", "--force")):
            self.stops(link, *argv)

    def test_the_next_twin_folder(self):
        """The folder the next export writes to, when the user names another one."""
        other = self.tmp / "other"
        link = self.link(other / "more")
        with self.says(link, looked_at.other_places("lib")[0]):
            code, out, err = self.run_cli("export", str(self.root), "--out", str(other), "--force")
        self.assertEqual(code, 2, out + err)
        self.assertIn("more", err)
        self.assertEqual([p.name for p in other.iterdir()], ["more"])

    def test_translate_for_a_set_reads_nothing_of_that_twin(self):
        members = SetTranslator([(1, Project(self.root))])
        folder = self.inner.parent
        self.inner.unlink()
        folder.rmdir()
        link = self.link(folder)
        with self.says(link, looked_at.other_places("lib")[0]), looked_at.watch(str(self.inner)) as seen:
            try:
                words = members._twin_words(members.members[0])
            except looked_at.LookedUp:
                words = None
        self.assertEqual(seen, [], "a file behind the link was opened")
        self.assertEqual(words, set())


class LinkInThePlaceOfAFile(Links):
    """A link on this computer, or to nothing, where the twin had a file. The file does not count as deleted, and the
    link is named."""

    def setUp(self):
        super().setUp()
        self.own = self.root / "lib" / "inner.py"
        self.own.parent.mkdir()
        self.own.write_text(INNER, encoding="utf-8")
        Project(self.root).export()
        self.twin = Project(self.root).twin
        baseline = json.loads((self.root / ".doppel" / "vault.json").read_text(encoding="utf-8"))["baseline"]
        self.known = baseline["lib/inner.py"]["twin"]
        self.inner = self.twin / self.known

    def links(self):
        """The folder of the file becomes a link, one kind after the other; each time the project is as it was."""
        folder, kept = self.inner.parent, self.tmp / "kept"
        shutil.copytree(self.root, kept)
        self.inner.unlink()
        folder.rmdir()
        for label in ("a folder", "nothing", "another kind"):
            if label == "another kind" and not WINDOWS:
                continue
            shutil.copytree(kept, self.root, dirs_exist_ok=True)
            link = self.link(folder) if label == "a folder" else self.to_nothing(folder)
            yield label, self.other_kind(link) if label == "another kind" else contextlib.nullcontext()
            remove_link(link)

    def named(self, out: str) -> None:
        self.assertIn(f"{'IGNORED (link)':16} {self.inner.parent.relative_to(self.twin).as_posix()}  (", out)

    def test_import_with_deletions(self):
        for label, way in self.links():
            with self.subTest(link=label), way:
                code, out, err = self.run_cli("import", str(self.root), "--apply-deletes")
                self.assertTrue(self.own.is_file(), out + err)
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("deleted in twin", out)
                self.named(out)

    def test_discard(self):
        for label, way in self.links():
            with self.subTest(link=label), way:
                code, out, err = self.run_cli("import", str(self.root), "--discard")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("as DoppelCode wrote it", out)
                self.named(out)

    def test_export_names_the_link(self):
        for label, way in self.links():
            with self.subTest(link=label), way:
                code, out, err = self.run_cli("export", str(self.root))
                self.assertEqual(code, 2, out + err)
                self.assertRegex(err, rf"link +{re.escape(self.known)}")
                self.assertNotRegex(err, rf"deleted +{re.escape(self.known)}")

    def test_the_link_is_named_and_not_what_lies_behind_it(self):
        """The same on every Python version: some of them list the files behind a folder link too."""
        self.link(self.twin / "more")
        self.assertEqual(Project(self.root).import_changes(dry_run=True).unsafe, ["more"])

    def test_a_deleted_file_next_to_a_link_still_counts(self):
        self.link(self.twin / "more")
        self.inner.unlink()
        code, out, err = self.run_cli("import", str(self.root), "--apply-deletes")
        self.assertEqual(code, 0, out + err)
        self.assertIn("deleted in twin", out)
        self.assertFalse(self.own.exists())


class FolderThatIsNoTwin(Links):
    """The vault can name any folder, also a very large one. It is walked only when it holds a marker or was confirmed
    on this computer."""

    def setUp(self):
        super().setUp()
        Project(self.root).export()
        self.twin = Project(self.root).twin
        self.other = self.tmp / "other"
        self.other.mkdir()
        (self.other / "keep.txt").write_text("not a twin\n", encoding="utf-8")

    def names(self, folder: Path) -> None:
        file = self.root / ".doppel" / "vault.json"
        vault = json.loads(file.read_text(encoding="utf-8"))
        file.write_text(json.dumps({**vault, "twin": str(folder)}), encoding="utf-8")

    def walked(self, *argv: str) -> tuple[bool, int, str]:
        """Whether the other folder was walked, the exit code and what was said."""
        real, seen = places.project_files, []

        def files(folder, *more, **named):
            seen.append(Path(folder))
            return real(folder, *more, **named)
        with mock.patch.object(places, "project_files", files):
            code, out, err = self.run_cli(argv[0], str(self.root), *argv[1:])
        return self.other in seen, code, out + err

    def test_it_is_not_walked(self):
        shown = self.tmp / "shown"
        vault = json.loads((self.root / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        KnownFiles.add_line(self.twin / vault["baseline"]["m.py"]["twin"])
        code, out, err = self.run_cli("import", str(self.root), "--preview", str(shown))
        self.assertEqual(code, 0, out + err)
        self.names(self.other)
        for argv in (("check", "--no-compile"), ("import",), ("import", "--dry-run"), ("import", "--discard"),
                     ("import", "--from-preview", str(shown)), ("export",), ("export", "--out", str(self.tmp / "new"))):
            with self.subTest(argv=argv):
                walked, code, said = self.walked(*argv)
                self.assertFalse(walked)
                self.assertEqual(code, 2, said)
                self.assertIn("doppel trust", said)
        self.assertEqual([p.name for p in self.other.iterdir()], ["keep.txt"])
        walked, code, said = self.walked("export", "--out", str(self.tmp / "new"), "--force")
        self.assertFalse(walked)
        self.assertEqual(code, 0, said)

    def test_the_message_does_not_simply_ask_for_a_confirmation(self):
        """The project can come from someone else, who chose the folder."""
        self.names(self.other)
        for argv in (("check", "--no-compile"), ("import",), ("export", "--out", str(self.tmp / "new"))):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(argv[0], str(self.root), *argv[1:])
                self.assertEqual(code, 2, out + err)
                at = [err.find(part) for part in (str(self.other), "does not open it", "from someone else",
                                                  "vault.json", "Only if the project is your own", "doppel trust")]
                self.assertEqual(at, sorted(at), err)
                self.assertNotIn(-1, at, err)
        code, out, err = self.run_cli("export", str(self.root))
        self.assertEqual(code, 2, out + err)
        self.assertIn("from someone else", err)

    def test_translate_for_a_set_does_not_walk_it(self):
        self.names(self.other)
        members = SetTranslator([(1, Project(self.root))])
        with mock.patch.object(places, "project_files", side_effect=AssertionError("walked")) as walk:
            self.assertEqual(members._twin_words(members.members[0]), set())
        walk.assert_not_called()

    def test_check_takes_a_marker_of_another_project(self):
        """The project was moved: its twin has the marker of the old place."""
        marker = self.twin / ".doppel-twin"
        marker.write_text(json.dumps({"doppelcode": "twin", "id": "0123456789ab"}), encoding="utf-8")
        (self.tmp / "home" / "trust.json").unlink(missing_ok=True)
        code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 0, out + err)

    def test_a_twin_without_a_marker_is_confirmed_once(self):
        (self.twin / ".doppel-twin").unlink()
        (self.tmp / "home" / "trust.json").unlink(missing_ok=True)
        code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 2, out + err)
        self.assertIn("doppel trust", err)
        code, out, err = self.run_cli("trust", str(self.root))
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_cli("check", str(self.root), "--no-compile")
        self.assertEqual(code, 0, out + err)

    def test_whether_a_folder_holds_files(self):
        folder, empty = self.tmp / "next", self.tmp / "empty"
        empty.mkdir()
        self.assertFalse(_has_files(folder))
        (folder / "a" / "b").mkdir(parents=True)
        self.assertFalse(_has_files(folder))
        link = self.link(folder / "a" / "more", empty)
        self.assertTrue(_has_files(folder), "nothing looks behind a link: it counts as a file")
        remove_link(link)
        (folder / "a" / "b" / "deep.txt").write_text("x\n", encoding="utf-8")
        self.assertTrue(_has_files(folder))


class NamesInAText(Links):
    """A name in a text for ``translate`` is judged before anything looks whether the project has such a file."""

    def setUp(self):
        super().setUp()
        Project(self.root).export()
        (self.target / "part.py").write_text(INNER, encoding="utf-8")

    def translated(self, text: str, closed: str):
        """The answer; fails when a name that holds ``closed`` was looked up."""
        with looked_at.watch(closed) as seen:
            try:
                res = PromptTranslator(Project(self.root)).to_twin(text)
            except looked_at.LookedUp:
                res = None
        self.assertEqual(seen, [], "a name of the text was looked up")
        self.assertIsNotNone(res)
        self.assertNotIn("soften", res.text)                    # the rest of the text is translated
        return res

    def missing(self, res) -> list[str]:
        return [w.text for w in res.warnings if "the twin does not have" in w.detail]

    @unittest.skipUnless(WINDOWS, "what a link says tells the computer on Windows only")
    def test_a_name_below_a_link_to_another_place(self):
        link = self.link(self.root / "extra")
        for said in looked_at.other_places("lib"):
            for name in ("extra/part.py", "extra\\part.py", "./extra/part.py", "no/../extra/part.py"):
                with self.subTest(said=said, name=name), self.says(link, said):
                    res = self.translated(f"Compare {name} with soften(4)", "extra/part.py")
                    self.assertIn(name, res.text)
                    self.assertEqual(res.leaks, [], res.warnings)

    def test_a_name_of_another_place(self):
        """A full name in a text was never looked up. This keeps it so; it is green before the change too."""
        for name in looked_at.other_places("inc/part.h"):
            with self.subTest(name=name):
                res = self.translated(f"Compare {name} with soften(4)", self.name)
                self.assertIn(name, res.text)
                self.assertEqual(self.missing(res), [])

    def test_a_file_the_twin_does_not_have_is_named_as_before(self):
        self.link(self.root / "extra")
        (self.root / "own.log").write_text("x\n", encoding="utf-8")
        for name in ("own.log", "extra/part.py", *(["no/../own.log"] if WINDOWS else [])):
            with self.subTest(name=name), self.followed():
                res = self.translated(f"Compare {name} with soften(4)", self.name)
                self.assertEqual(self.missing(res), [name])
        res = self.translated("Compare own.log and extra/part.py with soften(4)", self.name)
        self.assertEqual(self.missing(res), ["own.log"])        # below a link that is left out: nothing is looked up


if __name__ == "__main__":
    unittest.main()
