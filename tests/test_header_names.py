"""Header names in source files: a header is found below the include folders, or by its full path on this computer. Any
other name is listed as not found, and nothing is looked up for it.

Everything is made in the test's own temporary folder. Fixtures are invented.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_named_folders import Base  # noqa: E402
from tests.test_places import folder_link  # noqa: E402
from doppelcode import headers, places  # noqa: E402
from doppelcode.project import unsafe_includes  # noqa: E402


class HeaderNames(Base):
    def setUp(self):
        super().setUp()
        self.inc = self.tmp / "inc"
        (self.inc / "sys").mkdir(parents=True)
        (self.inc / "sys" / "near.h").write_text("int near_by;\n", encoding="utf-8")
        (self.tmp / "above.h").write_text("int one_above;\n", encoding="utf-8")
        self.others = looked_at.other_places("x.h")

    def harvest(self, *names: str) -> tuple[set[str], set[str]]:
        found = set(), set()
        with looked_at.watch(self.name) as seen:
            try:
                found = headers.harvest(set(names), [self.inc])
            except looked_at.LookedUp:
                pass
        self.assertEqual(seen, [], "a name was looked up")
        return found

    def test_a_name_that_starts_elsewhere(self):
        for name in self.others:
            with self.subTest(name=name):
                self.assertEqual(self.harvest(name), (set(), {name}))

    def test_the_same_inside_a_header_that_is_found(self):
        for name in self.others:
            for text in (f'#include "{name}"', f"#include <{name}>"):
                (self.inc / "outer.h").write_text(f"{text}\nint after_it;\n", encoding="utf-8")
                with self.subTest(text=text):
                    idents, unresolved = self.harvest("outer.h")
                    self.assertIn("after_it", idents)
                    self.assertEqual(unresolved, set())     # as for every nested header that is not found

    def far(self) -> Path:
        (self.tmp / "other").mkdir()
        far = self.tmp / "other" / "far.h"
        far.write_text("int far_away;\n", encoding="utf-8")
        return far

    def test_an_absolute_name_on_this_computer(self):
        far = self.far()
        for name in {str(far), far.as_posix()}:
            with self.subTest(name=name):
                idents, unresolved = self.harvest(name)
                self.assertIn("far_away", idents)
                self.assertEqual(unresolved, set())
                (self.inc / "outer.h").write_text(f'#include "{name}"\n', encoding="utf-8")
                self.assertIn("far_away", self.harvest("outer.h")[0])

    def test_its_names_stay(self):
        far = self.far()
        root = self.project("one", include_dirs=[str(self.inc)])
        (root / "m.c").write_text(f'#include "{far.as_posix()}"\nint soften_it(void) {{ return far_away; }}\n',
                                  encoding="utf-8")
        for command in ("trust", "export"):
            code, out, err = self.run_cli(command, str(root))
            self.assertEqual(code, 0, out + err)
        words = self.vault(root)["words"]
        self.assertIn("soften_it", words)
        self.assertNotIn("far_away", words)

    @unittest.skipUnless(os.name == "nt", "what a link says tells the computer on Windows only")
    def test_an_absolute_name_behind_a_link_to_another_place(self):
        far = self.far()
        link = self.tmp / "link"
        self.assertTrue(folder_link(link, far.parent))
        self.addCleanup(os.rmdir, link)
        name = str(link / "far.h")
        self.assertIn("far_away", self.harvest(name)[0])
        for says in self.others:
            with self.subTest(says=says), mock.patch.object(places, "_link_text", return_value=says):
                self.assertEqual(self.harvest(name), (set(), {name}))

    @unittest.skipUnless(os.name == "nt", "what a link says tells the computer on Windows only")
    def test_a_name_above_the_folder_behind_a_link_to_another_place(self):
        """"../" can lead from the header folder to any folder of the disk, also to one with such a link."""
        link = self.tmp / "link"
        self.assertTrue(folder_link(link, self.far().parent))
        self.addCleanup(os.rmdir, link)
        name = "../link/far.h"
        (self.inc / "outer.h").write_text(f'#include "{name}"\nint after_it;\n', encoding="utf-8")
        self.assertIn("far_away", self.harvest(name)[0])
        self.assertIn("far_away", self.harvest("outer.h")[0])
        for says in self.others:
            with self.subTest(says=says), mock.patch.object(places, "_link_text", return_value=says):
                self.assertEqual(self.harvest(name), (set(), {name}))
                self.assertNotIn("far_away", self.harvest("outer.h")[0])

    def test_names_below_the_folder_as_before(self):
        idents, unresolved = self.harvest("sys/near.h", "../above.h", "gone.h")
        self.assertLessEqual({"near_by", "one_above"}, idents)
        self.assertEqual(unresolved, {"gone.h"})

    def test_export_of_a_project(self):
        root = self.project("one", include_dirs=[str(self.inc)])
        (root / "m.c").write_text("".join(f'#include "{name}"\n' for name in self.others)
                                  + "#include <sys/near.h>\nint soften(int chunk) { return chunk * 2; }\n",
                                  encoding="utf-8")
        code, out, err = self.run_cli("trust", str(root))
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_cli("export", str(root))
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{len(self.others)} header(s) not found", out)


class OneRule(unittest.TestCase):
    def test_the_rule(self):
        for name, want in (("/a/x.h", True), ("\\a\\x.h", True), ("C:/x.h", True), ("C:x.h", True), ("a:b", True),
                           *((n, True) for n in looked_at.other_places("x.h")),
                           ("x.h", False), ("sys/x.h", False), ("../x.h", False), ("a\\x.h", False), ("", False)):
            with self.subTest(name=name):
                self.assertEqual(places.replaces_folder(name), want)

    def test_the_twin_is_judged_as_before(self):
        for name in ("/a/x.h", "\\a\\x.h", "C:/x.h", "C:x.h", *looked_at.other_places("x.h")):
            with self.subTest(name=name):
                self.assertEqual(unsafe_includes(f'#include "{name}"\n', rel="m.c"), [f'"{name}"'])
        self.assertEqual(unsafe_includes('#include "x.h"\n#include <sys/x.h>\n', rel="m.c"), [])


if __name__ == "__main__":
    unittest.main()
