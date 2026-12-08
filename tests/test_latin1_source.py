"""A Python file that holds a byte that is not UTF-8 (a Latin-1 letter in a comment or a string).

DoppelCode decodes project files as UTF-8 with ``surrogateescape``, so such a byte becomes one escaped character
and goes back to the same byte when the file is written. The parser must read that text too:
* export does not stop with an error, and every name of the project is renamed in the twin;
* the byte reaches the twin unchanged where the text is kept, and import gives the original bytes back;
* check compares the syntax trees of the file (it is not left out), and sees a changed byte in a string;
* positions on a line after the byte still match the file's bytes.
Fixtures are invented.
"""

from __future__ import annotations

import ast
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from doppelcode import cli, pyparse, secretconst  # noqa: E402
from doppelcode.project import Project  # noqa: E402

# a Latin-1 letter in a comment, no coding line (Python itself would not run it; DoppelCode must still work)
MENU_PY = (b"# Brew station for the caf\xe9 menu\n"
           b"class BrewStation:\n"
           b"    def __init__(self, cup_limit):\n"
           b"        self.cup_limit = cup_limit\n"
           b"\n"
           b"    def pour_total(self, cup_size):\n"
           b"        return cup_size * self.cup_limit\n"
           b"\n"
           b"\n"
           b"brew_station = BrewStation(3)\n"
           b"print(brew_station.pour_total(2))\n")

# a Latin-1 letter in a string, with names after it on the same line
LABEL_PY = (b"def label_text(roast_level):\n"
            b"    return \"cr\xe8me \" + str(roast_level)\n"
            b"\n"
            b"\n"
            b"print(label_text(4))\n")

# a file that names its encoding, as Python asks for
CODED_PY = (b"# -*- coding: latin-1 -*-\n"
            b"# Grinder for the caf\xe9\n"
            b"def grind_beans(bean_weight):\n"
            b"    return bean_weight * 2\n"
            b"\n"
            b"\n"
            b"print(grind_beans(7))\n")

OWN_NAMES = ("BrewStation", "cup_limit", "pour_total", "cup_size", "brew_station", "label_text", "roast_level",
             "grind_beans", "bean_weight")


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class Latin1PythonFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_latin1_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.root = self.tmp / "kiosk"
        self.root.mkdir()
        (self.root / "menu.py").write_bytes(MENU_PY)
        (self.root / "label.py").write_bytes(LABEL_PY)
        (self.root / "grinder.py").write_bytes(CODED_PY)
        self.twin_root = self.tmp / "kiosk_twin"

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **values) -> None:
        (self.root / ".doppel").mkdir(exist_ok=True)
        (self.root / ".doppel" / "config.json").write_text(json.dumps(values), encoding="utf-8")

    def export(self) -> None:
        Project(self.root, self.twin_root).export()

    def twin(self, rel: str) -> Path:
        return self.twin_root / Project(self.root).vault.baseline[rel]["twin"]

    def twin_bytes(self) -> bytes:
        return b"".join(p.read_bytes() for p in sorted(self.twin_root.rglob("*")) if p.is_file())

    def test_export_renames_every_name(self):
        self.export()
        everything = self.twin_bytes().decode("latin-1")
        for name in OWN_NAMES:
            self.assertNotIn(name, everything, "a name of the project reached the twin")

    def test_the_byte_reaches_the_twin_unchanged(self):
        self.config(comments="keep")
        self.export()
        self.assertIn(b"\"cr\xe8me \"", self.twin("label.py").read_bytes())
        self.assertIn(b"caf\xe9 menu", self.twin("menu.py").read_bytes())
        self.assertIn(b"caf\xe9\n", self.twin("grinder.py").read_bytes())

    def test_import_gives_the_original_bytes_back(self):
        self.config(comments="keep")
        self.export()
        menu = self.twin("menu.py")
        label = self.twin("label.py")
        menu.write_bytes(menu.read_bytes().replace(b"(3)", b"(5)"))
        label.write_bytes(label.read_bytes().replace(b"(4)", b"(6)"))
        rep = Project(self.root).import_changes()
        self.assertEqual(sorted(rep.changed), ["label.py", "menu.py"])
        self.assertEqual(rep.conflicts, [])
        self.assertEqual((self.root / "menu.py").read_bytes(), MENU_PY.replace(b"(3)", b"(5)"))
        self.assertEqual((self.root / "label.py").read_bytes(), LABEL_PY.replace(b"(4)", b"(6)"))
        self.assertEqual((self.root / "grinder.py").read_bytes(), CODED_PY)

    def test_import_with_hidden_comments_keeps_the_comment_byte(self):
        self.export()                                     # comments: hide (the default)
        self.assertNotIn(b"caf\xe9", self.twin("menu.py").read_bytes())
        menu = self.twin("menu.py")
        menu.write_bytes(menu.read_bytes().replace(b"(3)", b"(8)"))
        Project(self.root).import_changes()
        self.assertEqual((self.root / "menu.py").read_bytes(), MENU_PY.replace(b"(3)", b"(8)"))

    def test_check_compares_every_file(self):
        self.export()
        rep = Project(self.root).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.not_checked, [])
        self.assertEqual((rep.python_checked, rep.python_differ), (3, []))

    def test_check_sees_a_changed_byte_in_a_string(self):
        self.export()
        label = self.twin("label.py")
        label.write_bytes(label.read_bytes().replace(b"cr\xe8me", b"cr\xe9me"))
        rep = Project(self.root).check(compile_check=True)
        self.assertEqual(len(rep.python_differ), 1, rep.python_differ)
        self.assertIn("label.py", rep.python_differ[0])

    def test_check_with_a_name_part_on_the_byte_line(self):
        # "brew" is a part of the project's names: a kept comment that says it is a leak line holding the byte
        self.config(comments="keep")
        (self.root / "notes.py").write_bytes(b"# brew notes: caf\xe9 au lait\nNOTE_COUNT = 2\n")
        self.export()
        rep = Project(self.root).check(compile_check=True)
        self.assertEqual(rep.not_checked, [])
        notes = Project(self.root).vault.baseline["notes.py"]["twin"]
        self.assertTrue(any(leak.startswith(notes + ":1:") for leak in rep.leaks), rep.leaks)
        items = json.loads((Path(rep.leaks_file).parent / "leaks.json").read_text(encoding="utf-8"))["items"]
        self.assertTrue(any(i["file"] == notes for i in items), items)

    def test_command_line_export_check_and_report(self):
        code, _out, err = run_cli(["init", str(self.root)])
        self.assertEqual(code, 0, err)
        code, _out, err = run_cli(["export", str(self.root)])
        self.assertEqual(code, 0, err)
        code, out, err = run_cli(["check", str(self.root), "--no-compile"])
        self.assertIn("round trip:  OK", out)
        self.assertNotIn("NOT CHECKED", out + err)
        code, _out, err = run_cli(["report", str(self.root)])
        self.assertEqual(code, 0, err)


