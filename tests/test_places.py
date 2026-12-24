"""places: the rules about a folder name that stands in a file. The name is compared as text first; then each part is
looked at from the start, and a link is read, not followed."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from doppelcode import places  # noqa: E402

WINDOWS = os.name == "nt"


def folder_link(link: Path, target: Path) -> bool:
    """A link to a folder: a junction on Windows (no special rights), a symlink elsewhere. False: not possible."""
    try:
        if WINDOWS:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, ImportError, AttributeError):
        return False


class NameAsText(unittest.TestCase):
    """No name of this class is looked up."""

    def test_windows_names(self):
        host = looked_at.NAME
        good = ["C:\\work", "c:/work", "Z:\\a\\..\\b", "D:\\", "C:\\a\\NUL", "C:\\a b\\\u05d0"]
        bad = [f"\\\\{host}\\share", f"//{host}/share", f"\\/{host}\\share", f"/\\{host}/share", f"\\\\?\\UNC\\{host}\\s",
               f"//?/UNC/{host}/s", "\\\\?\\C:\\work", "\\\\.\\C:\\work", "\\??\\C:\\work", "\\work", "/work", "work",
               "C:", "C:work", "1:\\work", ".\\work", "..\\work", "", " C:\\work", "C:\\a\0b"]
        with looked_at.watch(host) as seen:
            for text in good:
                with self.subTest(text=text):
                    self.assertTrue(places.local_text(text, windows=True))
            for text in bad:
                with self.subTest(text=text):
                    self.assertFalse(places.local_text(text, windows=True))
        self.assertEqual(seen, [])

    def test_names_elsewhere(self):
        for text, want in (("/work", True), ("/", True), ("//work", False), ("work", False), ("C:\\work", False),
                           ("\\\\work", False), ("", False), ("/a\0b", False)):
            with self.subTest(text=text):
                self.assertEqual(places.local_text(text, windows=False), want)


class Disk(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_places_")).resolve()
        self.target = self.tmp / "target"
        self.target.mkdir()

    def tearDown(self):
        for p in list(self.tmp.iterdir()):             # links first, so rmtree never walks through them
            if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
                os.rmdir(p) if WINDOWS else p.unlink()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def link(self, name: str = "link") -> Path:
        link = self.tmp / name
        if not folder_link(link, self.target):
            self.skipTest("cannot create a junction / symlink here")
        return link


class NameOnTheDisk(Disk):
    def test_a_folder_that_is_there_and_one_that_is_not(self):
        for p in (self.target, self.tmp / "new" / "twin"):
            with self.subTest(path=p):
                self.assertEqual(places.recorded(str(p)), p)

    def test_home_folder(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}):
            self.assertEqual(places.recorded("~/target"), self.target)
            self.assertEqual(places.recorded("~"), self.tmp)

    def test_a_name_below_a_folder(self):
        self.assertEqual(places.recorded("target/x", base=self.tmp), self.target / "x")
        self.assertEqual(places.recorded("../target", base=self.tmp / "other"), self.target)
        with self.assertRaises(places.NotHere):
            places.recorded("target/x")                         # no folder to start from

    def test_a_link_to_a_folder_here_is_fine(self):
        link = self.link()
        self.assertEqual(places.recorded(str(link / "twin")), link / "twin")

    def test_no_name_that_is_not_text(self):
        for value in (None, 3, ["C:\\work"], ""):
            with self.subTest(value=value):
                with self.assertRaises(places.NotHere):
                    places.recorded(value)


@unittest.skipUnless(WINDOWS, "links are read part by part on Windows only")
class LinksArePartOfTheName(Disk):
    """What a link says is replaced here: no link of this test really leads away."""

    def recorded(self, text: str, says: str):
        name = looked_at.checked_name()
        with mock.patch.object(places, "_link_text", side_effect=lambda p: says):
            with looked_at.watch(name) as seen:
                try:
                    return places.recorded(text)
                finally:
                    self.assertEqual(seen, [])

    def test_a_link_that_leads_away_is_refused(self):
        link, host = self.link(), looked_at.NAME
        for says in (f"\\\\?\\UNC\\{host}\\share", f"\\\\{host}\\share", f"//{host}/share", f"\\/{host}/share",
                     "\\\\.\\pipe", "C:here", ""):
            for text in (str(link), str(link / "sub" / "twin")):
                with self.subTest(says=says, text=text):
                    with self.assertRaises(places.NotHere):
                        self.recorded(text, says)

    def test_forms_a_link_can_have(self):
        link = self.link()
        for says in (f"\\\\?\\{self.target}", str(self.target), "target", ".\\target",
                     "\\\\?\\Volume{00000000-0000-0000-0000-000000000000}\\", str(self.target)[2:]):
            with self.subTest(says=says):
                self.assertEqual(self.recorded(str(link / "x"), says), link / "x")

    def test_two_dots_after_a_link(self):
        """Windows takes ".." out of the text before it follows a link: what is left is the name that is judged."""
        (self.target / "deep").mkdir()
        near, away, first = (self.tmp / name for name in ("near", "away", "first"))
        for link, target in ((near, self.target / "deep"), (away, self.target), (first, self.target)):
            self.assertTrue(folder_link(link, target))
        after = f"{near}\\..\\away"
        real = places._link_text
        for says in looked_at.other_places("share"):
            texts = {"away": says, "first": after}      # "first" leads to "away" by such a name
            with mock.patch.object(places, "_link_text", side_effect=lambda p: texts.get(Path(p).name) or real(p)), \
                    looked_at.watch(looked_at.NAME) as seen:
                for text in (after, f"{after}\\x", str(first / "x")):
                    with self.subTest(says=says, text=text):
                        with self.assertRaises(places.NotHere):
                            places.recorded(text)
                        self.assertFalse(places.on_this_computer(Path(text)))
            self.assertEqual(seen, [])
        self.assertEqual(places.recorded(f"{after}\\x"), away / "x")        # the name that was judged

    def test_a_link_to_itself_ends(self):
        link = self.link()
        with self.assertRaises(places.NotHere):
            self.recorded(str(link), str(link))

    def test_a_part_that_cannot_be_looked_at(self):
        real = os.lstat

        def lstat(path, number=5):
            if Path(path) == self.target:
                raise PermissionError(13, "no", str(path), number)
            return real(path)
        with mock.patch.object(places.os, "lstat", lstat):
            with self.assertRaises(places.NotHere):
                places.recorded(str(self.target / "twin"))
        with mock.patch.object(places.os, "lstat", lambda p: lstat(p, 21)):      # a drive without a disk in it
            self.assertEqual(places.recorded(str(self.target / "twin")), self.target / "twin")


class TheWatchWorks(unittest.TestCase):
    def test_every_way_is_watched(self):
        self.assertEqual(looked_at.missed_ways(), [])


if __name__ == "__main__":
    unittest.main()
