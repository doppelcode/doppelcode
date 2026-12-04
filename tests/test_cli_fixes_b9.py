"""DoppelCode 0.7.0b9: the CLI fixes of task 1.64 (copied / moved projects, the twin_base check, .doppel next to
.cobf, the twin_ prefix, author lines and sensitive terms from init, name parts in source comments and strings,
the --help wording)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# export through the CLI keeps a config backup in the per-user folder: a temporary one in tests
os.environ.setdefault("DOPPELCODE_HOME", __import__("tempfile").mkdtemp(prefix="doppel_home_"))

from doppelcode import cli  # noqa: E402
from doppelcode.config import state_dir_name  # noqa: E402
from doppelcode.project import DoppelError, Project, author_of, same_path  # noqa: E402

PY = ('GAIN = 0.973\n\n\ndef scale(x):\n    """Scale."""\n    return x * GAIN\n\n\n'
      'def detect(x):\n    return scale(x) > 1.5\n')


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as e:          # --help
            code = e.code
    return code, out.getvalue(), err.getvalue()


def tree(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


class Base(unittest.TestCase):
    def setUp(self):
        # resolved: on Windows the temp folder may be an 8.3 short name (RUNNER~1 on GitHub Actions), and
        # DoppelCode reports the long one
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b9_")).resolve()
        self.orig, self.twin = self.tmp / "p", self.tmp / "tw"
        self.orig.mkdir()
        (self.orig / "m.py").write_text(PY, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # these tests were written for the 0.7.0b9 defaults: comments scrub, build names kept (0.7.0b10 changed both)
    B9 = {"comments": "scrub", "build_names": "keep"}

    def config(self, root: Path, **values) -> None:
        values = {**self.B9, **values}
        (root / ".doppel").mkdir(exist_ok=True)
        (root / ".doppel" / "config.json").write_text(json.dumps(values), encoding="utf-8")


class CopiedProjectTests(Base):
    """Item 1: a project copied with its .doppel folder must not share the other project's twin."""

    def test_copy_gets_its_own_twin(self):
        Project(self.orig, self.twin).export()
        before = tree(self.twin)
        copy = self.tmp / "copy"
        shutil.copytree(self.orig, copy)
        proj = Project(copy)
        self.assertEqual(proj.copy_of, str(self.orig))
        with self.assertRaisesRegex(DoppelError, "copy of"):
            Project(copy).check(compile_check=False)
        with self.assertRaisesRegex(DoppelError, "copy of"):
            Project(copy).import_changes()
        proj = Project(copy)
        rep = proj.export()
        self.assertNotEqual(os.path.normcase(str(rep.twin)), os.path.normcase(str(self.twin)))
        self.assertTrue(rep.twin.name.startswith("twin_"), rep.twin)
        self.assertTrue(any("is a copy of" in n for n in proj.auto_notes), proj.auto_notes)
        self.assertEqual(tree(self.twin), before)                   # the source project's twin is untouched
        again = Project(copy)
        self.assertIsNone(again.copy_of)
        self.assertEqual(again.twin, rep.twin)
        self.assertEqual(again.check(compile_check=False).roundtrip_failures, [])
        self.assertIsNone(Project(self.orig).copy_of)               # the source project is not affected
        self.assertEqual(Project(self.orig).twin, self.twin)

    def test_moved_project_keeps_its_twin(self):
        Project(self.orig, self.twin).export()
        moved = self.tmp / "moved"
        self.orig.rename(moved)
        from doppelcode import trust
        trust.confirm(moved)            # b13: after a move, the twin folder is confirmed once (doppel trust)
        proj = Project(moved)
        self.assertEqual(proj.moved_from, str(self.orig))
        self.assertEqual(proj.twin, self.twin)
        proj.check(compile_check=False)
        proj.export()
        self.assertTrue(any("moved from" in n for n in proj.auto_notes), proj.auto_notes)
        self.assertIsNone(Project(moved).moved_from)                # recorded: no note next time

    def test_cli_export_prints_the_copy_note(self):
        Project(self.orig, self.twin).export()
        copy = self.tmp / "copy"
        shutil.copytree(self.orig, copy)
        code, out, err = run_cli(["check", str(copy), "--no-compile"])
        self.assertEqual(code, 2)
        self.assertIn("copy of", err)
        code, out, _ = run_cli(["export", str(copy)])
        self.assertEqual(code, 0)
        self.assertIn("is a copy of", out)


