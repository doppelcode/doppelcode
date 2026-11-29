"""DoppelCode 0.7.0b5: files that are not UTF-8.

A C file saved as Windows-1255 with a Hebrew comment and one saved as Windows-1252 with micro and degree
signs: export, a twin edit on another line, import. The original's bytes stay as they were except the edited
line, and with ``comments: hide`` the twin has no Hebrew. Also: an AI editor that re-saves the twin file as
UTF-8 (replacement characters, or the code page decoded) does not change the untouched lines of the original.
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import cli, encodingfix  # noqa: E402
from doppelcode.project import Project  # noqa: E402

HEBREW = "שלום עולם"          # "shalom olam"
HEB_C = (f"/* {HEBREW} - מסנן הגברה */\r\n"
         "int sensor_gain(int x)\r\n{\r\n    return x * 3;\r\n}\r\n")
DEG_C = ("/* range 0..50 °C, step 5 µs */\n"
         "int read_temp(int raw)\n{\n    int t = raw / 4; // °C per count\n    return t;\n}\n")
MAIN_C = "int sensor_gain(int);\nint read_temp(int);\nint main(void)\n{\n    return sensor_gain(1) + read_temp(2);\n}\n"


def edit_line(data: bytes, old: bytes, new: bytes) -> bytes:
    """Replace one whole line's content (bytes, so nothing else is re-encoded)."""
    assert data.count(old) == 1, (old, data)
    return data.replace(old, new)


