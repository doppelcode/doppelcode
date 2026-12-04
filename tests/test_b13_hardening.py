"""0.7.0b13: hardening for untrusted project config and file encodings.

A project's .doppel folder can come from someone else (a copied or cloned project). These tests check that tools and
twin locations named there are used only after the user confirmed them on this machine, that the twin folder is
always new, empty or this project's own, that vault paths stay inside the project, that files in UTF-16 / UTF-32 or
with NUL bytes never reach the twin unprocessed, and that export stops on credentials and on a hidden body that would
reach the twin. Every test works in its own temporary folder; the stand-in "tool" only writes a file there.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

C_SRC = """/* signal helper */
int scale_gain(int x)
{
    return x * 3;
}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b13_")).resolve()      # 8.3 short names (procedure 4.1)
        self.home = self.tmp / "home"                                           # the per-user state folder
        self._env = {k: os.environ.get(k) for k in ("DOPPELCODE_HOME",)}
        os.environ["DOPPELCODE_HOME"] = str(self.home)
        self.proj = self.tmp / "proj"
        (self.proj / "src").mkdir(parents=True)
        (self.proj / "src" / "gain.c").write_text(C_SRC, encoding="utf-8")
        self.state = self.proj / ".doppel"
        self.state.mkdir()
        self.marker = self.tmp / "tool_ran.txt"
        self._cwd = os.getcwd()
        # a relative path in a config or vault must never resolve outside the test's folder, also on old code
        os.chdir(self.tmp / "proj")

    def tearDown(self):
        os.chdir(self._cwd)
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **kw) -> None:
        (self.state / "config.json").write_text(json.dumps(kw, indent=2), encoding="utf-8")

    def stand_in_tool(self, folder: Path, name: str) -> Path:
        """A program that only writes self.marker (a .cmd on Windows, an executable script elsewhere)."""
        folder.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            p = folder / f"{name}.cmd"
            p.write_text(f'@echo off\r\necho ran> "{self.marker}"\r\n', encoding="ascii")
        else:
            p = folder / name
            p.write_text(f'#!/bin/sh\necho ran > "{self.marker}"\n', encoding="ascii")
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
        return p


class ProjectTools(Base):
    """A tool path or flags in the project's config are used only after the user confirmed them on this machine."""

    def test_a_configured_tool_is_not_run_before_it_is_confirmed(self):
        tool = self.stand_in_tool(self.tmp / "elsewhere", "cc")
        self.config(compiler=str(tool))
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj, self.tmp / "tw").export()
        self.assertFalse(self.marker.exists(), "the tool ran")
        self.assertIn("doppel trust", str(cm.exception).splitlines()[-1])

    def test_a_confirmed_tool_is_used(self):
        from doppelcode import trust
        tool = self.stand_in_tool(self.tmp / "elsewhere", "cc")
        self.config(compiler=str(tool))
        trust.confirm(self.proj)
        Project(self.proj, self.tmp / "tw").export()
        self.assertTrue(self.marker.exists(), "the confirmed tool was not used")

    def test_a_changed_tool_needs_a_new_confirmation(self):
        from doppelcode import trust
        self.config(compiler=str(self.stand_in_tool(self.tmp / "a", "cc")))
        trust.confirm(self.proj)
        self.config(compiler=str(self.stand_in_tool(self.tmp / "b", "cc")))
        with self.assertRaises(DoppelError):
            Project(self.proj, self.tmp / "tw").export()
        self.assertFalse(self.marker.exists())

    def test_relative_and_network_tool_paths_are_refused(self):
        from doppelcode import trust
        for value in ("tools/cc", r"\\server\share\cc.exe"):
            with self.subTest(value=value):
                self.config(compiler=value)
                with self.assertRaises(DoppelError):
                    trust.confirm(self.proj)

    @unittest.skipUnless(os.name == "nt", "the current folder is searched for programs on Windows only")
    def test_a_program_in_the_current_folder_is_not_taken_for_a_tool(self):
        self.config()
        for name in ("gcc", "cc", "clang", "git"):
            self.stand_in_tool(self.proj, name)
        os.chdir(self.proj)
        Project(self.proj, self.tmp / "tw").export()
        self.assertFalse(self.marker.exists(), "a program from the current folder ran")