class Latin1AuthorLine(unittest.TestCase):
    """An author line with a Latin-1 letter in a kept comment: check reports it (C and Python alike), writes
    the full list (leaks.txt with the source's byte) and the list for tools (leaks.json, valid UTF-8)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_latin1_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, rel: str, data: bytes):
        root = self.tmp / "kiosk"
        root.mkdir()
        (root / rel).write_bytes(data)
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps({"comments": "keep"}), encoding="utf-8")
        Project(root, self.tmp / "kiosk_twin").export()
        rep = Project(root).check(compile_check=False)
        folder = Path(rep.leaks_file).parent
        return rep, (folder / "leaks.txt").read_bytes(), (folder / "leaks.json").read_bytes()

    def assert_listed(self, rep, text: bytes, listed: bytes, name: bytes) -> None:
        self.assertEqual([n.encode("utf-8", errors="surrogateescape") for n in rep.author_lines], [name])
        self.assertIn(name, text)
        words = [i["word"] for i in json.loads(listed.decode("utf-8"))["items"] if i["kind"] == "author line"]
        self.assertEqual([w.encode("utf-8", errors="surrogateescape") for w in words], [name])

    def test_c_author_line(self):
        rep, text, listed = self.check("mix.c", b"// Copyright 2024 Brewster Grind Team caf\xe9\n"
                                                b"int brew_mix(int cup_size) { return cup_size; }\n")
        self.assert_listed(rep, text, listed, b"Brewster Grind Team caf\xe9")

    def test_python_author_line(self):
        rep, text, listed = self.check("mix.py", b"# Author: Brewster Grind caf\xe9\n"
                                                 b"def brew_mix(cup_size):\n    return cup_size\n")
        self.assert_listed(rep, text, listed, b"Brewster Grind caf\xe9")

    def test_a_utf8_author_line_is_listed_as_before(self):
        # guard: a valid UTF-8 file keeps its letters as they are in leaks.json (no escapes)
        rep, text, listed = self.check("mix.c", "// Copyright 2024 Brewster Grind Café\n"
                                                "int brew_mix(int cup_size) { return cup_size; }\n".encode("utf-8"))
        self.assert_listed(rep, text, listed, "Brewster Grind Café".encode("utf-8"))
        self.assertIn("Café".encode("utf-8"), listed)


class Latin1ImportReview(unittest.TestCase):
    """Lists DoppelCode writes next to the vault keep a Latin-1 byte as it is: the import review list (the AI
    wrote a name in alias style on a twin line that holds the byte) and the headers export could not find."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_latin1_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_review_list_with_the_byte(self):
        root = self.tmp / "kiosk"
        root.mkdir()
        source = b"int brew_mix(int cup_size) { return cup_size * 3; } /* caf\xe9 */\n"
        (root / "mix.c").write_bytes(source)
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps({"comments": "keep"}), encoding="utf-8")
        Project(root, self.tmp / "kiosk_twin").export()
        twin = self.tmp / "kiosk_twin" / Project(root).vault.baseline["mix.c"]["twin"]
        twin.write_bytes(twin.read_bytes().replace(
            b"/* caf\xe9 */", b"/* caf\xe9 */ int fn_9999(void) { return 0; } /* cr\xe8me */"))
        rep = Project(root).import_changes()
        self.assertEqual(rep.refused, ["mix.c"])
        self.assertEqual((root / "mix.c").read_bytes(), source)
        review = Path(rep.review_file).read_bytes()
        self.assertIn(b"fn_9999", review)
        self.assertIn(b"/* caf\xe9 */ int fn_9999", review)         # the line, shown with its byte

    def test_missing_header_named_with_the_byte(self):
        # export lists the headers it cannot find (missing.txt): a name written in Latin-1 is listed as written
        root = self.tmp / "kiosk"
        root.mkdir()
        (root / "mix.c").write_bytes(b"#include \"caf\xe9.h\"\nint brew_mix(int cup_size) { return cup_size; }\n")
        rep = Project(root, self.tmp / "kiosk_twin").export()
        self.assertIn(b"header  caf\xe9.h", Path(rep.missing_file).read_bytes())


