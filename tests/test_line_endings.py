"""DoppelCode 0.7.0b5: line ends do not take part in the merge.

Found by the editor extension's git test: the AI adds LF lines to a CRLF file, import copies them into the original, the
user's editor saves the whole file as CRLF again, and the AI's next change next to those lines conflicted.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import merge  # noqa: E402
from doppelcode.project import Project  # noqa: E402

SAMPLE = ROOT / "samples" / "aes_project"


def crlf(text: str) -> bytes:
    return text.replace("\n", "\r\n").encode()


@unittest.skipUnless(merge.git_path(), "git merge-file is needed")
class MergeLineEndTests(unittest.TestCase):
    head = "int a;\nint b;\nint c;\n"

    def test_user_editor_normalised_the_ai_lines(self):
        base = crlf(self.head) + b"int ai1;\nint ai2;\n"                 # after the first import: mixed
        ours = crlf("// user\n" + self.head + "int ai1;\nint ai2;\n")    # the user's editor saved it as CRLF
        theirs = base + b"int ai3;\n"                                     # the AI's next change, LF again
        kind, out = merge.merge3(ours, base, theirs)
        self.assertEqual(kind, "merged")
        self.assertEqual(out, crlf("// user\n" + self.head + "int ai1;\nint ai2;\nint ai3;\n"))

    def test_mixed_original_keeps_its_own_line_ends(self):
        ours = b"// user\r\n" + crlf(self.head) + b"int ai1;\n"           # mixed, the user did not re-save
        base = crlf(self.head) + b"int ai1;\n"
        theirs = base + b"int ai2;\r\n"
        kind, out = merge.merge3(ours, base, theirs)
        self.assertEqual(kind, "merged")
        self.assertEqual(out, ours + b"int ai2;\r\n")                    # untouched lines: same bytes

    def test_ai_lines_take_the_original_style(self):
        ours = crlf(self.head)
        kind, out = merge.merge3(ours, ours, ours + b"int ai;\n")
        self.assertEqual((kind, out), ("theirs", crlf(self.head + "int ai;\n")))

    def test_line_end_change_alone_is_no_change(self):
        ours = crlf(self.head)
        self.assertEqual(merge.merge3(ours, ours, self.head.encode()), ("ours", ours))

    def test_conflict_markers_in_the_original_style(self):
        ours = crlf("int a = 1;\n")
        kind, out = merge.merge3(ours, crlf("int a = 0;\n"), b"int a = 2;\n")
        self.assertEqual(kind, "conflict")
        self.assertNotIn(b"\n", out.replace(b"\r\n", b""))


@unittest.skipUnless(merge.git_path(), "git merge-file is needed")
class ProjectLineEndTests(unittest.TestCase):
    def test_second_import_after_the_user_saved_in_an_editor(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_eol_"))
        try:
            orig = tmp / "p"
            shutil.copytree(SAMPLE, orig, ignore=shutil.ignore_patterns("build", ".doppel"))
            main = orig / "src" / "main.c"
            main.write_bytes(main.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            twin = tmp / "t"
            Project(orig, twin).export()
            t_main = next(p for p in (twin / "src").glob("*.c") if b"int main" in p.read_bytes())
            with open(t_main, "ab") as f:
                f.write(b"\nint quick_check(void)\n{\n    return 1;\n}\n")
            self.assertEqual(Project(orig).import_changes().conflicts, [])
            self.assertNotIn(b"\n", main.read_bytes().replace(b"\r\n", b""))    # the AI's lines are CRLF too
            # the user's editor: a line at the top, saved with CRLF everywhere
            main.write_bytes(b"/* user */\r\n" + main.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            with open(t_main, "ab") as f:
                f.write(b"\nint second_check(void)\n{\n    return 2;\n}\n")
            rep = Project(orig).import_changes()
            self.assertEqual((rep.merged, rep.conflicts), (["src/main.c"], []))
            data = main.read_bytes()
            self.assertTrue(data.startswith(b"/* user */\r\n"))
            self.assertTrue(data.endswith(b"int second_check(void)\r\n{\r\n    return 2;\r\n}\r\n"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
