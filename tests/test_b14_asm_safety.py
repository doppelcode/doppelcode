"""The assembly safety step. Assembly is not supported yet; until it is, nothing about it is
silent.

1. Export names every source file it skipped because its language is not supported yet, with the count, and says
   in one line which files look like assembly (their names will not be renamed).
2. Check warns when the twin cannot link: a C name declared extern whose definition is only in a file that was not
   exported (or was exported as plain text).
3. The leak scan also finds the forms a C name takes in assembly: _name, __name, _name.end (name.end was found).
4. Build output is left out by content: a folder holding compiled objects or linked programs (by extension or by
   their first bytes) goes with all its files (logs, program output); the export lists those folders, and
   "keep_build_dirs" keeps one.

Synthetic fixture: invented names only.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from doppelcode import cli  # noqa: E402
from doppelcode.project import Project  # noqa: E402

MAIN_C = """#include "gizmo.h"

extern int blend_frames(int left, int right);    /* in the kernel file */
extern short tap_table[16];
extern int qz;
extern int render_widget(int level);
extern int far_away_counter;                     /* nowhere in the project: a library's */

int counter_total = 0;

int main(void)
{
    return blend_frames(counter_total, tap_table[0]) + render_widget(qz) + far_away_counter;
}
"""

GIZMO_H = """#ifndef GIZMO_H
#define GIZMO_H
int render_widget(int level);
#endif
"""

WIDGET_C = """#include "gizmo.h"

int render_widget(int level)
{
    return level * 3;
}
"""

# only the assembly forms of the C names: _name, __name, _name.end (no bare name, which the scan found before)
BLEND_ASM = """; kernel for two frames
    .section program
    .global _blend_frames
_blend_frames:
    add r0, r0, r1
    ret
_blend_frames.end:

    .global _tap_table
    .section data1
_tap_table:
    .word 1, 2, 3, 4
    .global _qz
_qz:
    .word 0
    .extern __counter_total
"""

HELPER_S = """    .text
    .global step_once
step_once:
    nop
    ret
"""

# no extension, assembly by its content
MIXDOWN = """    .section program
    .global mix_lane
mix_lane:
    mov r2, r0
    ret