# names on the same line as the byte, with the comment kept so the byte reaches the twin
BYTE_LINE_PY = (b"def steam_wand(milk_temp):\n"
                b"    froth_level = milk_temp * 2  # caf\xe9 cr\xe8me\n"
                b"    return froth_level\n"
                b"\n"
                b"\n"
                b"print(steam_wand(5))\n")
BYTE_LINE_C = (b"int steam_wand(int milk_temp)\n"
               b"{\n"
               b"    int froth_level = milk_temp * 2; /* caf\xe9 cr\xe8me */\n"
               b"    return froth_level;\n"
               b"}\n")
CODED_LINE_PY = (b"# -*- coding: latin-1 -*-\n"
                 b"def steam_wand(milk_temp):\n"
                 b"    froth_level = milk_temp * 2  # caf\xe9\n"
                 b"    return \"cr\xe8me \" + str(froth_level)\n"
                 b"\n"
                 b"\n"
                 b"print(steam_wand(5))\n")
LINE_NAMES = ("steam_wand", "milk_temp", "froth_level")


class Latin1RoundTrip(unittest.TestCase):
    """Names on a line that holds a Latin-1 byte are renamed, check finds such a name put back into the twin,
    and export then import (with a twin edit on another line) gives the file back byte for byte."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_latin1_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self, rel: str, data: bytes, comments: str = "keep", folder: str = "kiosk") -> tuple[Path, Path]:
        root = self.tmp / folder
        root.mkdir()
        (root / rel).write_bytes(data)
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps({"comments": comments}), encoding="utf-8")
        Project(root, self.tmp / (folder + "_twin")).export()
        return root, self.tmp / (folder + "_twin") / Project(root).vault.baseline[rel]["twin"]

    def byte_line(self, twin: Path) -> bytes:
        lines = [l for l in twin.read_bytes().splitlines() if b"caf\xe9" in l]
        self.assertEqual(len(lines), 1, twin.read_bytes())
        return lines[0]

    def names_renamed_and_found_again(self, rel: str, data: bytes) -> None:
        root, twin = self.export(rel, data)
        line = self.byte_line(twin)
        for name in LINE_NAMES:
            self.assertNotIn(name.encode(), twin.read_bytes(), "a name of the project reached the twin")
        # the compile step runs the Python tree comparison; for C it would need a C compiler, which a test
        # machine may not have
        rep = Project(root).check(compile_check=rel.endswith(".py"))
        self.assertEqual(rep.leaks, [])
        # a real name put back on the byte line of the twin is a leak on that line
        alias = Project(root).vault.words["froth_level"]
        twin.write_bytes(twin.read_bytes().replace(line, line.replace(alias.encode(), b"froth_level", 1)))
        rep = Project(root).check(compile_check=False)
        lineno = twin.read_bytes().splitlines().index(line.replace(alias.encode(), b"froth_level", 1)) + 1
        twin_rel = Project(root).vault.baseline[rel]["twin"]
        self.assertTrue(any(leak.startswith(f"{twin_rel}:{lineno}:") and "froth_level" in leak
                            for leak in rep.leaks), rep.leaks)

    def byte_identical_round_trip(self, rel: str, data: bytes, comments: str, old: bytes, new: bytes) -> None:
        root, twin = self.export(rel, data, comments, "kiosk_" + comments)
        self.assertIn(old, twin.read_bytes())
        twin.write_bytes(twin.read_bytes().replace(old, new, 1))
        rep = Project(root).import_changes()
        self.assertEqual((rep.changed, rep.conflicts), ([rel], []))
        self.assertEqual((root / rel).read_bytes(), data.replace(old, new, 1))

    def test_python_names_on_the_byte_line(self):
        self.names_renamed_and_found_again("wand.py", BYTE_LINE_PY)

    def test_c_names_on_the_byte_line(self):
        # guard: the C path never parses the text as Python, so this already held before the fix
        self.names_renamed_and_found_again("wand.c", BYTE_LINE_C)

    def test_python_round_trip_is_byte_identical(self):
        for comments in ("keep", "hide"):
            with self.subTest(comments=comments):
                self.byte_identical_round_trip("wand.py", BYTE_LINE_PY, comments, b"(5)", b"(6)")

    def test_c_round_trip_is_byte_identical(self):
        # guard: the C path never parses the text as Python, so this already held before the fix
        for comments in ("keep", "hide"):
            with self.subTest(comments=comments):
                self.byte_identical_round_trip("wand.c", BYTE_LINE_C, comments, b"* 2;", b"* 3;")

    def test_coding_line_file(self):
        root, twin = self.export("wand.py", CODED_LINE_PY)
        for name in LINE_NAMES:
            self.assertNotIn(name.encode(), twin.read_bytes(), "a name of the project reached the twin")
        self.assertIn(b"\"cr\xe8me \"", twin.read_bytes())
        rep = Project(root).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.not_checked, rep.leaks), ([], [], []))
        self.assertEqual((rep.python_checked, rep.python_differ), (1, []))
        twin.write_bytes(twin.read_bytes().replace(b"(5)", b"(9)", 1))
        Project(root).import_changes()
        self.assertEqual((root / "wand.py").read_bytes(), CODED_LINE_PY.replace(b"(5)", b"(9)", 1))


class Latin1Parse(unittest.TestCase):
    def test_a_string_keeps_its_byte(self):
        src = b"x = \"caf\xe9\"  # cr\xe8me\n".decode("utf-8", errors="surrogateescape")
        tree = pyparse.parse(src)
        const = next(n for n in ast.walk(tree) if isinstance(n, ast.Constant))
        self.assertEqual(const.value.encode("utf-8", errors="surrogateescape"), b"caf\xe9")

    def test_positions_after_the_byte_match_the_bytes(self):
        line = b"s = \"\xe9\"; total_cups = 1\n"
        tree = pyparse.parse(line.decode("utf-8", errors="surrogateescape"))
        name = next(n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.col_offset > 0)
        self.assertEqual(line[name.col_offset:name.end_col_offset], b"total_cups")

    def test_an_f_string_keeps_its_bytes(self):
        src = b"n = 2\nx = f\"\xe9 {n} \xe8\"\n".decode("utf-8", errors="surrogateescape")
        tree = pyparse.parse(src)
        parts = [v.value for n in ast.walk(tree) if isinstance(n, ast.JoinedStr)
                 for v in n.values if isinstance(v, ast.Constant)]
        self.assertEqual([p.encode("utf-8", errors="surrogateescape") for p in parts], [b"\xe9 ", b" \xe8"])

    def test_secret_suggestions_read_a_table_on_the_byte_line(self):
        src = b"brew_gains = [0.11, 0.27, 0.43]  # caf\xe9 tuned\n".decode("utf-8", errors="surrogateescape")
        found = secretconst.suggest(src, "gains.py", "python")
        self.assertTrue(any(c.rule == "small table" for c in found), found)

    def test_the_byte_in_code_is_still_an_error(self):
        with self.assertRaises(SyntaxError):
            pyparse.parse(b"caf\xe9 = 1\n".decode("utf-8", errors="surrogateescape"))

    def test_the_byte_in_a_bytes_literal_is_still_an_error(self):
        # Python takes only ASCII letters in b"...": the file does not parse, so check does not call it identical
        with self.assertRaises(SyntaxError):
            pyparse.parse(b"tag = b\"caf\xe9\"\n".decode("utf-8", errors="surrogateescape"))


if __name__ == "__main__":
    unittest.main()