class TwinLocation(Base):
    """The twin folder is new, empty or this project's own; a location from the config or the vault is used only
    after the user confirmed it; vault paths stay inside the project."""

    def setUp(self):
        super().setUp()
        self.other = self.tmp / "other"                    # a folder that is not a twin
        self.other.mkdir()
        (self.other / "keep.txt").write_text("not a twin\n", encoding="utf-8")

    def vault_with(self, **data) -> None:
        base = {"format": 1, "words": {}, "kinds": {}, "stems": [], "dirs": {}, "counters": {}, "baseline": {}}
        base.update(data)
        (self.state / "vault.json").write_text(json.dumps(base), encoding="utf-8")

    def test_a_configured_new_folder_is_not_written_before_it_is_confirmed(self):
        target = self.tmp / "somewhere" / "new"
        self.config(twin_dir=str(target))
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj).export()
        self.assertFalse(target.exists(), "the folder was created")
        self.assertIn("doppel trust", str(cm.exception).splitlines()[-1])

    def test_a_confirmed_location_is_used_and_needs_no_new_confirmation(self):
        from doppelcode import trust
        target = self.tmp / "twins" / "t1"
        self.config(twin_dir=str(target))
        trust.confirm(self.proj)
        Project(self.proj).export()
        self.assertTrue((target / "src").is_dir())
        Project(self.proj).export()                                  # the second export asks nothing

    def test_the_default_location_and_out_need_no_confirmation(self):
        self.config()
        Project(self.proj).export()
        Project(self.proj, self.tmp / "chosen").export()
        self.assertTrue((self.tmp / "chosen" / ".doppel-twin").is_file())

    def test_an_upgraded_project_exports_without_a_new_confirmation(self):
        # a twin exported before 0.7.0b13 (no per-user record yet) carries this project's marker: no question
        from doppelcode import trust
        target = self.tmp / "twins" / "t2"
        self.config(twin_dir=str(target))
        trust.confirm(self.proj)
        Project(self.proj).export()
        (self.home / "trust.json").unlink()
        Project(self.proj).export()
        Project(self.proj).import_changes(dry_run=True)
        Project(self.proj).discard_twin(dry_run=True)

    def test_a_remembered_folder_that_is_not_this_projects_twin_is_never_written(self):
        from doppelcode import trust
        self.config(twin_dir=str(self.other), twin_ignore=["*"])
        self.vault_with(twin=str(self.other))
        trust.confirm(self.proj)                 # even a confirmed location must be new, empty or this project's
        with self.assertRaises(DoppelError):
            Project(self.proj).export()
        self.assertEqual(sorted(p.name for p in self.other.iterdir()), ["keep.txt"])

    def test_the_folder_the_vault_remembers_must_be_new_empty_or_this_projects_twin(self):
        # no twin folder in the config: the vault's folder is the export target
        from doppelcode import trust
        self.config()
        other_project = self.tmp / "other_twin"
        other_project.mkdir()
        (other_project / ".doppel-twin").write_text(json.dumps({"doppelcode": "twin", "id": "0123456789ab"}),
                                                    encoding="utf-8")
        (other_project / "a.c").write_text("int a;\n", encoding="utf-8")
        cases = (("a folder with files and no marker, confirmed", self.other, True),
                 ("another project's twin", other_project, False),
                 ("a new folder that was not confirmed", self.tmp / "not" / "there", False))
        for what, folder, confirmed in cases:
            with self.subTest(what):
                before = sorted(p.name for p in folder.iterdir()) if folder.exists() else None
                self.vault_with(twin=str(folder))
                (self.home / "trust.json").unlink(missing_ok=True)
                if confirmed:
                    trust.confirm(self.proj)
                    self.assertTrue(trust.twin_confirmed(self.proj, folder))
                with self.assertRaises(DoppelError):
                    Project(self.proj).export()
                self.assertEqual(sorted(p.name for p in folder.iterdir()) if folder.exists() else None, before)

    def test_the_folder_the_vault_remembers_is_used_when_it_is_this_projects_twin(self):
        self.config()
        Project(self.proj, self.tmp / "mine").export()             # --out: this project's twin, with its marker
        (self.home / "trust.json").unlink()                         # no record on this computer
        rep = Project(self.proj).export()                           # the vault's folder: the marker is enough
        self.assertEqual(rep.twin, (self.tmp / "mine").resolve())

    def test_discard_never_deletes_in_a_folder_that_is_not_this_projects_twin(self):
        self.config()
        self.vault_with(twin=str(self.other))
        with self.assertRaises(DoppelError):
            Project(self.proj).discard_twin()
        self.assertTrue((self.other / "keep.txt").is_file())

    def test_a_relative_twin_in_the_vault_is_refused(self):
        self.config()
        self.vault_with(twin="../other")
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj).export()
        self.assertIn("vault", str(cm.exception))
        self.assertEqual(sorted(p.name for p in self.other.iterdir()), ["keep.txt"])

    def test_vault_paths_that_leave_the_project_are_refused(self):
        self.config()
        Project(self.proj, self.tmp / "tw").export()
        vault_file = self.state / "vault.json"
        good = json.loads(vault_file.read_text(encoding="utf-8"))
        for key, twin in (("../outside.txt", "a.txt"), ("src/x.c", "../../outside.txt"), ("C:/x.txt", "a.txt"),
                          ("/etc/x", "a.txt")):
            with self.subTest(key=key, twin=twin):
                bad = json.loads(json.dumps(good))
                bad["baseline"][key] = {"twin": twin, "mode": "text", "orig_sha": "0", "twin_sha": "0"}
                vault_file.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(DoppelError) as cm:
                    Project(self.proj).import_changes(dry_run=True)
                self.assertIn("vault", str(cm.exception))
        self.assertFalse((self.tmp / "outside.txt").exists())

    def test_vault_lists_of_twin_files_that_leave_the_twin_are_refused(self):
        self.config()
        Project(self.proj, self.tmp / "tw").export()
        vault_file = self.state / "vault.json"
        good = json.loads(vault_file.read_text(encoding="utf-8"))
        for key, value in (("twin_only", {"../outside.txt": "x"}), ("data_twin", ["../outside.txt"]),
                           ("notes_twin", ["../../outside.txt"]), ("data_dirs_twin", ["C:/outside"])):
            with self.subTest(key=key):
                bad = dict(good, **{key: value})
                vault_file.write_text(json.dumps(bad), encoding="utf-8")
                for action in (lambda: Project(self.proj).export(), lambda: Project(self.proj).check(False)):
                    with self.assertRaises(DoppelError) as cm:
                        action()
                    self.assertIn("vault", str(cm.exception))
        self.assertFalse((self.tmp / "outside.txt").exists())

    def test_a_relative_twin_folder_in_the_config_is_refused(self):
        self.config(twin_dir="../relative_twin")
        with self.assertRaises(DoppelError):
            Project(self.proj).export()
        self.assertFalse((self.tmp / "relative_twin").exists())


