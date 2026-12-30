"""The folders in which DoppelCode keeps its own files are no part of the project, also when their name is written with
capital letters.

Every project here is invented. Tests named ``test_guard_...`` hold before the change they came with too.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_named_folders import Base  # noqa: E402
from doppelcode import places  # noqa: E402
from doppelcode.project import Project  # noqa: E402

MARK = "invented_state_text"
PERSON, WORD, COMMENT = "Mira Lomtal", "brelincorp", "the harbor opens at seven"
SPELLINGS = (".Doppel", ".DOPPEL", ".Cobf", ".Doppel.BAK")


class StateFolders(Base):
    """Helpers only."""

    @staticmethod
    def add(root: Path, rel: str) -> None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"note": MARK}), encoding="utf-8")

    @staticmethod
    def scanned(root: Path) -> set[str]:
        """What the scan takes or names as skipped."""
        files, skipped = Project(root).scan()
        return {f.rel for f in files} | set(skipped)

    def assert_not_in_twin(self, root: Path, *texts: str) -> None:
        twin = Project(root).twin
        held = b"\n".join(p.read_bytes() for p in twin.rglob("*") if p.is_file())
        self.assertTrue(held, "the twin is empty")
        for text in texts:
            with self.subTest(text=text):
                self.assertFalse(text.encode("utf-8") in held, "a file of the state folder is in the twin")


class CapitalLetters(StateFolders):
    def test_guard_a_twin_that_holds_such_a_folder(self):
        """An older version exported it. The next export takes its files out of the twin and names them."""
        root = self.project("pq", strings="keep")
        self.add(root, "parts/.Doppel/vault.json")
        older = lambda rel: bool({".doppel", ".cobf", ".doppel.bak"} & set(rel.split("/")))  # noqa: E731
        with mock.patch.object(places, "in_state_folder", older, create=True):
            Project(root).export()
        twin = Project(root).twin
        self.assertTrue(any(MARK in p.read_text(encoding="utf-8") for p in twin.rglob("*") if p.is_file()))
        code, out, err = self.run_cli("export", str(root))
        self.assertEqual(code, 0, err)
        self.assertIn("removed from twin: parts/.Doppel/vault.json", out.splitlines())
        self.assert_not_in_twin(root, MARK)

    def test_in_a_sub_folder(self):
        root = self.project("pq", strings="keep")
        rels = [f"parts/n{n}/{name}/vault.json" for n, name in enumerate(SPELLINGS)]
        for rel in rels:
            self.add(root, rel)
        with self.subTest("the scan"):
            self.assertEqual(sorted(self.scanned(root) & set(rels)), [])
        Project(root).export()
        self.assert_not_in_twin(root, MARK)

    def test_at_the_top_from_the_start(self):
        root = self.project("pq", sensitive_terms=[PERSON, WORD])
        os.rename(root / ".doppel", root / ".Doppel")
        Project(root).export()
        self.assert_not_in_twin(root, PERSON, WORD)

    def test_at_the_top_after_an_export(self):
        """Where the disk takes both spellings as one name, this is the folder the commands use, and the next export
        goes on as before."""
        root = self.exported("pq")
        os.rename(root / ".doppel", root / ".Doppel")
        if not (root / ".doppel" / "vault.json").is_file():
            self.skipTest("this disk takes them as two names")
        self.assertEqual(sorted(r for r in self.scanned(root) if r.lower().startswith(".doppel")), [])
        twin = Project(root).twin
        before = sorted(p.relative_to(twin).as_posix() for p in twin.rglob("*"))
        Project(root).export()
        self.assertEqual(sorted(p.relative_to(twin).as_posix() for p in twin.rglob("*")), before)

    def test_the_folder_of_another_project_in_this_one(self):
        """With everything that an export of the other project wrote."""
        other = self.project("other", sensitive_terms=[PERSON, WORD], comments="hide")
        (other / "m.py").write_text(f"# {COMMENT}\ndef soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
        Project(other).export()
        self.assert_not_in_twin(other, PERSON, WORD, COMMENT)
        root = self.project("pq")
        shutil.copytree(other / ".doppel", root / "parts" / ".Doppel")
        Project(root).export()
        self.assert_not_in_twin(root, PERSON, WORD, COMMENT)

    def test_guard_the_usual_spelling(self):
        root = self.project("pq", ignore=["old"], data_files="copy", copy_verbatim=["*.json"], strings="keep")
        for rel in (".doppel/other.json", "parts/.doppel/vault.json", ".doppel.bak/part.json", "parts/.cobf/part.json"):
            self.add(root, rel)
        Project(root).export()
        self.assert_not_in_twin(root, MARK)

    def test_guard_other_names_and_the_ignore_list(self):
        root = self.project("pq", ignore=["old"], strings="keep")
        rels = {"doppel/a.json", "parts/x.doppel/b.json", "parts/.doppelganger/c.json"}
        for rel in (*rels, "old/d.json"):
            self.add(root, rel)
        self.assertEqual({r for r in self.scanned(root) if r.endswith(".json")}, rels)


class AnOlderTwinWithChanges(StateFolders):
    """An older version exported such a folder, and the twin has changes: import writes none of its files."""

    REL = "parts/.Doppel/vault.json"
    WHY = "a file of DoppelCode's own folder"

    def setUp(self):
        super().setUp()
        self.root = self.project("pq", strings="keep")
        self.add(self.root, self.REL)
        self.before = (self.root / self.REL).read_bytes()
        with self.older_version():
            Project(self.root).export()
        self.in_twin = Project(self.root).twin / self.REL

    @staticmethod
    def older_version():
        older = lambda rel: bool({".doppel", ".cobf", ".doppel.bak"} & set(rel.split("/")))  # noqa: E731
        return mock.patch.object(places, "in_state_folder", older, create=True)

    def test_a_changed_file(self):
        """Named each time, then taken out of the twin in the way the changelog gives."""
        self.in_twin.write_text(json.dumps({"note": "other text"}), encoding="utf-8")
        for option in ("--to", "--preview", None):
            with self.subTest(option=option):
                more = (option, str(self.tmp / f"shown{option}")) if option else ()
                code, out, err = self.run_cli("import", str(self.root), *more)
                self.assertRegex(out, rf"NOT IMPORTED +{self.REL}  \({self.WHY}\)")
                self.assertEqual(code, 1, err)
                self.assertFalse(option and (self.tmp / f"shown{option}" / self.REL).exists())
        self.assertEqual((self.root / self.REL).read_bytes(), self.before)
        code, out, err = self.run_cli("export", str(self.root), "--force")
        self.assertEqual(code, 0, err)
        self.assertIn(f"removed from twin: {self.REL}", out.splitlines())
        self.assertFalse(self.in_twin.exists())

    def test_a_deleted_file(self):
        self.in_twin.unlink()
        code, out, err = self.run_cli("import", str(self.root), "--apply-deletes")
        self.assertTrue((self.root / self.REL).is_file(), "the project's file was deleted")
        self.assertRegex(out, rf"NOT IMPORTED +{self.REL}  \({self.WHY}\)")
        self.assertEqual(code, 1, err)

    def test_a_preview_made_before(self):
        self.in_twin.write_text(json.dumps({"note": "other text"}), encoding="utf-8")
        shown = str(self.tmp / "shown")
        with self.older_version():
            code, _, err = self.run_cli("import", str(self.root), "--preview", shown)
        self.assertEqual(code, 0, err)
        code, _, err = self.run_cli("import", str(self.root), "--from-preview", shown)
        self.assertEqual((self.root / self.REL).read_bytes(), self.before)
        self.assertEqual(code, 2, err)
        self.assertIn(f"nothing was imported, these files are not written: {self.REL}: {self.WHY}", err)


if __name__ == "__main__":
    unittest.main()
