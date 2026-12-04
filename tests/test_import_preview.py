"""DoppelCode 0.7.0b4: import --preview DIR writes what import would write to DIR and changes nothing in the
project, the twin or the vault; import --from-preview DIR [--only FILE] applies exactly what was previewed."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402
from doppelcode.merge import git_path  # noqa: E402
from doppelcode.project import PREVIEW_MANIFEST, DoppelError, Project  # noqa: E402

SAMPLE = ROOT / "samples" / "aes_project"


def tree(root: Path) -> dict[str, bytes]:
    """Every file under root, .doppel included (the preview must not touch the state folder either)."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_preview_"))
        self.orig = self.tmp / "falcon_link"
        shutil.copytree(SAMPLE, self.orig, ignore=shutil.ignore_patterns("build", ".doppel"))
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"sensitive_terms": ["falcon"]}))
        self.twin = self.tmp / "twin"
        self.prev = self.tmp / "preview"
        Project(self.orig, self.twin).export()
        self.w = Project(self.orig).vault.words
        self.twin_aes = self.twin / "src" / f"{self.w['falcon_aes']}.c"
        self.orig_aes = self.orig / "src" / "falcon_aes.c"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ai_edits(self) -> None:
        """The AI changes falcon_aes.c and adds util.c."""
        self.twin_aes.write_text(self.twin_aes.read_text(encoding="utf-8") + "\n/* ai edit */\n",
                                 encoding="utf-8", newline="")
        (self.twin / "src" / "util.c").write_text(f"int util_rounds(void) {{ return {self.w['FALCON_ROUNDS']}; }}\n",
                                                 encoding="utf-8", newline="")

    def manifest(self) -> dict:
        return json.loads((self.prev / PREVIEW_MANIFEST).read_text(encoding="utf-8"))

    def test_preview_writes_merged_files_and_changes_nothing(self):
        self.ai_edits()
        before_orig, before_twin = tree(self.orig), tree(self.twin)
        rep = Project(self.orig).import_changes(preview=self.prev)
        self.assertEqual(tree(self.orig), before_orig)       # project and .doppel untouched
        self.assertEqual(tree(self.twin), before_twin)
        self.assertEqual(sorted(rep.changed + rep.new), ["src/falcon_aes.c", "src/util.c"])
        self.assertTrue((self.prev / "src" / "falcon_aes.c").read_text(encoding="utf-8").endswith("/* ai edit */\n"))
        self.assertIn("FALCON_ROUNDS", (self.prev / "src" / "util.c").read_text(encoding="utf-8"))
        files = {e["file"]: e["status"] for e in self.manifest()["files"]}
        self.assertEqual(files, {"src/falcon_aes.c": "changed", "src/util.c": "new"})
        # the preview is exactly what the real import writes
        Project(self.orig).import_changes()
        self.assertEqual(self.orig_aes.read_bytes(), (self.prev / "src" / "falcon_aes.c").read_bytes())

    @unittest.skipUnless(git_path(), "the three-way merge needs git (git merge-file)")
    def test_preview_shows_merge_with_user_edits_and_conflicts(self):
        text = self.orig_aes.read_text(encoding="utf-8")
        self.orig_aes.write_text(text.replace("static int g_tables_ready = 0;",
                                              "static int g_tables_ready = 0; /* user */"), encoding="utf-8", newline="")
        self.ai_edits()
        Project(self.orig).import_changes(preview=self.prev)
        merged = (self.prev / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        self.assertIn("/* user */", merged)
        self.assertIn("/* ai edit */", merged)
        self.assertEqual({e["file"]: e["status"] for e in self.manifest()["files"]}["src/falcon_aes.c"], "merged")
        # an overlapping edit: the preview holds the .doppel-merge file, the original is not in it
        self.orig_aes.write_text(self.orig_aes.read_text(encoding="utf-8") + "\n/* user end */\n",
                                 encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes(preview=self.prev)       # an earlier preview is replaced
        self.assertEqual(rep.conflicts, ["src/falcon_aes.c"])
        self.assertTrue((self.prev / "src" / "falcon_aes.c.doppel-merge").is_file())
        self.assertFalse((self.prev / "src" / "falcon_aes.c").exists())
        self.assertFalse((self.orig / "src" / "falcon_aes.c.doppel-merge").exists())

    def test_apply_all_and_one_file(self):
        self.ai_edits()
        Project(self.orig).import_changes(preview=self.prev)
        expected = (self.prev / "src" / "util.c").read_bytes()
        rep = Project(self.orig).apply_preview(self.prev, ["src/util.c"])
        self.assertEqual(rep.new, ["src/util.c"])
        self.assertEqual(rep.changed, [])
        self.assertEqual((self.orig / "src" / "util.c").read_bytes(), expected)
        self.assertNotIn("/* ai edit */", self.orig_aes.read_text(encoding="utf-8"))   # not applied yet
        self.assertEqual([e["file"] for e in self.manifest()["files"]], ["src/falcon_aes.c"])
        with self.assertRaises(DoppelError):                                           # already applied
            Project(self.orig).apply_preview(self.prev, ["src/util.c"])
        rep = Project(self.orig).apply_preview(self.prev)                              # the rest
        self.assertEqual(rep.changed, ["src/falcon_aes.c"])
        self.assertIn("/* ai edit */", self.orig_aes.read_text(encoding="utf-8"))
        self.assertEqual(Project(self.orig).import_changes(dry_run=True).changed, [])   # in sync

    def test_apply_refuses_stale_preview(self):
        self.ai_edits()
        Project(self.orig).import_changes(preview=self.prev)
        self.twin_aes.write_text(self.twin_aes.read_text(encoding="utf-8") + "/* later */\n",
                                 encoding="utf-8", newline="")
        before = tree(self.orig)
        with self.assertRaises(DoppelError) as cm:
            Project(self.orig).apply_preview(self.prev)
        self.assertIn("src/falcon_aes.c", str(cm.exception))
        self.assertEqual(tree(self.orig), before)       # nothing applied, not even the unchanged util.c
        # an edit of the original after the preview is refused the same way
        Project(self.orig).import_changes(preview=self.prev)
        self.orig_aes.write_text(self.orig_aes.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="")
        with self.assertRaises(DoppelError):
            Project(self.orig).apply_preview(self.prev, ["src/falcon_aes.c"])

    def test_preview_folder_rules(self):
        self.ai_edits()
        for bad in (self.orig / "preview", self.twin / "preview", self.tmp):
            with self.assertRaises(DoppelError):
                Project(self.orig).import_changes(preview=bad)
        other = self.tmp / "busy"
        other.mkdir()
        (other / "keep.txt").write_text("x")
        with self.assertRaises(DoppelError):
            Project(self.orig).import_changes(preview=other)
        self.assertTrue((other / "keep.txt").exists())
        with self.assertRaises(DoppelError):
            Project(self.orig).import_changes(preview=self.prev, dry_run=True)

    def test_refused_file_is_not_in_the_preview(self):
        self.twin_aes.write_text(self.twin_aes.read_text(encoding="utf-8") + "\nint v_7777 = 1;\n",
                                 encoding="utf-8", newline="")
        before = tree(self.orig)
        rep = Project(self.orig).import_changes(preview=self.prev)
        self.assertEqual(rep.refused, ["src/falcon_aes.c"])
        self.assertEqual(self.manifest()["files"], [])
        self.assertEqual(self.manifest()["refused"], ["src/falcon_aes.c"])
        self.assertEqual(tree(self.orig), before)       # no .doppel/import_review.txt either
        # with --accept the preview has the file, and applying it uses the same --accept
        Project(self.orig).import_changes(preview=self.prev, accept=["v_7777"])
        self.assertEqual([e["file"] for e in self.manifest()["files"]], ["src/falcon_aes.c"])
        rep = Project(self.orig).apply_preview(self.prev)
        self.assertEqual(rep.changed, ["src/falcon_aes.c"])
        self.assertIn("v_7777", self.orig_aes.read_text(encoding="utf-8"))

    def test_command_line(self):
        self.ai_edits()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["import", str(self.orig), "--preview", str(self.prev)])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("(preview) changed          src/falcon_aes.c", text)
        self.assertIn("(preview) new              src/util.c", text)
        self.assertIn("2 file(s) written to", text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["import", str(self.orig), "--from-preview", str(self.prev), "--only", "src/util.c"])
        self.assertEqual(code, 0)
        self.assertIn("new              src/util.c", out.getvalue())
        self.assertNotIn("falcon_aes.c", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(cli.main(["import", str(self.orig), "--only", "src/util.c"]), 0)


if __name__ == "__main__":
    unittest.main()
