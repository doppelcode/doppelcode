"""Where the twin goes, files that leave or join the twin, and config backups. Every test works on a scratch copy of the Falcon sample (samples/aes_project) in a
temporary folder; the per-user backup folder is a temporary folder too (DOPPELCODE_HOME)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402
from doppelcode.config import set_config_value  # noqa: E402
from doppelcode import trust  # noqa: E402
from doppelcode.project import TWIN_MARKER, DoppelError, Project  # noqa: E402

SAMPLE = ROOT / "samples" / "aes_project"


class NightBase(unittest.TestCase):
    def setUp(self):
        # resolved: a temp folder reached by an 8.3 short name (the CI runner's user folder) has one spelling everywhere
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_night_")).resolve()
        self.home = self.tmp / "home"
        self._env = os.environ.get("DOPPELCODE_HOME")
        os.environ["DOPPELCODE_HOME"] = str(self.home)
        self.proj = self.tmp / "work" / "falcon"
        shutil.copytree(SAMPLE, self.proj)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("DOPPELCODE_HOME", None)
        else:
            os.environ["DOPPELCODE_HOME"] = self._env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cfg(self, **values):
        for k, v in values.items():
            set_config_value(self.proj, k, v)

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = cli.main(list(argv))
            except DoppelError as e:
                print(f"error: {e}")
                code = 2
        return code, out.getvalue()


class TwinLocation(NightBase):
    """The config decides where the twin goes, also after an earlier export; a missing folder is created;
    a folder that cannot be created stops the export, with no fallback."""

    def test_twin_root_set_after_first_export_wins(self):
        first = Project(self.proj).export()
        self.assertEqual(first.twin.parent, self.proj.parent)
        neutral = self.tmp / "neutral" / "doppel-twins"
        self.cfg(twin_root=str(neutral))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        rep = Project(self.proj).export()
        self.assertEqual(rep.twin.parent, neutral.resolve())
        self.assertTrue((rep.twin / TWIN_MARKER).is_file())
        self.assertIn(str(neutral.resolve()), rep.created)
        self.assertEqual(Path(rep.moved_from), first.twin)
        self.assertEqual(Project(self.proj).twin, rep.twin)          # import / check now use the new twin
        # a third export stays there and does not recreate the old folder
        shutil.rmtree(first.twin)
        Project(self.proj).export()
        self.assertFalse(first.twin.exists())

    def test_twin_dir_wins_over_remembered(self):
        Project(self.proj).export()
        exact = self.tmp / "elsewhere" / "tw"
        self.cfg(twin_dir=str(exact))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        rep = Project(self.proj).export()
        self.assertEqual(rep.twin, exact.resolve())

    def test_both_set_twin_dir_wins_with_note(self):
        exact = self.tmp / "exact"
        self.cfg(twin_dir=str(exact), twin_root=str(self.tmp / "root"))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        p = Project(self.proj)
        rep = p.export()
        self.assertEqual(rep.twin, exact.resolve())
        self.assertTrue(any("twin_dir" in n and "ignored" in n for n in p.auto_notes))

    def test_init_twin_root_clears_twin_dir(self):
        self.cfg(twin_dir=str(self.tmp / "exact"))
        code, out = self.run_cli("init", str(self.proj), "--twin-root", str(self.tmp / "nt"))
        self.assertEqual(code, 0, out)
        self.assertIn("twin_dir:  removed", out)
        cfg = json.loads((self.proj / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertIsNone(cfg["twin_dir"])
        rep = Project(self.proj).export()
        self.assertEqual(rep.twin.parent, (self.tmp / "nt").resolve())

    def test_cli_prints_moved(self):
        first = Project(self.proj).export()
        self.cfg(twin_root=str(self.tmp / "nt"))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        code, out = self.run_cli("export", str(self.proj))
        self.assertEqual(code, 0, out)
        self.assertIn(f"moved:     from {first.twin} (config)", out)
        self.assertTrue(first.twin.exists())                 # the CLI never deletes the old twin

    def test_cli_prints_created(self):
        neutral = self.tmp / "nt"
        self.cfg(twin_root=str(neutral))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        code, out = self.run_cli("export", str(self.proj))
        self.assertEqual(code, 0, out)
        self.assertIn(f"created:   {neutral.resolve()}", out)

    @unittest.skipIf(os.name == "nt", "permission bits")
    def test_created_owner_only(self):
        neutral = self.tmp / "nt"
        self.cfg(twin_root=str(neutral))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        rep = Project(self.proj).export()
        self.assertEqual(neutral.stat().st_mode & 0o777, 0o700)
        self.assertEqual(rep.twin.stat().st_mode & 0o777, 0o700)

    def test_cannot_create_stops_without_fallback(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("a file, not a folder")
        self.cfg(twin_root=str(blocker / "sub"))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        before = sorted(p.name for p in self.proj.parent.iterdir())
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj).export()
        self.assertIn("cannot", str(cm.exception))
        self.assertEqual(sorted(p.name for p in self.proj.parent.iterdir()), before)   # nothing next to it


class NullTextAndInsideProject(NightBase):
    """A hand-edited "null" (text, in quotes) is not a folder name, and the twin never goes inside the project."""

    def test_quoted_null_is_not_set(self):
        self.cfg(twin_dir="null", twin_root="NULL")
        p = Project(self.proj)
        rep = p.export()
        self.assertEqual(rep.twin.parent, self.proj.parent, "the default place, next to the project")
        self.assertFalse((self.proj / "null").exists())
        self.assertTrue(any('twin_dir is the text "null"' in n for n in p.auto_notes))
        self.assertTrue(any('twin_root is the text "NULL"' in n for n in p.auto_notes))

    def test_empty_text_is_not_set_without_a_note(self):
        self.cfg(twin_root="")
        p = Project(self.proj)
        p.export()
        self.assertFalse(any("treated as not set" in n for n in p.auto_notes))

    def test_twin_inside_the_project_is_refused(self):
        for key, value in (("twin_dir", "twins/tw"), ("twin_root", "."), ("twin_dir", str(self.proj))):
            with self.subTest(key=key, value=value):
                self.cfg(twin_dir=None, twin_root=None)
                self.cfg(**{key: value})
                with self.assertRaises(DoppelError) as cm:
                    Project(self.proj).export()
                # b13: a relative folder is refused as such; an absolute one inside the project as before
                self.assertRegex(str(cm.exception), "inside the project|must be an absolute folder path")
        self.assertFalse((self.proj / "twins").exists())

    def test_out_inside_the_project_or_around_it_is_refused(self):
        with self.assertRaises(DoppelError):
            Project(self.proj, self.proj / "src" / "tw").export()
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj, self.proj.parent).export()
        self.assertIn("project is inside the twin", str(cm.exception))

    def test_an_old_twin_inside_the_project_is_never_exported(self):
        old = self.proj / "old_twin"
        old.mkdir()
        (old / TWIN_MARKER).write_text('{"doppelcode": "twin", "format": 1}', encoding="utf-8")
        (old / "fn_0001.c").write_text("int fn_0001(void) { return 0; }\n", encoding="utf-8")
        rep = Project(self.proj).export()
        self.assertFalse(any(o.startswith("old_twin/") for o, _ in rep.files))

    def test_a_number_is_an_error(self):
        (self.proj / ".doppel").mkdir(exist_ok=True)
        (self.proj / ".doppel" / "config.json").write_text('{"twin_dir": 5}', encoding="utf-8")
        with self.assertRaises(ValueError):
            Project(self.proj)


class FreshTwin(NightBase):
    """A deleted or moved twin gets a fresh twin; only real changes the AI made in an existing twin refuse."""

    def test_deleted_twin_folder_exports_again(self):
        rep = Project(self.proj).export()
        shutil.rmtree(rep.twin)
        again = Project(self.proj).export()
        self.assertTrue((again.twin / TWIN_MARKER).is_file())

    def test_emptied_twin_folder_exports_again(self):
        rep = Project(self.proj).export()
        shutil.rmtree(rep.twin)
        rep.twin.mkdir()
        Project(self.proj).export()

    def test_moved_twin_is_fresh(self):
        Project(self.proj).export()
        self.cfg(twin_root=str(self.tmp / "nt"))
        trust.confirm(self.proj)                  # b13: set by hand, confirmed as a user would (doppel trust)
        rep = Project(self.proj).export()          # no "deleted ..." although the new folder is empty
        self.assertTrue(rep.files)

    def test_real_change_still_refuses(self):
        rep = Project(self.proj).export()
        twin_c = next(rep.twin / t for o, t in rep.files if o.endswith("main.c"))
        twin_c.write_text(twin_c.read_text() + "\n/* agent */\n")
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj).export()
        self.assertIn("changed", str(cm.exception))

    def test_move_with_changes_in_old_twin_refuses(self):
        rep = Project(self.proj).export()
        twin_c = next(rep.twin / t for o, t in rep.files if o.endswith("main.c"))
        twin_c.write_text(twin_c.read_text() + "\n/* agent */\n")
        self.cfg(twin_root=str(self.tmp / "nt"))
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj).export()
        self.assertIn("old twin", str(cm.exception))
        self.assertFalse((self.tmp / "nt").exists())          # nothing written before the refusal


class TwinContents(NightBase):
    """Files that leave the twin are removed and listed; files new to the twin are listed."""

    def test_ignored_file_removed_and_listed(self):
        rep = Project(self.proj).export()
        twin_mk = next(t for o, t in rep.files if o == "Makefile")
        self.cfg(ignore=["Makefile"])
        rep2 = Project(self.proj).export()
        self.assertFalse((rep2.twin / twin_mk).exists())
        self.assertEqual(rep2.removed_from_twin, ["Makefile"])

    def test_cli_lists_removed_and_new(self):
        Project(self.proj).export()
        self.cfg(ignore=["Makefile"])
        (self.proj / "src" / "extra_tool.c").write_text("int extra_tool(void) { return 1; }\n")
        code, out = self.run_cli("export", str(self.proj))
        self.assertEqual(code, 0, out)
        self.assertIn("removed from twin: Makefile", out)
        self.assertIn("new in twin: src/extra_tool.c", out)

    def test_first_export_lists_nothing_new(self):
        rep = Project(self.proj).export()
        self.assertEqual(rep.new_in_twin, [])

    def test_vault_reset_cleans_old_twin(self):
        """.doppel deleted, a new config with the file ignored: the old twin of this project is reused (its marker),
        and the file the new config ignores leaves it."""
        rep = Project(self.proj).export()
        twin_mk = next(t for o, t in rep.files if o == "Makefile")
        shutil.rmtree(self.proj / ".doppel")
        self.cfg(ignore=["Makefile"])
        rep2 = Project(self.proj).export()               # no --force needed: the marker says it is ours
        self.assertEqual(rep2.twin, rep.twin)
        self.assertFalse((rep2.twin / twin_mk).exists())
        self.assertIn(twin_mk, rep2.removed_from_twin)

    def test_foreign_folder_still_refused(self):
        other = self.tmp / "other"
        other.mkdir()
        (other / "notes.txt").write_text("someone else's folder")
        self.cfg(twin_dir=str(other))
        with self.assertRaises(DoppelError):
            Project(self.proj).export()

    def test_marker_has_hash_not_path(self):
        rep = Project(self.proj).export()
        text = (rep.twin / TWIN_MARKER).read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(data["doppelcode"], "twin")
        self.assertEqual(len(data["id"]), 12)
        self.assertNotIn("falcon", text.lower())
        self.assertNotIn(str(self.tmp).lower(), text.lower())


class ConfigBackup(NightBase):
    """config.json.bak on every change; init warns and offers the previous config."""

    def test_set_config_value_keeps_bak(self):
        self.cfg(sensitive_terms=["Kestrelwood"])
        self.cfg(comments="scrub")
        bak = json.loads((self.proj / ".doppel" / "config.json.bak").read_text(encoding="utf-8"))
        self.assertEqual(bak["sensitive_terms"], ["Kestrelwood"])
        self.assertNotIn("comments", bak)

    def test_init_after_delete_warns_and_offers_restore(self):
        self.cfg(sensitive_terms=["Kestrelwood"], ignore=["Makefile"])
        code, _ = self.run_cli("export", str(self.proj))
        self.assertEqual(code, 0)
        backups = list((self.home / "config_backups").glob("*.json"))
        self.assertEqual(len(backups), 1)
        self.assertNotIn("falcon", backups[0].name.lower())
        shutil.rmtree(self.proj / ".doppel")
        code, out = self.run_cli("init", str(self.proj))
        self.assertEqual(code, 0)
        self.assertIn("new config: exclusions and sensitive terms are back to defaults - add them again", out)
        self.assertIn("--restore", out)
        code, out = self.run_cli("init", str(self.proj), "--restore")
        self.assertEqual(code, 0, out)
        cfg = json.loads((self.proj / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sensitive_terms"], ["Kestrelwood"])
        self.assertEqual(cfg["ignore"], ["Makefile"])

    def test_init_without_backup_says_nothing_about_defaults(self):
        # the warning only when an earlier config existed; without a backup there is none to
        # lose, and a first init said "back to defaults" to everyone
        code, out = self.run_cli("init", str(self.proj))
        self.assertEqual(code, 0)
        self.assertNotIn("back to defaults", out)
        self.assertNotIn("--restore", out)

    def test_doppel_bak_folder_is_found_and_never_exported(self):
        bak = self.proj / ".doppel.bak"
        bak.mkdir()
        (bak / "config.json").write_text(json.dumps({"sensitive_terms": ["Kestrelwood"]}), encoding="utf-8")
        code, out = self.run_cli("init", str(self.proj))
        self.assertIn(".doppel.bak", out)
        rep = Project(self.proj).export()
        self.assertFalse(any(".doppel.bak" in t for _, t in rep.files))

    def test_restore_without_backup_fails(self):
        code, out = self.run_cli("init", str(self.proj), "--restore")
        self.assertNotEqual(code, 0)
        self.assertIn("no previous config", out)


if __name__ == "__main__":
    unittest.main()