class TwinBaseTests(Base):
    """Item 2: import refuses when a snapshot in .doppel/twin_base changed."""

    def test_edited_snapshot_refused(self):
        Project(self.orig, self.twin).export()
        twin_rel = Project(self.orig).vault.baseline["m.py"]["twin"]
        tw = self.twin / twin_rel
        tw.write_bytes(tw.read_bytes() + b"\n\ndef added():\n    return 1\n")
        snap = self.orig / ".doppel" / "twin_base" / twin_rel
        self.assertTrue(snap.is_file())
        snap.write_bytes(tw.read_bytes())               # an agent makes the edit look like the old state
        with self.assertRaisesRegex(DoppelError, "twin_base") as ctx:
            Project(self.orig).import_changes()
        self.assertIn(twin_rel, str(ctx.exception))
        with self.assertRaises(DoppelError):
            Project(self.orig).import_changes(preview=self.tmp / "preview")
        snap.unlink()                                   # the fix the message gives
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.changed, ["m.py"])
        self.assertIn("def added", (self.orig / "m.py").read_text(encoding="utf-8"))

    def test_snapshots_match_after_export_and_import(self):
        Project(self.orig, self.twin).export()
        twin_rel = Project(self.orig).vault.baseline["m.py"]["twin"]
        tw = self.twin / twin_rel
        tw.write_bytes(tw.read_bytes() + b"\n# done\n")
        Project(self.orig).import_changes()
        proj = Project(self.orig)
        snap = (self.orig / ".doppel" / "twin_base" / twin_rel).read_bytes()
        self.assertEqual(hashlib.sha256(snap).hexdigest(), proj.vault.baseline["m.py"]["twin_sha"])
        proj.import_changes()                           # nothing changed: no refusal


class StateFolderTests(Base):
    """Item 3: .doppel and .cobf in one project: the one with the vault is used, with a warning."""

    def test_cobf_vault_wins_over_an_empty_doppel(self):
        (self.orig / ".cobf").mkdir()
        Project(self.orig, self.twin).export()
        self.assertTrue((self.orig / ".cobf" / "vault.json").is_file())
        code, out, err = run_cli(["init", str(self.orig)])    # init after the copy: writes next to the vault
        self.assertIn(".cobf", out)
        self.assertFalse((self.orig / ".doppel").exists())
        self.config(self.orig, comments="hide")               # a .doppel folder without a vault
        self.assertEqual(state_dir_name(self.orig), ".cobf")
        code, out, err = run_cli(["check", str(self.orig), "--no-compile"])
        self.assertIn("both .doppel and .cobf", err)
        self.assertIn("uses .cobf (it has the vault)", err)
        code, out, err = run_cli(["init", str(self.orig)])
        self.assertIn(str(Path(".cobf") / "config.json"), out)

    def test_both_with_vault_use_doppel(self):
        (self.orig / ".cobf").mkdir()
        Project(self.orig, self.twin).export()
        shutil.copytree(self.orig / ".cobf", self.orig / ".doppel")
        self.assertEqual(state_dir_name(self.orig), ".doppel")
        _, _, err = run_cli(["check", str(self.orig), "--no-compile"])
        self.assertIn("uses .doppel", err)


class TwinPrefixTests(Base):
    """Item 4: new default twins are twin_<hash>; obf_<hash> twins keep working."""

    def tag(self) -> str:
        return hashlib.sha1(str(self.orig.resolve()).lower().encode()).hexdigest()[:6]

    def test_new_default_is_twin_prefix(self):
        rep = Project(self.orig).export()
        self.assertEqual(rep.twin.name, f"twin_{self.tag()}")

    def test_existing_obf_folder_is_used(self):
        old = self.orig.parent / f"obf_{self.tag()}"
        old.mkdir()
        self.assertEqual(Project(self.orig).twin, old)

    def test_remembered_obf_twin_is_kept(self):
        old = self.tmp / "obf_123abc"
        Project(self.orig, old).export()
        self.assertEqual(Project(self.orig).twin, old)