mix_lane.end:
"""

ELF_OBJECT = b"\x7fELF\x01\x01\x01\x00" + b"\x00" * 40 + b"blend_frames\x00"


class _Base(unittest.TestCase):
    config: dict = {}
    folder = "gizmo_mixer"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_asm_")).resolve()
        self.root = self.tmp / self.folder
        (self.root / "src").mkdir(parents=True)
        (self.root / "kernels").mkdir()
        (self.root / "src" / "main.c").write_text(MAIN_C, encoding="utf-8")
        (self.root / "src" / "gizmo.h").write_text(GIZMO_H, encoding="utf-8")
        (self.root / "src" / "widget.c").write_text(WIDGET_C, encoding="utf-8")
        (self.root / "src" / "widget.o").write_bytes(ELF_OBJECT)        # a stray object next to the sources
        (self.root / "kernels" / "blend.asm").write_text(BLEND_ASM, encoding="utf-8")
        (self.root / "kernels" / "helper.s").write_text(HELPER_S, encoding="utf-8")
        (self.root / "kernels" / "mixdown").write_text(MIXDOWN, encoding="utf-8")
        (self.root / "notes.txt").write_text("How the mixer is put together.\n", encoding="utf-8")
        (self.root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
        # build output under ordinary folder names: an object by its first bytes (unknown extension), a linked
        # program by its extension, with a log and program output beside them
        rel_out = self.root / "Release_Out"
        rel_out.mkdir()
        (rel_out / "blend.xob").write_bytes(ELF_OBJECT)
        (rel_out / "run.log").write_text("linking blend_frames tap_table\n", encoding="utf-8")
        (rel_out / "samples_out.txt").write_text("1 2 3 blend_frames\n", encoding="utf-8")
        (rel_out / "result.dat").write_text("0.5 0.25\n", encoding="utf-8")
        (self.root / "artifacts").mkdir()
        (self.root / "artifacts" / "mixer.exe").write_bytes(b"MZ\x90\x00" + b"\x00" * 60)
        (self.root / "artifacts" / "build_notes.txt").write_text("render_widget output\n", encoding="utf-8")
        (self.root / ".doppel").mkdir()
        cfg = {"comments": "hide", "strings": "hide", **self.config}
        (self.root / ".doppel" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["export", str(self.root), "--out", str(self.tmp / "tw")])
        return out.getvalue()

    def check_out(self) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["check", str(self.root), "--no-compile", "--leaks-all"])
        return out.getvalue()

    def twin_files(self) -> set[str]:
        tw = self.tmp / "tw"
        return {p.relative_to(tw).as_posix() for p in tw.rglob("*") if p.is_file()}


class SkippedSourcesAreNamed(_Base):
    def test_every_skipped_source_file_is_named_with_the_count(self):
        out = self.export()
        for rel in ("kernels/blend.asm", "kernels/helper.s", "kernels/mixdown"):
            self.assertIn(f"Skipped (language not supported yet): {rel}", out)
        self.assertIn("skipped:   3 source file(s) in a language not supported yet", out)
        # an image is not source; the build folders' files are not mentioned one by one
        self.assertNotIn("Skipped (language not supported yet): logo.png", out)
        self.assertNotIn("Skipped (language not supported yet): Release_Out", out)

    def test_assembly_files_get_one_line(self):
        out = self.export()
        lines = [ln for ln in out.splitlines() if ln.startswith("assembly:")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("3 file(s) look like assembly", lines[0])
        self.assertIn("assembly is not supported yet", lines[0])
        self.assertIn("their names will not be renamed", lines[0])
        for rel in ("kernels/blend.asm", "kernels/helper.s", "kernels/mixdown"):
            self.assertIn(rel, lines[0])

    def test_a_project_without_assembly_says_nothing_new(self):
        for rel in ("kernels/blend.asm", "kernels/helper.s", "kernels/mixdown"):
            (self.root / rel).unlink()
        out = self.export()
        self.assertNotIn("Skipped (language not supported yet)", out)
        self.assertNotIn("assembly:", out)


class TwinWillNotLink(_Base):
    def test_check_warns_about_names_defined_only_in_skipped_files(self):
        self.export()
        rep = Project(self.root).check(compile_check=False)
        warn = [w for w in rep.warnings if "the twin will not link" in w]
        self.assertEqual(len(warn), 1, rep.warnings)
        self.assertTrue(warn[0].startswith("3 names are defined only in files that were not exported, the twin will "
                                           "not link:"), warn[0])
        for name in ("blend_frames (kernels/blend.asm)", "tap_table (kernels/blend.asm)", "qz (kernels/blend.asm)"):
            self.assertIn(name, warn[0])
        self.assertNotIn("render_widget", warn[0], "defined in widget.c")
        self.assertNotIn("far_away_counter", warn[0], "defined nowhere in the project: a library's")
        out = self.check_out()
        self.assertIn("warning:     3 names are defined only in files that were not exported, the twin will not "
                      "link", out)

    def test_no_warning_when_every_extern_is_defined_in_the_exported_code(self):
        (self.root / "src" / "main.c").write_text(MAIN_C.replace("extern int blend_frames(int left, int right);",
                                                                 "")
                                                  .replace("extern short tap_table[16];", "short tap_table[16];")
                                                  .replace("extern int qz;", "int qz = 1;")
                                                  .replace("blend_frames(counter_total, tap_table[0])",
                                                           "tap_table[0]"), encoding="utf-8")
        self.export()
        rep = Project(self.root).check(compile_check=False)
        self.assertFalse([w for w in rep.warnings if "will not link" in w], rep.warnings)


class AssemblyFormsAreLeaks(_Base):
    # the workaround of today: .asm exported as a text file
    config = {"text_extensions": [".txt", ".md", ".asm"]}

    def test_underscore_and_end_forms_of_a_vault_name_are_leaks(self):
        self.export()
        self.assertIn("kernels/blend.asm", self.twin_files(), "exported as text")
        rep = Project(self.root).check(compile_check=False)
        lines = BLEND_ASM.splitlines()
        found = {(rel, line) for rel, line, _ in rep.leak_items}
        twin_rel = Project(self.root).vault.baseline["kernels/blend.asm"]["twin"]
        for text in ("    .global _blend_frames", "_blend_frames:", "_blend_frames.end:", "    .global _tap_table",
                     "_tap_table:", "    .extern __counter_total"):
            self.assertIn((twin_rel, lines.index(text) + 1), found, (text, rep.leaks))
        words = {t for _r, _l, items in rep.leak_items for _k, t in items}
        self.assertIn("_blend_frames", words)
        self.assertIn("__counter_total", words)

    def test_the_link_warning_holds_for_a_file_exported_as_text_too(self):
        self.export()
        rep = Project(self.root).check(compile_check=False)
        warn = [w for w in rep.warnings if "the twin will not link" in w]
        self.assertTrue(warn and "blend_frames (kernels/blend.asm)" in warn[0], rep.warnings)


class BuildOutputByContent(_Base):
    def test_build_folders_are_left_out_with_all_their_files_and_listed(self):
        out = self.export()
        files = self.twin_files()
        self.assertFalse([f for f in files if f.startswith(("Release_Out/", "artifacts/"))], files)
        twin_of = {r: b["twin"] for r, b in Project(self.root).vault.baseline.items()}
        self.assertNotIn("Release_Out/samples_out.txt", twin_of)
        self.assertNotIn("artifacts/build_notes.txt", twin_of)
        self.assertIn("src/widget.c", twin_of, "a source folder with a stray object stays")
        self.assertIn("notes.txt", twin_of)
        line = next((ln for ln in out.splitlines() if ln.startswith("build output:")), "")
        self.assertIn("2 folder(s) left out", line, out)
        self.assertIn("Release_Out/", line)
        self.assertIn("artifacts/", line)
        self.assertNotIn("src/", line)
        self.assertIn('"keep_build_dirs"', line)

    def test_check_does_not_see_them_either(self):
        self.export()
        rep = Project(self.root).check(compile_check=False)
        self.assertFalse([r for r, _l, _i in rep.leak_items if r.startswith(("Release_Out", "artifacts"))])


class KeepBuildDir(_Base):
    config = {"keep_build_dirs": ["artifacts"]}

    def test_a_kept_folder_is_exported_as_before(self):
        out = self.export()
        twin_of = {r: b["twin"] for r, b in Project(self.root).vault.baseline.items()}
        self.assertIn("artifacts/build_notes.txt", twin_of)
        self.assertNotIn("Release_Out/samples_out.txt", twin_of)
        line = next((ln for ln in out.splitlines() if ln.startswith("build output:")), "")
        self.assertIn("1 folder(s) left out", line, out)
        self.assertNotIn("artifacts/", line)


if __name__ == "__main__":
    unittest.main()
