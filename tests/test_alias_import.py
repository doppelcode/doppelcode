"""Pilot bugs 5.1 - 5.3: alias-shaped names the AI coins, '#' comment placeholders, build-file leaks."""

from __future__ import annotations

import ast
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import aliascheck  # noqa: E402
from doppelcode.project import AGENT_NOTE_FILES, Project  # noqa: E402

PILOT = ROOT / "pilot"
SAMPLES = ROOT / "samples"
HIDE = {"strings": "hide", "comments": "hide"}


class AliasImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_alias_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ------------------------------------------------------------------------------------
    def pilot_t2(self) -> tuple[Path, Path]:
        """The pilot's aes_t2 project with its own vault (the aliases the T2 answer was written against)."""
        src = PILOT / "orig" / "aes_t2"
        if not (src / ".cobf" / "vault.json").is_file() or not (PILOT / "answers" / "T2_slice.txt").is_file():
            self.skipTest("pilot material not present")
        orig, twin = self.tmp / "aes_t2", self.tmp / "aes_t2_twin"
        shutil.copytree(src, orig)
        (orig / ".cobf" / "config.json").write_text(json.dumps(HIDE))       # pilot vaults were made by cobf
        # b13: the pilot vault was made on another computer: its twin folder is this test's
        vf = orig / ".cobf" / "vault.json"
        v = json.loads(vf.read_text(encoding="utf-8"))
        v["twin"] = str(twin)
        vf.write_text(json.dumps(v), encoding="utf-8")
        Project(orig, twin).export()
        return orig, twin

    def apply_t2_answer(self, twin: Path) -> None:
        """Paste the DeepSeek T2 slice answer the way a developer would: prototype into the header, body
        at the end of the library source (twin names: include/mod_0001.h, src/mod_0001.c)."""
        answer = (PILOT / "answers" / "T2_slice.txt").read_text(encoding="utf-8")
        proto, body = answer.split("\n\n", 1)
        header = twin / "include" / "mod_0001.h"
        text = header.read_text(encoding="utf-8")
        cut = text.rindex("#endif")
        header.write_text(text[:cut] + proto.strip() + "\n\n" + text[cut:], encoding="utf-8")
        source = twin / "src" / "mod_0001.c"
        source.write_text(source.read_text(encoding="utf-8") + "\n" + body, encoding="utf-8")

    @staticmethod
    def tokens(findings: list[str]) -> set[str]:
        return {f.split(": ", 1)[1].split(" ", 1)[0].strip('"') for f in findings}

    # -- 5.3 ------------------------------------------------------------------------------------------
    def test_pilot_t2_answer_is_flagged_not_merged(self):
        orig, twin = self.pilot_t2()
        before = (orig / "src" / "falcon_aes.c").read_bytes()
        self.apply_t2_answer(twin)
        rep = Project(orig).import_changes()
        flagged = self.tokens(rep.alias_open)
        self.assertTrue({"v_0048", "v_0049", "v_0050", "v_0051"} <= flagged, rep.alias_open)
        self.assertIn("fn_0017", flagged)
        self.assertTrue(any("fn_0017" in f and "not in the vault" in f for f in rep.alias_open))
        for silent in ("fn_0002", "T_0001", "v_0003", "v_0004", "v_0006", "M_0002"):
            self.assertNotIn(silent, flagged)                      # plain references map silently
        self.assertEqual(sorted(rep.refused), ["include/falcon_aes.h", "src/falcon_aes.c"])
        self.assertEqual((orig / "src" / "falcon_aes.c").read_bytes(), before)      # nothing merged
        self.assertTrue(Path(rep.review_file).is_file())
        self.assertIn("v_0048", Path(rep.review_file).read_text(encoding="utf-8"))

    def test_pilot_t2_answer_with_renames(self):
        orig, twin = self.pilot_t2()
        self.apply_t2_answer(twin)
        names = {"fn_0017": "falcon_ctr_crypt", "v_0048": "nonce", "v_0049": "input", "v_0050": "length",
                 "v_0051": "output", "v_0052": "counter", "v_0053": "keystream", "v_0054": "offset",
                 "v_0055": "chunk", "v_0056": "i", "v_0057": "k"}
        rep = Project(orig).import_changes(renames=names)
        self.assertEqual(rep.refused, [])
        src = (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        self.assertIn("falcon_ctr_crypt(const FalconAesContext *ctx, const uint8_t nonce[FALCON_BLOCK_SIZE], "
                      "const uint8_t *input, size_t length, uint8_t *output)", src)
        self.assertIn("falcon_encrypt_block(ctx, keystream)", src)              # fn_0002 / v_0006 mapped
        self.assertNotIn("fips_expected", src)
        self.assertNotIn("link_key", src)
        self.assertIn("falcon_ctr_crypt", (orig / "include" / "falcon_aes.h").read_text(encoding="utf-8"))
        # The twin now uses fresh aliases for the new names, so the next import maps them right.
        twin_src = (twin / "src" / "mod_0001.c").read_text(encoding="utf-8")
        self.assertNotIn("v_0048[", twin_src.split("fn_0017", 1)[1])
        rep2 = Project(orig).check(compile_check=False)
        self.assertEqual(rep2.roundtrip_failures, [])
        self.assertEqual([l for l in rep2.leaks if not l.startswith("Makefile:")], [])   # target: see 5.2
        self.assertEqual(Project(orig).import_changes().changed, [])

    def test_accept_keeps_the_old_mapping(self):
        orig, twin = self.pilot_t2()
        self.apply_t2_answer(twin)
        rep = Project(orig).import_changes(accept=True)
        self.assertEqual(rep.refused, [])
        self.assertIn("fips_expected", (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8"))
        self.assertIn("fn_0017", (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8"))

    def test_partial_accept_still_refuses(self):
        orig, twin = self.pilot_t2()
        self.apply_t2_answer(twin)
        rep = Project(orig).import_changes(accept=["fn_0017"], renames={"v_0048": "nonce"})
        self.assertIn("src/falcon_aes.c", rep.refused)
        flagged = self.tokens(rep.alias_open)
        self.assertNotIn("fn_0017", flagged)
        self.assertNotIn("v_0048", flagged)
        self.assertIn("v_0049", flagged)

    def test_new_string_in_placeholder_style_is_flagged(self):
        orig, twin = self.pilot_t2()
        vault = json.loads((orig / ".cobf" / "vault.json").read_text(encoding="utf-8"))
        self.assertEqual(vault["strings"]["str_0013"], '"ALL PASS"')
        source = twin / "src" / "mod_0001.c"
        source.write_text(source.read_text(encoding="utf-8")
                          + '\nconst char *fn_0099_msg(void) { return "str_0013"; }\n', encoding="utf-8")
        rep = Project(orig).import_changes(accept=["fn_0099_msg"])
        self.assertIn("src/falcon_aes.c", rep.refused)
        self.assertTrue(any('"str_0013"' in f and "ALL PASS" in f for f in rep.alias_open), rep.alias_open)
        self.assertNotIn("ALL PASS", (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8"))
        # Renamed: the string gets its own new id in the twin and its own text in the original.
        rep = Project(orig).import_changes(renames={"str_0013": "Decrypt failed"})
        self.assertEqual(rep.refused, [])
        src = (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        self.assertIn('return "Decrypt failed";', src)
        self.assertNotIn('"str_0013"', (twin / "src" / "mod_0001.c").read_text(encoding="utf-8"))

    def test_existing_placeholder_string_on_an_edited_line_is_silent(self):
        orig, twin = self.pilot_t2()
        main = twin / "src" / "main.c"
        text = main.read_text(encoding="utf-8")
        self.assertIn('"str_0013"', text)
        line = next(ln for ln in text.splitlines() if '"str_0013"' in ln)
        main.write_text(text.replace(line, line + "  "), encoding="utf-8")    # the AI touched the line
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertIn('"ALL PASS"', (orig / "src" / "main.c").read_text(encoding="utf-8"))

    def test_without_snapshot_edited_declarations_are_silent(self):
        """Vaults from before twin snapshots: the old twin is rebuilt from the base snapshot."""
        orig, twin = self.pilot_t2()
        shutil.rmtree(orig / ".cobf" / "twin_base")
        source = twin / "src" / "mod_0001.c"
        text = source.read_text(encoding="utf-8")
        decl = next(ln for ln in text.splitlines() if ln.strip().startswith("uint8_t v_") and ";" in ln)
        source.write_text(text.replace(decl, decl + " /* checked */", 1), encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [], rep.alias_open)
        self.assertEqual(rep.changed, ["src/falcon_aes.c"])

    def test_python_declarations(self):
        old = "class T_0001:\n    def fn_0001(self, v_0001):\n        return v_0001 + v_0002\n"
        new = old + ("\n    def fn_0002(self, v_0003, v_0009):\n        v_0004 = fn_0003(v_0001)\n"
                     "        self.v_0005 = v_0003\n        return v_0002\n")
        aliases = {a: a.upper() for a in ("T_0001", "fn_0001", "fn_0002", "fn_0003", "v_0001", "v_0002",
                                          "v_0003", "v_0004", "v_0005")}
        got = {(f.token, f.kind) for f in aliascheck.find("m.py", old, new, "python", aliases, {})}
        self.assertEqual(got, {("fn_0002", "declares"), ("v_0003", "declares"), ("v_0009", "unknown"),
                               ("v_0004", "declares"), ("v_0005", "declares")})

    def test_agent_notes_written_and_never_imported(self):
        orig, twin = self.tmp / "a", self.tmp / "a_twin"
        shutil.copytree(SAMPLES / "aes_project", orig)
        rep = Project(orig, twin).export()
        self.assertEqual(rep.agent_notes, list(AGENT_NOTE_FILES))
        for name in AGENT_NOTE_FILES:
            self.assertIn("plain descriptive name", (twin / name).read_text(encoding="utf-8"))
            (twin / name).write_text("changed by the AI", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.changed + rep.new + rep.blocked, [])
        self.assertFalse((orig / "AGENTS.md").exists())

    # -- 5.1 ------------------------------------------------------------------------------------------
    def test_python_comments_hidden_with_hash(self):
        orig, twin = self.tmp / "py", self.tmp / "py_twin"
        shutil.copytree(SAMPLES / "python_project", orig, ignore=shutil.ignore_patterns("__pycache__"))
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({"comments": "hide"}))
        Project(orig, twin).export()
        texts = [p.read_text(encoding="utf-8") for p in twin.rglob("*.py")]
        self.assertTrue(any("# cmt_" in t for t in texts))
        self.assertFalse(any("/* cmt_" in t for t in texts))
        for t in texts:
            ast.parse(t)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.python_differ, [])

    # -- 5.2 ------------------------------------------------------------------------------------------
    def test_makefile_comments_hidden_and_target_leak_reported(self):
        orig, twin = self.tmp / "a", self.tmp / "a_twin"
        shutil.copytree(SAMPLES / "aes_project", orig)
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({**HIDE, "build_names": "keep"}))
        Project(orig, twin).export()
        make = (twin / "Makefile").read_text(encoding="utf-8")
        self.assertNotIn("Falcon link", make)
        self.assertRegex(make.splitlines()[0], r"^# cmt_\d{4}$")
        self.assertIn("falcon_selftest", make)                      # targets kept with build_names keep
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertTrue(any(l.startswith("Makefile:") and "falcon" in l for l in rep.leaks), rep.leaks)
        # The AI edits the Makefile: the hidden comment comes back on import.
        (twin / "Makefile").write_text(make.replace("-O2", "-O2 -g"), encoding="utf-8")
        Project(orig).import_changes()
        back = (orig / "Makefile").read_text(encoding="utf-8")
        self.assertTrue(back.startswith("# Falcon link self-test build"))
        self.assertIn("-O2 -g", back)

    def test_build_names_rename_option(self):
        orig, twin = self.tmp / "a", self.tmp / "a_twin"
        shutil.copytree(SAMPLES / "aes_project", orig)
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({**HIDE, "build_names": "rename"}))
        Project(orig, twin).export()
        make = (twin / "Makefile").read_text(encoding="utf-8")
        self.assertNotIn("falcon", make.lower())
        self.assertRegex(make, r"TARGET := w_\d{4}")
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])


if __name__ == "__main__":
    unittest.main()