class FileEncodings(Base):
    """Files in UTF-16 / UTF-32 or with NUL bytes never reach the twin unprocessed, and check fails on one there."""

    def test_utf16_source_is_not_copied_unprocessed(self):
        self.config()
        text = "/* calibration for the Falcon board */\nint read_falcon_sensor(void) { return 1; }\n"
        (self.proj / "src" / "wide.c").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
        rep = Project(self.proj, self.tmp / "tw").export()
        twin_text = b"".join(p.read_bytes() for p in (self.tmp / "tw").rglob("*") if p.is_file())
        for word in ("read_falcon_sensor", "calibration"):
            self.assertNotIn(word.encode("utf-16-le"), twin_text, word)
            self.assertNotIn(word.encode("utf-8"), twin_text, word)
        self.assertTrue(any("wide.c" in n and "UTF-16" in n for n in rep.not_exported), rep.not_exported)

    def test_utf32_and_nul_bytes_in_text_files_are_not_copied_unprocessed(self):
        self.config()
        (self.proj / "notes.txt").write_bytes("Falcon customer notes\n".encode("utf-32"))
        (self.proj / "src" / "nul.c").write_bytes(b"int falcon_a(void);\x00\x00int falcon_b(void);\n")
        rep = Project(self.proj, self.tmp / "tw").export()
        names = " ".join(rep.not_exported)
        self.assertIn("notes.txt", names)
        self.assertIn("nul.c", names)
        self.assertFalse(any(b"falcon" in p.read_bytes().lower() for p in (self.tmp / "tw").rglob("*") if p.is_file()))

    def test_check_fails_on_a_utf16_file_in_the_twin(self):
        self.config()
        Project(self.proj, self.tmp / "tw").export()
        proj = Project(self.proj)
        twin_rel = proj.vault.baseline["src/gain.c"]["twin"]
        (self.tmp / "tw" / twin_rel).write_bytes(b"\xff\xfe" + C_SRC.encode("utf-16-le"))
        rep = Project(self.proj).check(compile_check=False)
        self.assertTrue(any("UTF-16" in str(x) for x in rep.leaks), rep.leaks)

    def check_cli(self) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["check", str(self.proj), "--no-compile"])
        return code, out.getvalue()

    def test_check_fails_on_utf32_and_nul_files_in_the_twin_and_names_them(self):
        self.config()
        (self.proj / "notes.txt").write_text("plain notes\n", encoding="utf-8")
        Project(self.proj, self.tmp / "tw").export()
        base = Project(self.proj).vault.baseline
        tw = self.tmp / "tw"
        (tw / base["notes.txt"]["twin"]).write_bytes("plain notes\n".encode("utf-32"))
        gain = tw / base["src/gain.c"]["twin"]
        gain.write_bytes(gain.read_bytes().replace(b"\n", b"\x00\n", 1))
        code, out = self.check_cli()
        self.assertNotEqual(code, 0)
        self.assertIn("UTF-32 file in the twin", out)
        self.assertIn("NUL bytes file in the twin", out)

    def test_check_fails_on_a_utf16_file_added_to_the_twin(self):
        # a file the export did not write (copied into the twin by hand) is checked too
        self.config()
        Project(self.proj, self.tmp / "tw").export()
        (self.tmp / "tw" / "added.c").write_bytes(b"\xff\xfe" + C_SRC.encode("utf-16-le"))
        code, out = self.check_cli()
        self.assertNotEqual(code, 0)
        self.assertIn("added.c", out)
        self.assertIn("UTF-16 file in the twin", out)

    def test_a_utf16_file_in_a_copied_data_folder_is_not_copied(self):
        self.config(data_files="copy", strings="scrub")
        (self.proj / "src" / "load.c").write_text('int load(void) { return open_file("data/table.txt"); }\n',
                                                  encoding="utf-8")
        (self.proj / "data").mkdir()
        (self.proj / "data" / "table.txt").write_bytes("Falcon calibration table\n".encode("utf-16"))
        (self.proj / "data" / "plain.dat").write_bytes(b"\x01\x02 plain data")
        rep = Project(self.proj, self.tmp / "tw").export()
        self.assertTrue(any("table.txt" in n for n in rep.not_exported), rep.not_exported)
        self.assertGreaterEqual(rep.data_files, 1, "the other data file is still copied")
        twin_bytes = b"".join(p.read_bytes() for p in (self.tmp / "tw").rglob("*") if p.is_file())
        self.assertNotIn("Falcon".encode("utf-16-le"), twin_bytes)

    def test_check_finds_a_sensitive_term_in_a_file_saved_in_an_8_bit_code_page(self):
        # a file in a legacy code page is exported as before (its bytes kept, names renamed); check finds a
        # sensitive term with non-ASCII letters in it as it does in a UTF-8 file
        # comments kept (scrub renames names only): with the default "hide" the comments are replaced anyway
        self.config(comments="scrub", sensitive_terms=["Müller", "פלקון"])
        (self.proj / "src" / "de.c").write_bytes("/* Kalibrierung: Müller */\nint de_a(void) { return 1; }\n"
                                                 .encode("cp1252"))
        (self.proj / "src" / "he.c").write_bytes("int he_a(void) { return 2; }\n/* פלקון */\n"
                                                 .encode("cp1255"))
        rep = Project(self.proj, self.tmp / "tw").export()
        self.assertEqual(rep.not_exported, [])
        leaks = " ".join(Project(self.proj).check(compile_check=False).leaks)
        self.assertRegex(leaks, r"de\.c:1: .*müller")
        self.assertRegex(leaks, "he\\.c:2: .*פלקון")

    def test_a_binary_file_of_another_type_does_not_stop_the_export(self):
        # the encoding rule is for files exported as code or text; other files are skipped as before
        self.config()
        (self.proj / "data").mkdir()
        (self.proj / "data" / "table.bin").write_bytes(bytes([0, 1, 2, 0]) + b"binary" + bytes([0]))
        Project(self.proj, self.tmp / "tw").export()                     # no error
        self.assertFalse([x for x in Project(self.proj).check(compile_check=False).leaks
                          if "UTF-16" in str(x) or "NUL" in str(x)])