def short_path(p: Path) -> str | None:
    """The 8.3 short form of an existing path, or None where there is none (not Windows, 8.3 names disabled)."""
    if sys.platform != "win32":
        return None
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(p), buf, len(buf)):
        return None
    return buf.value if buf.value.lower() != str(p).lower() else None


class ShortPathTests(Base):
    """A project (and its twin) reached by its 8.3 short name is the same project: no copy, no move."""

    def setUp(self):
        super().setUp()
        self.long = self.tmp / "Long Project Folder"
        self.long.mkdir()
        (self.long / "m.py").write_text(PY, encoding="utf-8")
        self.short = short_path(self.long)
        if not self.short:
            self.skipTest("no 8.3 short names here (not Windows, or disabled on this volume)")
        self.twin = self.tmp / "Long Twin Folder"

    def assert_same_project(self, *spellings: str) -> None:
        for s in spellings:
            proj = Project(s)
            self.assertIsNone(proj.copy_of, s)
            self.assertIsNone(proj.moved_from, s)
            self.assertEqual(proj.root, self.long)
            self.assertTrue(same_path(proj.twin, self.twin), (s, proj.twin))

    def test_short_and_long_are_one_project(self):
        code, out, err = run_cli(["export", self.short, "--out", str(self.twin)])
        self.assertEqual(code, 0, err)
        self.assertNotIn("copy", out + err)
        self.assert_same_project(self.short, str(self.long))
        twin_rel = Project(self.long).vault.baseline["m.py"]["twin"]
        tw = self.twin / twin_rel
        tw.write_bytes(tw.read_bytes() + b"\n\ndef added():\n    return 1\n")
        code, out, err = run_cli(["check", str(self.long), "--no-compile"])
        self.assertNotIn("copy", out + err)
        self.assertNotIn("moved", out + err)
        self.assertIn("round trip:  OK", out)
        code, out, err = run_cli(["import", self.short])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("copy", out + err)
        self.assertIn("def added", (self.long / "m.py").read_text(encoding="utf-8"))
        code, out, err = run_cli(["export", str(self.long)])            # the remembered twin, by its other name
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("copy", out + err)
        self.assertNotIn("moved", out + err)
        self.assert_same_project(self.short, str(self.long))

    def test_vault_with_short_paths(self):
        """A vault that stored the 8.3 spellings (another tool, an older version) still means this project."""
        Project(self.long, self.twin).export()
        vault_file = self.long / ".doppel" / "vault.json"
        data = json.loads(vault_file.read_text(encoding="utf-8"))
        data["project"], data["twin"] = self.short, short_path(self.twin)
        self.assertTrue(data["twin"])
        vault_file.write_text(json.dumps(data), encoding="utf-8")
        self.assert_same_project(self.short, str(self.long))
        self.assertEqual(Project(self.long).twin, self.twin)             # resolved to the long form
        rep = Project(self.long).export()                                # not "not created by DoppelCode"
        self.assertEqual(rep.twin, self.twin)
        self.assertEqual(Project(self.long).check(compile_check=False).roundtrip_failures, [])


