"""``import --to DIR`` writes files with the real names, so DIR must never be a place in a twin: the AI reads there.

Refused with exit code 2 before anything is written, in every spelling of the folder: through a link or a junction,
with "..", in other upper and lower case, as a Windows short name. That holds for this project's twin, the twin of any
other project and the folder the next export writes to, and for a file in DIR that is a hard link to a file of the
twin. A folder that holds this project's twin is refused too, as ``--preview`` does: from its own folder the AI often
reads the one above. A folder outside every twin works as before.

``import --preview DIR`` writes real names too and has the same check. Both write a new file and put it in place, so a
link that is there already is never written through.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import doppel_home, in_time  # noqa: E402,F401  (the run's temporary per-user folder)

from doppelcode.project import PREVIEW_MANIFEST, DoppelError, Project  # noqa: E402

NAME = b"falcon_read"


def make_link(link: Path, target: Path) -> bool:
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


def short_name(path: Path) -> str:
    """The Windows short name (8.3) of an existing folder; the path itself where there is none."""
    import ctypes
    buffer = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 1024)
    return buffer.value if n else str(path)


class ImportToTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_import_to_")).resolve()
        self.links: list[Path] = []
        self.orig, self.twin = self.tmp / "proj", self.tmp / "the_twin_folder"
        (self.orig / "src").mkdir(parents=True)
        (self.orig / "src" / "main.c").write_text("int falcon_read(void)\n{\n    return 0;\n}\n", encoding="utf-8")
        Project(self.orig, self.twin).export()
        copy = next(self.twin.rglob("*.c"))
        copy.write_text(copy.read_text(encoding="utf-8").replace("return 0", "return 1"), encoding="utf-8")
        self.before = self.state()

    def tearDown(self):
        for link in self.links:                 # links first, so rmtree never walks through them
            os.rmdir(link) if sys.platform == "win32" else link.unlink()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def state(self) -> dict[str, bytes | None]:
        """The twin and the project's state folder: every folder (None) and every file."""
        return {p.relative_to(self.tmp).as_posix(): p.read_bytes() if p.is_file() else None
                for top in (self.twin, self.orig) for p in top.rglob("*")}

    def link(self, link: Path, target: Path) -> Path:
        if not make_link(link, target):
            self.skipTest("cannot create a junction / symlink here")
        self.links.append(link)
        return link

    def hard_link(self, link: Path, target: Path) -> None:
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(target, link)
        except OSError:
            self.skipTest("cannot create a hard link here")

    def other_twin(self, folder: str = "its_copy") -> Path:
        """The twin of another project."""
        other, twin = self.tmp / "other_project", self.tmp / folder
        other.mkdir()
        (other / "app.c").write_text("int heron_send(void)\n{\n    return 0;\n}\n", encoding="utf-8")
        Project(other, twin).export()
        return twin

    def refused(self, to: Path | str, **options) -> None:
        with self.assertRaises(DoppelError, msg=str(to)) as cm:
            Project(self.orig).import_changes(to=Path(to), **options)
        self.assertIn("twin", str(cm.exception))
        self.assertIn("real names", str(cm.exception))
        self.assertEqual(self.state(), self.before, str(to))

    def test_the_twin_and_folders_in_it_are_refused(self):
        for to in (self.twin, self.twin / "review", self.twin / "src", self.twin / "a" / "b"):
            self.refused(to)
        self.refused(self.twin / "review", dry_run=True)

    def test_the_command_says_so_with_exit_code_2(self):
        got = in_time.command("import", self.orig, "--to", self.twin / "review")
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 2, got[1])
        self.assertIn("--to", got[1])
        self.assertEqual(self.state(), self.before)

    def test_a_way_with_dots_is_refused(self):
        self.refused(os.path.join(self.orig, "..", self.twin.name, "review"))
        self.refused(os.path.join(self.tmp, "not_there", "..", self.twin.name, "review"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_other_case_is_refused(self):
        self.refused(str(self.twin).upper())
        self.refused(str(self.twin / "review").swapcase())

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_a_short_name_is_refused(self):
        short = short_name(self.twin)
        if os.path.basename(short).lower() == self.twin.name:
            self.skipTest("this drive has no short names")
        self.refused(short)
        self.refused(os.path.join(short, "review"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_the_long_path_prefix_is_refused(self):
        self.refused("\\\\?\\" + str(self.twin / "review"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_a_dot_or_a_space_at_the_end_is_refused(self):
        for end in (".", " ", "..."):               # Windows drops them: it is the same folder
            self.refused(str(self.twin) + end)
            self.refused(os.path.join(str(self.twin) + end, "review"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_the_device_form_is_refused(self):
        self.refused("\\\\.\\" + str(self.twin / "review"))

    @unittest.skipUnless(sys.platform == "win32", "Windows file names")
    def test_the_share_form_is_refused(self):
        """The computer's own share of the drive. Nothing leaves the computer; most users may not open it."""
        drive, rest = os.path.splitdrive(self.twin)
        share = f"\\\\localhost\\{drive[0]}${rest}"
        if len(drive) != 2 or not os.path.isdir(share):
            self.skipTest("the share of this drive cannot be opened here")
        self.refused(share)
        self.refused(os.path.join(share, "review"))

    def test_the_twin_of_another_project_is_refused(self):
        twin = self.other_twin()
        before = {p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}
        for to in (twin, twin / "review", twin / "a" / "b"):
            self.refused(to)
        self.refused(self.link(self.tmp / "elsewhere", twin) / "review")
        review = self.tmp / "review"
        review.mkdir()
        self.link(review / "src", twin)                  # one file would land there
        self.refused(review)
        self.assertEqual({p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}, before)

    def test_a_parent_of_another_twin_works_when_no_file_reaches_it(self):
        twin = self.other_twin("shelf/its_copy")
        before = {p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}
        Project(self.orig).import_changes(to=twin.parent)
        self.assertIn(NAME, (twin.parent / "src" / "main.c").read_bytes())
        self.assertEqual({p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}, before)

    def test_the_folder_of_the_next_export_is_refused(self):
        config = self.orig / ".doppel" / "config.json"
        settings = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
        target = self.tmp / "later"
        config.write_text(json.dumps({**settings, "twin_dir": str(target)}), encoding="utf-8")
        self.before = self.state()
        self.refused(target)                             # it does not exist yet
        target.mkdir()
        self.refused(target / "review")

    def test_a_hard_link_to_a_file_of_the_twin_is_refused(self):
        (self.twin / "a_extra.c").write_text("int added(void)\n{\n    return 2;\n}\n", encoding="utf-8")
        self.before = self.state()
        copy = next(p for p in self.twin.rglob("*.c") if p.name != "a_extra.c")
        review = self.tmp / "review"
        self.hard_link(review / "src" / "main.c", copy)
        self.refused(review)
        self.assertFalse((review / "a_extra.c").exists())        # nothing else is written either

    def test_a_hard_link_to_another_file_works(self):
        """Backup and sync tools link files of two folders: such a target is no reason to refuse. The import writes a
        new file there; the other name keeps the old text (it can be in a twin that nobody knows of)."""
        review, kept = self.tmp / "review", self.tmp / "kept.c"
        kept.write_text("/* a copy */\n", encoding="utf-8")
        self.hard_link(review / "src" / "main.c", kept)
        Project(self.orig).import_changes(to=review)
        self.assertIn(NAME, (review / "src" / "main.c").read_bytes())
        self.assertEqual(kept.read_text(encoding="utf-8"), "/* a copy */\n")
        self.assertEqual(self.state(), self.before)

    def test_a_symbolic_link_to_a_file_is_not_written_through(self):
        review, kept = self.tmp / "review", self.tmp / "kept.c"
        kept.write_text("/* a copy */\n", encoding="utf-8")
        (review / "src").mkdir(parents=True)
        try:
            os.symlink(kept, review / "src" / "main.c")
        except OSError:
            self.skipTest("cannot create a symbolic link here")
        Project(self.orig).import_changes(to=review)
        self.assertFalse((review / "src" / "main.c").is_symlink())
        self.assertIn(NAME, (review / "src" / "main.c").read_bytes())
        self.assertEqual(kept.read_text(encoding="utf-8"), "/* a copy */\n")

    def test_a_failure_while_writing_leaves_no_file_behind(self):
        review = self.tmp / "review"
        (review / "src").mkdir(parents=True)
        (review / "src" / "main.c").write_text("/* old */\n", encoding="utf-8")
        for options in ({"to": review}, {"preview": self.tmp / "preview"}):
            with self.subTest(next(iter(options))), \
                    mock.patch("doppelcode.safewrite.os.replace", side_effect=OSError("the disk is full")):
                with self.assertRaises(OSError):
                    Project(self.orig).import_changes(**options)
        self.assertEqual((review / "src" / "main.c").read_text(encoding="utf-8"), "/* old */\n")
        left = [p for top in (review, self.tmp / "preview") for p in top.rglob("*") if p.is_file()]
        self.assertEqual(left, [review / "src" / "main.c"])          # no temporary file with the real names

    def preview_refused(self, folder: Path) -> None:
        with self.assertRaises(DoppelError, msg=str(folder)) as cm:
            Project(self.orig).import_changes(preview=folder)
        self.assertIn("--preview", str(cm.exception))
        self.assertIn("twin", str(cm.exception))
        self.assertEqual(self.state(), self.before, str(folder))

    def test_a_preview_in_the_twin_of_another_project_is_refused(self):
        twin = self.other_twin()
        earlier = twin / "earlier"                       # looks like an earlier preview: it must not be cleared
        earlier.mkdir()
        (earlier / PREVIEW_MANIFEST).write_text("{}", encoding="utf-8")
        before = {p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}
        for folder in (twin / "preview", twin / "a" / "b", earlier, self.link(self.tmp / "elsewhere", twin) / "preview"):
            self.preview_refused(folder)
        self.assertEqual({p: p.read_bytes() for p in twin.rglob("*") if p.is_file()}, before)
        self.assertFalse((twin / "preview").exists())

    def test_a_preview_in_the_folder_of_the_next_export_is_refused(self):
        config = self.orig / ".doppel" / "config.json"
        settings = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
        config.write_text(json.dumps({**settings, "twin_dir": str(self.tmp / "later")}), encoding="utf-8")
        self.before = self.state()
        self.preview_refused(self.tmp / "later")
        self.preview_refused(self.tmp / "later" / "preview")
        self.assertFalse((self.tmp / "later").exists())

    def test_a_preview_in_a_storage_folder_works(self):
        """As the editor extension does it: a folder of its own whose parent exists, used again for each preview, and
        then applied from there."""
        folder = self.tmp / "globalStorage" / "publisher.extension" / "0123abcd" / "preview"
        folder.parent.mkdir(parents=True)
        for _ in range(2):
            got = in_time.command("import", self.orig, "--preview", folder)
            self.assertIsNotNone(got)
            self.assertEqual(got[0], 0, got[1])
            self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()),
                             sorted([PREVIEW_MANIFEST, "src/main.c"]))
            self.assertIn(NAME, (folder / "src" / "main.c").read_bytes())
            self.assertEqual(self.state(), self.before)
        got = in_time.command("import", self.orig, "--from-preview", folder)
        self.assertEqual(got[0], 0, got[1])
        self.assertIn("return 1", (self.orig / "src" / "main.c").read_text(encoding="utf-8"))

    def test_the_second_check_refuses_before_the_first_file_is_written(self):
        """A new file can get another name while the import runs (--rename), so the places are checked again. The first
        check is left out here: what is tested is that the second one alone lets nothing through."""
        (self.twin / "a_extra.c").write_text("int added(void)\n{\n    return 2;\n}\n", encoding="utf-8")
        self.before = self.state()
        review = self.tmp / "review"
        review.mkdir()
        self.link(review / "src", self.twin)
        with mock.patch.object(Project, "_check_to_folder", return_value=set()):
            self.refused(review)
        self.assertFalse((review / "a_extra.c").exists())

    def test_a_link_into_the_twin_is_refused(self):
        link = self.link(self.tmp / "elsewhere", self.twin)
        self.refused(link)
        self.refused(link / "review")

    def test_a_link_in_the_twin_that_leads_out_is_refused(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.link(self.twin / "loot", outside)
        self.before = self.state()
        self.refused(self.twin / "loot")
        self.refused(self.twin / "loot" / "review")
        self.assertEqual(list(outside.iterdir()), [])

    def test_one_file_that_leads_into_the_twin_refuses_the_whole_import(self):
        (self.twin / "extra.c").write_text("int added(void)\n{\n    return 2;\n}\n", encoding="utf-8")
        self.before = self.state()
        review = self.tmp / "review"
        review.mkdir()
        self.link(review / "src", self.twin)             # review/src/main.c would be a file of the twin
        self.refused(review)
        with self.assertRaisesRegex(DoppelError, "main.c"):
            Project(self.orig).import_changes(to=review)
        self.assertFalse((review / "extra.c").exists())  # the other file is not written either

    def test_a_parent_folder_whose_files_reach_the_twin_is_refused(self):
        other = self.tmp / "other"
        self.twin = other / "src"                        # DIR/src is the twin and the project has a folder src
        Project(self.orig, self.twin).export(force=True)
        copy = next(self.twin.rglob("*.c"))
        copy.write_text(copy.read_text(encoding="utf-8") + "/* more */\n", encoding="utf-8")
        self.before = self.state()
        self.refused(other)

    def deep_twin(self) -> Path:
        """This project's twin, moved to shelf/deep/copy; returns the folder shelf."""
        shelf = self.tmp / "shelf"
        self.twin = shelf / "deep" / "copy"
        Project(self.orig, self.twin).export(force=True)
        copy = next(self.twin.rglob("*.c"))
        copy.write_text(copy.read_text(encoding="utf-8") + "/* more */\n", encoding="utf-8")
        self.before = self.state()
        return shelf

    def test_a_folder_that_holds_the_twin_is_refused(self):
        shelf = self.deep_twin()
        for to in (shelf / "deep", shelf):
            self.refused(to)
            self.assertFalse((to / "src").exists())      # no file would reach the twin, and none is written
        self.refused(shelf, dry_run=True)

    def test_the_command_refuses_a_folder_that_holds_the_twin(self):
        got = in_time.command("import", self.orig, "--to", self.tmp)
        self.assertIsNotNone(got)
        self.assertEqual(got[0], 2, got[1])
        self.assertIn("--to", got[1])
        self.assertIn("holds the twin folder", got[1])
        self.assertFalse((self.tmp / "src").exists())
        self.assertEqual(self.state(), self.before)

    def test_another_way_to_a_folder_that_holds_the_twin_is_refused(self):
        shelf = self.deep_twin()
        ways = [os.path.join(shelf, "not_there", ".."), self.link(self.tmp / "elsewhere", shelf)]
        if sys.platform == "win32":
            ways += [str(shelf).upper(), "\\\\?\\" + str(shelf), str(shelf) + "."]
        for to in ways:
            with self.subTest(str(to)):
                self.refused(to)
                self.assertFalse((shelf / "src").exists())

    def test_a_folder_that_will_hold_the_next_export_is_refused(self):
        config = self.orig / ".doppel" / "config.json"
        settings = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
        above = self.tmp / "above"
        config.write_text(json.dumps({**settings, "twin_dir": str(above / "later")}), encoding="utf-8")
        self.before = self.state()
        self.refused(above)
        self.assertFalse(above.exists())
        above.mkdir()
        self.refused(above)
        self.assertEqual(list(above.iterdir()), [])

    def test_a_folder_outside_the_twin_works(self):
        for to in (self.tmp / "review", self.tmp / (self.twin.name + "_review"), self.tmp / "new" / "deep"):
            rep = Project(self.orig).import_changes(to=to)
            self.assertEqual(rep.changed, ["src/main.c"])
            self.assertIn(NAME, (to / "src" / "main.c").read_bytes())
            self.assertEqual(self.state(), self.before)
        link = self.link(self.tmp / "way", self.tmp / "review")
        Project(self.orig).import_changes(to=link / "again")
        self.assertIn(NAME, (self.tmp / "review" / "again" / "src" / "main.c").read_bytes())


if __name__ == "__main__":
    unittest.main()