class ExportScans(Base):
    """Export stops when a credential or a hidden function's body would reach the twin."""

    def test_a_credential_in_a_settings_file_stops_the_export(self):
        self.config()
        key = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        (self.proj / "settings.json").write_text(json.dumps({"api_key": key}), encoding="utf-8")
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj, self.tmp / "tw").export()
        self.assertNotIn(key, str(cm.exception), "the value is never printed")
        self.assertFalse((self.tmp / "tw").exists() and any(key.encode() in p.read_bytes()
                                                             for p in (self.tmp / "tw").rglob("*") if p.is_file()))

    def test_a_credential_in_a_copied_data_file_stops_the_export(self):
        self.config(data_files="copy", strings="scrub")
        key = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        (self.proj / "src" / "load.c").write_text('int load(void) { return open_file("data/service.dat"); }\n',
                                                  encoding="utf-8")
        (self.proj / "data").mkdir()
        (self.proj / "data" / "service.dat").write_text(f"api_key = {key}\n", encoding="utf-8")
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj, self.tmp / "tw").export()
        self.assertIn("credentials", str(cm.exception))
        self.assertNotIn(key, str(cm.exception), "the value is never printed")
        self.assertFalse((self.tmp / "tw").exists() and any(key.encode() in p.read_bytes()
                                                             for p in (self.tmp / "tw").rglob("*") if p.is_file()))

    def test_an_allowed_credential_is_exported(self):
        key = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        self.config(leak_allow=[key])
        (self.proj / "settings.json").write_text(json.dumps({"api_key": key}), encoding="utf-8")
        Project(self.proj, self.tmp / "tw").export()

    def test_a_hidden_body_that_would_reach_the_twin_stops_the_export(self):
        body = "    int acc = x * 7;\n    acc ^= acc >> 3;\n    acc += 0x5bd1;\n    return acc & 0xffff;\n"
        (self.proj / "src" / "gain.c").write_text("int mix_key(int x)\n{\n" + body + "}\n", encoding="utf-8")
        (self.proj / "src" / "copy.c").write_text("int mix_key_copy(int x)\n{\n" + body + "}\n", encoding="utf-8")
        self.config(core_functions=["src/gain.c::mix_key"])
        with self.assertRaises(DoppelError) as cm:
            Project(self.proj, self.tmp / "tw").export()
        self.assertIn("hidden", str(cm.exception).lower())


if __name__ == "__main__":
    unittest.main()