class InitTermsTests(Base):
    """Item 7: init prefills sensitive_terms with the OS user name and git user.name."""

    def git_env(self, name: str) -> dict:
        cfg = self.tmp / "gitconfig"
        cfg.write_text(f"[user]\n\tname = {name}\n", encoding="utf-8")
        return {"GIT_CONFIG_GLOBAL": str(cfg), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(self.tmp)}

    def test_prefilled_from_user_and_git(self):
        if not shutil.which("git"):
            self.skipTest("git not installed")
        with mock.patch("getpass.getuser", return_value="tester9"), mock.patch.dict(os.environ, self.git_env("Ann Example")):
            code, out, _ = run_cli(["init", str(self.orig)])
        self.assertEqual(code, 0)
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        # "Ann" (3 letters) is added too and matched as a whole word only
        self.assertEqual(cfg["sensitive_terms"], ["tester9", "Ann Example", "Ann", "Example"])
        self.assertIn("note: matched as whole words only", out)
        self.assertIn("Ann", out.split("note:")[1])

    def test_three_letter_user_name_added(self):
        with mock.patch("getpass.getuser", return_value="ted"), mock.patch("doppelcode.cli._which", return_value=None):
            _, out, _ = run_cli(["init", str(self.orig)])
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sensitive_terms"], ["ted"])
        self.assertIn("whole words", out)

    def test_existing_config_not_changed(self):
        self.config(self.orig, sensitive_terms=["mine"])
        with mock.patch("getpass.getuser", return_value="tester9"), mock.patch("doppelcode.cli._which", return_value=None):
            _, out, _ = run_cli(["init", str(self.orig)])
        self.assertIn("not changed", out)
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["sensitive_terms"], ["mine"])


class AuthorLineTests(Base):
    """Item 7: check flags Author / Created by / Copyright lines, grouped by name, with a leak_allow suggestion."""

    def test_parser(self):
        cases = {
            "/* Author: Tom Example */": "Tom Example",
            " * Copyright (C) 1998 - 2024, Jane Example, <jane@example.com>, et al.": "Jane Example",
            "/* Copyright (c) 2001-2011 Example.Org Foundation */": "Example.Org Foundation",
            "// Copyright (c) Example Corp. All rights reserved.": "Example Corp",
            "# Written by Jean-Paul Example.": "Jean-Paul Example",
            ' * @author Sam Example': "Sam Example",
            '__author__ = "Ann Example"': "Ann Example",
            "// the author of this loop": None,
            "Copyright notice is in LICENSE": None,
            " Created on: 2020-01-01": None,
        }
        for line, who in cases.items():
            self.assertEqual(author_of(line), who, line)

    def test_check_groups_and_suggests(self):
        header = "# Copyright (c) 2024 Acme Widgets\n"
        (self.orig / "m.py").write_text("# Author: Jane Example\n" + header + PY, encoding="utf-8")
        for n in range(3):
            (self.orig / f"util{n}.py").write_text(header + f"def helper{n}(x):\n    return x + {n}\n", encoding="utf-8")
        self.config(self.orig)
        Project(self.orig, self.twin).export()
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual(len(rep.author_lines["Acme Widgets"]), 4)
        self.assertEqual(len(rep.author_lines["Jane Example"]), 1)
        self.assertEqual(rep.leak_allow_suggestion, ["Acme Widgets", "Jane Example"])
        code, out, _ = run_cli(["check", str(self.orig), "--no-compile"])
        self.assertEqual(code, 1)
        self.assertIn("'Acme Widgets': 4 line(s)", out)
        self.assertEqual(out.count("Acme Widgets"), 2)       # one group line and the suggestion, not 4 lines
        self.assertIn('"leak_allow": ["Acme Widgets", "Jane Example"]', out)
        self.assertIn('"comments": "hide"', out)
        self.config(self.orig, leak_allow=["Acme Widgets", "Jane Example"])
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual(rep.author_lines, {})
        self.config(self.orig, comments="hide")
        Project(self.orig).export()
        self.assertEqual(Project(self.orig).check(compile_check=False).author_lines, {})


