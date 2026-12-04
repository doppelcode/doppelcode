"""DoppelCode tests. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import analyze, lexer  # noqa: E402
from doppelcode.merge import git_path  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

SAMPLE = ROOT / "samples" / "aes_project"

TRICKY = r'''#include "a.h"
#include <stdio.h>
#  define  MAX_LEN(x) ((x) > 10 ? 10 : (x)) /* macro */
#if defined(USE_FAST) && !defined(NDEBUG)
// line comment \
   continued
#endif
typedef void (*event_cb)(int code);
typedef struct { int width, height; } frame_t, *frame_ptr;
static const char *greeting = L"hi \"there\"" u8"x";
char c = '\''; float f = 1.5e+3f; int h = 0x1Fu; double d = .5;
int sum_values(int count) { return count + MAX_LEN(3); }
'''


class LexerTests(unittest.TestCase):
    def test_lossless(self):
        for path in list(SAMPLE.rglob("*.[ch]")) + [None]:
            src = TRICKY if path is None else path.read_text(encoding="utf-8")
            self.assertEqual(lexer.untokenize(lexer.tokenize(src)), src)

    def test_token_kinds(self):
        toks = lexer.tokenize(TRICKY)
        kinds = {(t.kind, t.text) for t in toks}
        self.assertIn((lexer.HEADER, '"a.h"'), kinds)
        self.assertIn((lexer.HEADER, "<stdio.h>"), kinds)
        self.assertIn((lexer.DIRECTIVE, "define"), kinds)
        self.assertIn((lexer.STRING, 'L"hi \\"there\\""'), kinds)
        self.assertIn((lexer.CHAR, "'\\''"), kinds)
        self.assertIn((lexer.NUMBER, "1.5e+3f"), kinds)
        self.assertIn((lexer.NUMBER, ".5"), kinds)
        self.assertTrue(any(t.kind == lexer.COMMENT and "continued" in t.text for t in toks))

    def test_kinds(self):
        stats: dict = {}
        analyze.analyze(lexer.tokenize(TRICKY), stats)
        self.assertEqual(stats["MAX_LEN"].kind, analyze.MACRO)
        self.assertEqual(stats["event_cb"].kind, analyze.TYPE)
        self.assertEqual(stats["frame_t"].kind, analyze.TYPE)
        self.assertEqual(stats["frame_ptr"].kind, analyze.TYPE)
        self.assertEqual(stats["sum_values"].kind, analyze.FUNC)
        self.assertEqual(stats["greeting"].kind, analyze.VAR)
        self.assertTrue(stats["USE_FAST"].only_external_conditions)
        self.assertFalse(stats["MAX_LEN"].only_external_conditions)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_test_"))
        self.orig = self.tmp / "falcon_link"
        shutil.copytree(SAMPLE, self.orig, ignore=shutil.ignore_patterns("build", ".doppel"))
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"sensitive_terms": ["falcon"]}))
        self.twin = self.tmp / "twin"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def snapshot(self, root: Path) -> dict[str, bytes]:
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*") if p.is_file() and ".doppel" not in p.parts}

    def export(self) -> Project:
        proj = Project(self.orig, self.twin)
        proj.export()
        return Project(self.orig)  # twin location is remembered in the vault

    def test_export_hides_names_and_roundtrips(self):
        before = self.snapshot(self.orig)
        proj = self.export()
        twin_text = "\n".join(p.read_text(encoding="utf-8") for p in self.twin.rglob("*") if p.is_file())
        for secret in ("falcon_encrypt_block", "FalconAesContext", "FALCON_BLOCK_SIZE", "round_keys",
                       "falcon_aes.h", "gf_mul"):
            self.assertNotIn(secret, twin_text)
        self.assertTrue((self.twin / "include" / "mod_0001.h").exists())
        self.assertIn("memcpy", twin_text)  # library names untouched
        rep = proj.check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        # only parts of names in prose, strings and the Makefile remain (0.7.0b9 also scans source comments and
        # strings: "Falcon link self-test", "FIPS-197"); never a renamed name itself
        kinds = {k for _, _, items in rep.leak_items for k, _ in items}
        self.assertIn("name part", kinds)
        self.assertNotIn("renamed name", kinds)
        self.assertTrue(any("falcon" in leak.lower() for leak in rep.leaks))
        self.assertEqual(proj.import_changes().changed, [])
        self.assertEqual(self.snapshot(self.orig), before)

    def test_ai_edit_cycle(self):
        proj = self.export()
        words = proj.vault.words
        fn_enc, ctx_t = words["falcon_encrypt_block"], words["FalconAesContext"]
        hdr = words["falcon_aes"]

        # The "AI" edits a twin file using the obfuscated names and adds a new file.
        twin_c = self.twin / "src" / f"{hdr}.c"
        twin_c.write_text(twin_c.read_text(encoding="utf-8") +
                          f"\nvoid encrypt_twice(const {ctx_t} *ctx2, uint8_t *blk)\n"
                          f"{{\n    {fn_enc}(ctx2, blk); /* calls {fn_enc} */\n    {fn_enc}(ctx2, blk);\n}}\n",
                          encoding="utf-8", newline="")
        (self.twin / "src" / "util.c").write_text(f'#include "{hdr}.h"\nint util_rounds(void) {{ return {words["FALCON_ROUNDS"]}; }}\n',
                                                 encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.changed, ["src/falcon_aes.c"])
        self.assertEqual(rep.new, ["src/util.c"])
        self.assertEqual(rep.conflicts, [])
        self.assertIn("encrypt_twice", rep.new_identifiers)
        restored = (self.orig / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        self.assertIn("void encrypt_twice(const FalconAesContext *ctx2, uint8_t *blk)", restored)
        self.assertIn("falcon_encrypt_block(ctx2, blk); /* calls falcon_encrypt_block */", restored)
        self.assertEqual((self.orig / "src" / "util.c").read_text(encoding="utf-8"),
                         '#include "falcon_aes.h"\nint util_rounds(void) { return FALCON_ROUNDS; }\n')

        # Re-export keeps old names stable and maps the new ones.
        proj2 = Project(self.orig)
        proj2.export()
        self.assertEqual(proj2.vault.words["falcon_encrypt_block"], fn_enc)
        self.assertIn("encrypt_twice", proj2.vault.words)
        self.assertEqual(proj2.pending_twin_changes(), [])

    def test_hidden_comments_cycle(self):
        cfg = self.orig / ".doppel" / "config.json"
        cfg.write_text(json.dumps({"sensitive_terms": ["falcon"], "comments": "hide"}))
        before = self.snapshot(self.orig)
        proj = self.export()
        twin_files = {p.relative_to(self.twin).as_posix(): p.read_text(encoding="utf-8")
                      for p in self.twin.rglob("*") if p.is_file()}
        twin_text = "\n".join(twin_files.values())
        self.assertNotIn("known-answer", twin_text)
        self.assertNotIn("FIPS-197", twin_text)
        self.assertIn("/* cmt_", twin_text)
        # same number of lines per file: __LINE__ and diffs stay aligned
        for rel, b in proj.vault.baseline.items():
            orig_lines = (self.orig / rel).read_text(encoding="utf-8").count("\n")
            self.assertEqual(twin_files[b["twin"]].count("\n"), orig_lines, rel)
        rep = proj.check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(proj.import_changes().changed, [])
        self.assertEqual(self.snapshot(self.orig), before)

        # The AI adds a comment, extends a placeholder comment and edits code.
        hdr = proj.vault.words["falcon_aes"]
        twin_c = self.twin / "src" / f"{hdr}.c"
        text = twin_c.read_text(encoding="utf-8")
        first = text.index("/* cmt_")
        cid = text[first + 3:first + 11]
        end = text.index("*/", first)
        text = text[:end] + "- reviewed " + text[end:]
        text += "\n/* new helper written by the AI */\nint helper_value(void) { return 7; }\n"
        twin_c.write_text(text, encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.changed, ["src/falcon_aes.c"])
        self.assertEqual(rep.conflicts, [])
        restored = (self.orig / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        original = before["src/falcon_aes.c"].decode("utf-8")
        body = proj.vault.data["comments"][cid][2:-2].strip()
        self.assertIn(body + " - reviewed", restored)
        self.assertIn("/* new helper written by the AI */", restored)
        self.assertNotIn("cmt_", restored)
        # every other original comment is back verbatim
        for orig_comment in proj.vault.data["comments"].values():
            if orig_comment in original and body not in orig_comment:
                self.assertIn(orig_comment, restored)

        # Switching back to scrub: the twin shows real comments again, import still clean.
        cfg.write_text(json.dumps({"sensitive_terms": ["falcon"], "comments": "scrub"}))
        Project(self.orig).export()
        self.assertNotIn("cmt_", (self.twin / "src" / f"{hdr}.c").read_text(encoding="utf-8"))
        self.assertEqual(Project(self.orig).import_changes().changed, [])

    def test_hidden_strings_cycle(self):
        cfg = self.orig / ".doppel" / "config.json"
        cfg.write_text(json.dumps({"sensitive_terms": ["falcon"], "strings": "hide"}))
        before = self.snapshot(self.orig)
        proj = self.export()
        main = (self.twin / "src" / "main.c").read_text(encoding="utf-8")
        for secret in ("telemetry", "KAT encrypt", "ALL PASS", "FalconLinkKey01"):
            self.assertNotIn(secret, main)
        self.assertIn('printf("%02x"', main)                       # no words: left alone
        sid = next(k for k, v in proj.vault.data["strings"].items() if v == '"CBC encrypt error %d\\n"')
        self.assertIn(f'"{sid} %d\\n"', main)                     # format skeleton kept
        rep = proj.check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(proj.import_changes().changed, [])
        self.assertEqual(self.snapshot(self.orig), before)

        # The AI changes the specifier, appends text and adds a new string.
        main = main.replace(f'"{sid} %d\\n"', f'"{sid} %u (fatal)\\n"')
        main += '\nconst char *ai_note = "added by the AI";\n'
        (self.twin / "src" / "main.c").write_text(main, encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.changed, ["src/main.c"])
        restored = (self.orig / "src" / "main.c").read_text(encoding="utf-8")
        self.assertIn('"CBC encrypt error %u (fatal)\\n"', restored)
        self.assertIn('"added by the AI"', restored)
        self.assertIn('"Falcon telemetry frame #42: altitude=1200m"', restored)
        self.assertNotIn("str_", restored)

    def test_data_files_renamed_in_twin(self):
        (self.orig / ".doppel" / "config.json").write_text(json.dumps(
            {"sensitive_terms": ["falcon"], "strings": "hide", "data_files": "copy"}))
        (self.orig / "InputFiles").mkdir()
        (self.orig / "InputFiles" / "falcon_capture_01.dat").write_bytes(b"\x01\x02secret-audio")
        (self.orig / "InputFiles" / "falcon_capture_02.dat").write_bytes(b"\x03\x04")
        (self.orig / "OutputFiles").mkdir()
        (self.orig / "src" / "capture_io.c").write_text(
            '#include <stdio.h>\n'
            'FILE *open_input(void) { return fopen("InputFiles//" "falcon_capture_01.dat", "rb"); }\n'
            'const char *out_dir = "OutputFiles/";\n'
            'const char *note = "Reading the falcon capture";\n', encoding="utf-8", newline="")
        before = self.snapshot(self.orig)
        proj = self.export()
        w = proj.vault.words
        din, dout, f1, f2 = w["InputFiles"], w["OutputFiles"], w["falcon_capture_01"], w["falcon_capture_02"]
        self.assertTrue(din.startswith("dir_") and f1.startswith("file_"))
        io = (self.twin / "src" / f"{w['capture_io']}.c").read_text(encoding="utf-8")
        self.assertIn(f'fopen("{din}//" "{f1}.dat", "rb")', io)       # file-shaped, not str_
        self.assertIn(f'"{dout}/"', io)
        self.assertNotIn("Reading the falcon", io)                     # other strings still hidden
        self.assertEqual((self.twin / din / f"{f1}.dat").read_bytes(), b"\x01\x02secret-audio")
        self.assertTrue((self.twin / din / f"{f2}.dat").exists())     # whole referenced folder
        self.assertTrue((self.twin / dout).is_dir())                   # empty output folder exists
        self.assertEqual(proj.check(compile_check=False).roundtrip_failures, [])

        # Program output in the twin is never imported; an AI edit using an alias is restored.
        (self.twin / dout / "result.dat").write_bytes(b"output")
        (self.twin / din / f"{f1}.dat").write_bytes(b"changed by a run")
        io = io.replace(f'"{f1}.dat"', f'"{f2}.dat"')
        (self.twin / "src" / f"{w['capture_io']}.c").write_text(io, encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.changed, ["src/capture_io.c"])
        self.assertEqual(rep.new, [])
        self.assertIn('fopen("InputFiles//" "falcon_capture_02.dat", "rb")',
                      (self.orig / "src" / "capture_io.c").read_text(encoding="utf-8"))
        self.assertEqual((self.orig / "InputFiles" / "falcon_capture_01.dat").read_bytes(),
                         before["InputFiles/falcon_capture_01.dat"])
        self.assertFalse((self.orig / "OutputFiles" / "result.dat").exists())

    @unittest.skipUnless(git_path(), "the three-way merge needs git (git merge-file)")
    def test_conflict_and_pending_guard(self):
        self.export()
        hdr = Project(self.orig).vault.words["falcon_aes"]
        twin_c = self.twin / "src" / f"{hdr}.c"
        twin_c.write_text(twin_c.read_text(encoding="utf-8") + "\n/* ai edit */\n", encoding="utf-8", newline="")
        orig_c = self.orig / "src" / "falcon_aes.c"
        orig_c.write_text(orig_c.read_text(encoding="utf-8") + "\n/* user edit */\n", encoding="utf-8", newline="")

        with self.assertRaises(DoppelError):
            Project(self.orig).export()  # un-imported twin change must not be overwritten
        user_version = orig_c.read_bytes()
        rep = Project(self.orig).import_changes()  # both appended at the end: overlapping change
        self.assertEqual(rep.conflicts, ["src/falcon_aes.c"])
        self.assertEqual(orig_c.read_bytes(), user_version)  # original untouched
        merged = (self.orig / "src" / "falcon_aes.c.doppel-merge").read_text(encoding="utf-8")
        self.assertIn("<<<<<<<", merged)
        self.assertIn("/* ai edit */", merged)
        self.assertIn("/* user edit */", merged)

    @unittest.skipUnless(git_path(), "the three-way merge needs git (git merge-file)")
    def test_ai_change_is_merged_with_user_edits(self):
        proj = self.export()
        w = proj.vault.words
        twin_c = self.twin / "src" / f"{w['falcon_aes']}.c"
        orig_c = self.orig / "src" / "falcon_aes.c"
        # User edits the top of the original; the AI edits the bottom of the twin.
        orig_text = orig_c.read_text(encoding="utf-8")
        orig_c.write_text(orig_text.replace("static int g_tables_ready = 0;",
                                            "static int g_tables_ready = 0; /* user: lazy init */"),
                          encoding="utf-8", newline="")
        twin_text = twin_c.read_text(encoding="utf-8")
        old = f"    *{w['out_len']} = {w['cipher_len']} - {w['pad']};"
        self.assertIn(old, twin_text)
        twin_c.write_text(twin_text.replace(old, old + f"\n    {w['g_tables_ready']} = 1; /* AI */"),
                          encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.merged, ["src/falcon_aes.c"])
        self.assertEqual(rep.conflicts, [])
        result = orig_c.read_text(encoding="utf-8")
        self.assertIn("static int g_tables_ready = 0; /* user: lazy init */", result)
        self.assertIn("    *out_len = cipher_len - pad;\n    g_tables_ready = 1; /* AI */", result)
        # A second AI edit later still merges against the last sync, keeping the user's edit.
        twin_c.write_text(twin_c.read_text(encoding="utf-8").replace("/* AI */", "/* AI v2 */"), encoding="utf-8", newline="")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.conflicts, [])
        result = orig_c.read_text(encoding="utf-8")
        self.assertIn("/* user: lazy init */", result)
        self.assertIn("g_tables_ready = 1; /* AI v2 */", result)

    def test_coined_names_and_unresolved_guard(self):
        proj = self.export()
        w = proj.vault.words
        (self.twin / "src" / "extra.c").write_text(
            f"void {w['falcon_encrypt_block']}_twice(void);  /* see test_{w['gf_mul']} */\n",
            encoding="utf-8", newline="")
        Project(self.orig).import_changes()
        self.assertEqual((self.orig / "src" / "extra.c").read_text(encoding="utf-8"),
                         "void falcon_encrypt_block_twice(void);  /* see test_gf_mul */\n")
        # An unresolved merge file blocks export (it would drop the AI change from the twin).
        (self.orig / "src" / "main.c.doppel-merge").write_text("x", encoding="utf-8")
        with self.assertRaises(DoppelError):
            Project(self.orig).export()

    def test_deletes(self):
        self.export()
        (self.twin / "src" / "main.c").unlink()
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.deleted, ["src/main.c"])
        self.assertTrue((self.orig / "src" / "main.c").exists())
        rep = Project(self.orig).import_changes(apply_deletes=True)
        self.assertEqual(rep.removed, ["src/main.c"])
        self.assertFalse((self.orig / "src" / "main.c").exists())


if __name__ == "__main__":
    unittest.main()