class EncodingTests(unittest.TestCase):
    def make(self, comments: str) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_enc_"))
        self.orig = self.tmp / "proj"
        (self.orig / "src").mkdir(parents=True)
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"comments": comments}))
        (self.orig / "src" / "heb.c").write_bytes(HEB_C.encode("cp1255"))
        (self.orig / "src" / "deg.c").write_bytes(DEG_C.encode("cp1252"))
        (self.orig / "src" / "main.c").write_bytes(MAIN_C.encode("ascii"))
        self.twin = self.tmp / "twin"
        Project(self.orig, self.twin).export()
        w = Project(self.orig).vault.words
        self.t_heb = self.twin / "src" / f"{w.get('heb', 'heb')}.c"
        self.t_deg = self.twin / "src" / f"{w.get('deg', 'deg')}.c"
        self.assertTrue(self.t_heb.is_file() and self.t_deg.is_file())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def src(self, name: str) -> bytes:
        return (self.orig / "src" / name).read_bytes()

    def twin_bytes(self) -> bytes:
        return b"".join(p.read_bytes() for p in self.twin.rglob("*") if p.is_file())

    def test_hidden_comments_keep_hebrew_out_of_the_twin_and_bytes_in_the_original(self):
        self.make("hide")
        everything = self.twin_bytes()
        for word in HEBREW.split():
            self.assertNotIn(word.encode("cp1255"), everything)
            self.assertNotIn(word.encode("utf-8"), everything)
        self.assertTrue(self.t_heb.read_bytes().isascii(), self.t_heb.read_bytes())
        self.assertTrue(self.t_deg.read_bytes().isascii(), self.t_deg.read_bytes())
        heb, deg = self.src("heb.c"), self.src("deg.c")
        self.t_heb.write_bytes(edit_line(self.t_heb.read_bytes(), b"* 3;", b"* 4;"))
        self.t_deg.write_bytes(edit_line(self.t_deg.read_bytes(), b"return t;", b"return t + 1;"))
        rep = Project(self.orig).import_changes()
        self.assertEqual(sorted(rep.changed), ["src/deg.c", "src/heb.c"])
        self.assertEqual(rep.conflicts, [])
        self.assertEqual(self.src("heb.c"), heb.replace(b"* 3;", b"* 4;"))
        self.assertEqual(self.src("deg.c"), deg.replace(b"return t;", b"return t + 1;"))
        self.assertEqual(rep.encoding_kept, [])                      # nothing to repair: the twin was ASCII

    def test_kept_comments_travel_in_the_original_encoding(self):
        self.make("keep")
        self.assertIn(HEBREW.encode("cp1255"), self.t_heb.read_bytes())    # the twin has the original's bytes
        self.assertIn("°C".encode("cp1252"), self.t_deg.read_bytes())
        heb, deg = self.src("heb.c"), self.src("deg.c")
        self.t_heb.write_bytes(edit_line(self.t_heb.read_bytes(), b"* 3;", b"* 5;"))
        self.t_deg.write_bytes(edit_line(self.t_deg.read_bytes(), b"return t;", b"return t - 1;"))
        Project(self.orig).import_changes()
        self.assertEqual(self.src("heb.c"), heb.replace(b"* 3;", b"* 5;"))
        self.assertEqual(self.src("deg.c"), deg.replace(b"return t;", b"return t - 1;"))

    def test_preview_and_apply_keep_the_bytes(self):
        self.make("scrub")
        heb = self.src("heb.c")
        self.t_heb.write_bytes(edit_line(self.t_heb.read_bytes(), b"* 3;", b"* 6;"))
        prev = self.tmp / "preview"
        Project(self.orig).import_changes(preview=prev)
        self.assertEqual((prev / "src" / "heb.c").read_bytes(), heb.replace(b"* 3;", b"* 6;"))
        self.assertEqual(self.src("heb.c"), heb)
        Project(self.orig).apply_preview(prev, None)
        self.assertEqual(self.src("heb.c"), heb.replace(b"* 3;", b"* 6;"))

    def test_editor_that_saved_the_twin_as_utf8_with_replacement_characters(self):
        self.make("keep")
        heb, deg = self.src("heb.c"), self.src("deg.c")
        for p, old, new in ((self.t_heb, "* 3;", "* 7;"), (self.t_deg, "return t;", "return t * 2;")):
            text = p.read_bytes().decode("utf-8", errors="replace")       # what a UTF-8 editor shows
            self.assertIn("�", text)
            p.write_bytes(text.replace(old, new).encode("utf-8"))
        rep = Project(self.orig).import_changes()
        self.assertEqual(self.src("heb.c"), heb.replace(b"* 3;", b"* 7;"))
        self.assertEqual(self.src("deg.c"), deg.replace(b"return t;", b"return t * 2;"))
        self.assertEqual(len(rep.encoding_kept), 2, rep.encoding_kept)
        # the twin stays as the editor saved it; the next edit imports cleanly too
        text = self.t_heb.read_bytes().decode("utf-8")
        self.t_heb.write_bytes(text.replace("* 7;", "* 8;").encode("utf-8"))
        Project(self.orig).import_changes()
        self.assertEqual(self.src("heb.c"), heb.replace(b"* 3;", b"* 8;"))

    def test_editor_that_decoded_the_code_page_and_saved_utf8(self):
        self.make("keep")
        heb = self.src("heb.c")
        text = self.t_heb.read_bytes().decode("cp1255")                    # a guessing editor shows real Hebrew
        new_comment = "    /* שונה */\r\n"                # and the AI adds a Hebrew comment
        text = text.replace("* 3;", "* 9;").replace("{\r\n", "{\r\n" + new_comment, 1)
        self.t_heb.write_bytes(text.encode("utf-8"))
        rep = Project(self.orig).import_changes()
        want = heb.replace(b"* 3;", b"* 9;").replace(b"{\r\n", b"{\r\n" + new_comment.encode("cp1255"), 1)
        self.assertEqual(self.src("heb.c"), want)
        self.assertEqual(len(rep.encoding_kept), 1)
        self.assertIn("cp1255", rep.encoding_kept[0])

    def test_command_line_reports_the_kept_lines(self):
        self.make("keep")
        text = self.t_deg.read_bytes().decode("utf-8", errors="replace")
        self.t_deg.write_bytes(text.replace("return t;", "return t / 2;").encode("utf-8"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["import", str(self.orig)])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("encoding:  src/deg.c: 2 unchanged line(s) kept in the original's encoding", out.getvalue())


class RepairTests(unittest.TestCase):
    def test_utf8_original_is_left_alone(self):
        base = "/* °C */\nint a;\n".encode("utf-8")
        theirs = "/* � */\nint a;\n".encode("utf-8")
        self.assertEqual(encodingfix.repair(theirs, base).data, theirs)

    def test_new_file_and_ascii(self):
        self.assertEqual(encodingfix.repair(b"x\n", None).data, b"x\n")
        self.assertEqual(encodingfix.repair(b"x\n", "µ\n".encode("cp1252")).lines, 0)

    def test_ambiguous_lines_are_not_guessed(self):
        # two base lines that both look like "// ?" in a UTF-8 editor: neither is restored
        base = "// °\n// µ\n".encode("cp1252")
        theirs = "// �\n// �\nint x;\n".encode("utf-8")
        self.assertEqual(encodingfix.repair(theirs, base).lines, 0)

    def test_changed_line_without_the_character_in_the_code_page_stays_utf8(self):
        base = "/* שלום */\n".encode("cp1255")
        theirs = "/* שלום */\n/* 中 */\n".encode("utf-8")
        fix = encodingfix.repair(theirs, base)
        self.assertEqual((fix.lines, fix.encoding, fix.left_utf8), (1, "cp1255", 1))
        self.assertEqual(fix.data, base + "/* 中 */\n".encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