class SourceNamePartTests(Base):
    """Item 10: parts of real names in comments and strings of source files are leaks."""

    def falcon(self) -> Path:
        dest = self.tmp / "aes_project"
        shutil.copytree(ROOT / "samples" / "aes_project", dest)
        self.config(dest)
        return dest

    def test_falcon_sample_default_config(self):
        proj = self.falcon()
        Project(proj, self.tmp / "falcon_twin").export()
        rep = Project(proj).check(compile_check=False)
        text = "\n".join(rep.leaks)
        self.assertRegex(text, r"src/main\.c:1: .*name part 'falcon' in Falcon")              # Falcon link self-test
        self.assertRegex(text, r"src/main\.c:8: .*name part 'falcon' in Falcon")              # Falcon telemetry frame
        self.assertRegex(text, r"src/main\.c:54: .*name part 'falcon' in FalconLinkKey01")
        self.assertRegex(text, r"include/mod_0001\.h:2: .*'falcon'")                          # Falcon Radio Systems
        self.assertGreater(rep.source_name_parts, 0)
        self.assertNotIn("'link' in link", "\n".join(l for l in rep.leaks if not l.startswith("Makefile")))
        _, out, _ = run_cli(["check", str(proj), "--no-compile"])
        self.assertIn('"comments": "hide"', out)
        self.assertIn("--build-names rename", out)

    def test_falcon_fix_passes(self):
        proj = self.falcon()
        Project(proj, self.tmp / "falcon_twin").export()
        code, _, _ = run_cli(["export", str(proj), "--comments", "hide", "--strings", "hide", "--build-names", "rename"])
        self.assertEqual(code, 0)
        self.assertEqual(Project(proj).check(compile_check=False).leaks, [])

    def test_python_docstring_and_string(self):
        (self.orig / "m.py").write_text(
            'def goertzel_detect(x):\n    """Goertzel bank, see the Goertzel paper."""\n    return x\n\n\n'
            'def goertzel_power(x):\n    label = "goertzel-v2 output"\n    return goertzel_detect(x)\n',
            encoding="utf-8")
        Project(self.orig, self.twin).export()
        rep = Project(self.orig).check(compile_check=False)
        lines = {l.split(":")[1] for l in rep.leaks if "'goertzel'" in l}
        self.assertEqual(lines, {"2", "7"})


LIGHT = ("# Light sensor driver\ndef light_init(x):\n    return x\n\n\n"
         "def light_read(x):\n    return light_init(x)\n")


def translate_warnings(project: Path, text: str) -> list[dict]:
    """translate --json writes bytes to sys.stdout.buffer; the real git user.name is kept out."""
    out = io.BytesIO()
    fake_out = io.TextIOWrapper(out, encoding="utf-8")
    with mock.patch("sys.stdout", new=fake_out), redirect_stderr(io.StringIO()), \
            mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
        cli.main(["translate", str(project), "--to-twin", "--text", text, "--json"])
    fake_out.flush()
    return json.loads(out.getvalue().decode("utf-8"))["warnings"]


def leak_kinds(rep, kind: str) -> list[tuple[str, int]]:
    return [(rel, line) for rel, line, items in rep.leak_items if any(k == kind for k, _ in items)]


class OwnWordsTests(Base):
    """b9 follow-up 1: sensitive_terms and the project's own name never get the common-English exemption."""

    def light_project(self, folder: str, **cfg) -> Path:
        root = self.tmp / folder
        root.mkdir()
        (root / "m.py").write_text(LIGHT, encoding="utf-8")
        self.config(root, **cfg)
        Project(root, self.tmp / f"{folder}_twin").export()
        return root

    @staticmethod
    def part_lines(rep) -> list[str]:
        return [l for l in rep.leaks if "name part 'light'" in l]

    def test_common_word_alone_is_exempt(self):
        root = self.light_project("q")
        self.assertEqual(self.part_lines(Project(root).check(compile_check=False)), [])
        w = [x for x in translate_warnings(root, "Make the light brighter") if x["kind"] == "name_part"]
        self.assertEqual([x["severity"] for x in w], ["info"])

    def test_project_name_is_flagged(self):
        root = self.light_project("light_fw")
        self.assertEqual(len(self.part_lines(Project(root).check(compile_check=False))), 1)
        w = [x for x in translate_warnings(root, "Make the light brighter") if x["kind"] == "name_part"]
        self.assertEqual([x["severity"] for x in w], ["warning"])

    def test_sensitive_term_is_flagged(self):
        root = self.light_project("q", sensitive_terms=["Light"])
        rep = Project(root).check(compile_check=False)
        self.assertEqual(len(self.part_lines(rep)), 1)
        self.assertTrue(leak_kinds(rep, "sensitive term"))
        w = [x for x in translate_warnings(root, "Make the light brighter") if x["kind"] == "name_part"]
        self.assertEqual([x["severity"] for x in w], ["warning"])


class ShortTermTests(Base):
    """b9 follow-up 2: a sensitive term under 4 letters is matched as a whole word only."""

    def test_check_and_translate(self):
        (self.orig / "m.py").write_text("# tested on the board\n# reviewed by Ted\n" + PY, encoding="utf-8")
        self.config(self.orig, sensitive_terms=["ted"])
        Project(self.orig, self.twin).export()
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual(leak_kinds(rep, "sensitive term"), [("m.py", 2)], rep.leaks)   # Ted, not "tested"
        self.assertFalse([x for x in translate_warnings(self.orig, "tested on the board")
                          if x["kind"] == "sensitive_term"])
        self.assertTrue([x for x in translate_warnings(self.orig, "ask Ted about it") if x["kind"] == "sensitive_term"])

    def test_long_terms_still_match_inside_words(self):
        (self.orig / "m.py").write_text("# the acmecorp build\n" + PY, encoding="utf-8")
        self.config(self.orig, sensitive_terms=["acme"])
        Project(self.orig, self.twin).export()
        self.assertEqual(leak_kinds(Project(self.orig).check(compile_check=False), "sensitive term"), [("m.py", 1)])


class BaseHashTests(Base):
    """b9 follow-up 3: an edit to .doppel/base is detected like one to .doppel/twin_base."""

    def ai_edit(self) -> None:
        twin_rel = Project(self.orig).vault.baseline["m.py"]["twin"]
        tw = self.twin / twin_rel
        tw.write_bytes(tw.read_bytes() + b"\n\ndef added():\n    return 1\n")

    def test_edited_base_refused(self):
        Project(self.orig, self.twin).export()
        self.assertIn("base_sha", Project(self.orig).vault.baseline["m.py"])
        self.ai_edit()
        base = self.orig / ".doppel" / "base" / "m.py"
        base.write_bytes(base.read_bytes().replace(b"0.973", b"0.5"))
        before = (self.orig / "m.py").read_bytes()
        with self.assertRaisesRegex(DoppelError, r"base/m\.py") as ctx:
            Project(self.orig).import_changes()
        self.assertIn("doppel-incoming", str(ctx.exception))
        self.assertEqual((self.orig / "m.py").read_bytes(), before)
        base.unlink()                                       # the fix the message gives
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.conflicts, ["m.py"])           # no base: not merged, the AI version goes next to it
        self.assertTrue((self.orig / "m.py.doppel-incoming").is_file())
        self.assertEqual((self.orig / "m.py").read_bytes(), before)

    def test_hash_follows_import(self):
        Project(self.orig, self.twin).export()
        self.ai_edit()
        Project(self.orig).import_changes()
        proj = Project(self.orig)
        base = (self.orig / ".doppel" / "base" / "m.py").read_bytes()
        self.assertEqual(hashlib.sha256(base).hexdigest(), proj.vault.baseline["m.py"]["base_sha"])
        self.ai_edit()
        self.assertEqual(Project(self.orig).import_changes().changed, ["m.py"])

    def test_vault_without_base_hash(self):
        """A vault from before base_sha: not checked (nothing to compare with) until the next export."""
        Project(self.orig, self.twin).export()
        proj = Project(self.orig)
        for b in proj.vault.baseline.values():
            b.pop("base_sha", None)
        proj.vault.save()
        base = self.orig / ".doppel" / "base" / "m.py"
        base.write_bytes(base.read_bytes() + b"# edited\n")
        Project(self.orig).import_changes()
        Project(self.orig).export()
        self.assertIn("base_sha", Project(self.orig).vault.baseline["m.py"])


class HelpWordingTests(unittest.TestCase):
    """Item 11: --help says twin, not obfuscated."""

    def test_help(self):
        for argv in (["--help"], ["export", "--help"]):
            _, out, _ = run_cli(argv)
            self.assertNotIn("obfuscat", out.lower(), argv)
            self.assertIn("twin", out)


if __name__ == "__main__":
    unittest.main()
