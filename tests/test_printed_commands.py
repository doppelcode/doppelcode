"""A command that DoppelCode prints for the user to copy holds letters, digits and a few plain signs only.

The tests read the text of the message; no printed command is started. Every folder and name is invented. Tests named
``test_guard_...`` hold before the change they came with too.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import string
import sys
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_named_folders import WINDOWS, Base  # noqa: E402
from doppelcode.project import CheckReport, ImportReport, Project  # noqa: E402

PLAIN = string.ascii_letters + string.digits + " ._-/:\\"
OTHER = "".join(c for c in string.punctuation if c not in PLAIN)
IN_A_FOLDER = "".join(c for c in OTHER if not (WINDOWS and c in '"*<>?|'))     # Windows takes the others in a name
FOLDER = f"x{IN_A_FOLDER}MARKER"
ORDINARY = ("plain-name_1.0", "two words")
BREAK = "\u2028" if WINDOWS else "\n\u2028"         # signs that end a line; Windows allows only this one in a name
SOURCE = "acc40_t mix_take(acc40_t n_in)\n{\n    return n_in;\n}\n"        # a type that the project does not declare


class Commands(Base):
    """Helpers only. Each one makes a project in the folder ``rel`` and gives the command from the message."""

    def setUp(self):
        super().setUp()
        for change in (mock.patch("doppelcode.cli._identity_terms", return_value=([], [])),
                       mock.patch("doppelcode.headers.find_compiler", return_value=None)):
            change.start()
            self.addCleanup(change.stop)

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        code, out, err = super().run_cli(*argv)
        self.said = out + err
        return code, out, err

    def command(self, said: str, start: str, end: str = "") -> str:
        """The text from ``start`` to the end of its line, or to ``end``."""
        lines = [line[line.index(start):] for line in said.splitlines() if start in line]
        self.assertEqual(len(lines), 1, f"'{start}' is in {len(lines)} lines")
        return lines[0].split(end)[0].rstrip() if end else lines[0]

    def init_again(self, rel: str) -> tuple[Path, str]:
        root = self.project(rel, ignore=["old"])
        code, _out, err = self.run_cli("export", str(root))     # this command keeps a copy of the settings
        self.assertEqual(code, 0, err)
        shutil.rmtree(root / ".doppel")
        code, out, err = self.run_cli("init", str(root))
        self.assertEqual(code, 0, err)
        return root, out

    def restore(self, rel: str) -> tuple[Path, str]:
        root, out = self.init_again(rel)
        return root, self.command(out.split("tip:")[0], "doppel init")

    def neutral(self, rel: str) -> tuple[Path, str]:
        root, out = self.init_again(rel)
        return root, self.command(out.split("tip:")[1], "doppel init", " (new twins")

    def new_names(self, rel: str, name: str = "m.py", behind: bytes = b"") -> tuple[Path, str]:
        """The AI wrote names in the style of the twin: import does not merge them and prints how to accept them."""
        root = self.project(rel)
        if name != "m.py":
            os.rename(root / "m.py", root / name)
        Project(root).export()
        file = Project(root).twin / self.vault(root)["baseline"][name]["twin"]
        with open(file, "ab") as f:
            f.write(b"\n\ndef fn_9999(v_9998):" + behind + b"\n    return v_9998\n")
        code, out, err = self.run_cli("import", str(root))
        self.assertEqual(code, 1, err)
        return root, out

    def accept(self, rel: str) -> tuple[Path, str]:
        root, out = self.new_names(rel)
        return root, self.command(out, "doppel import", "   (also in")

    def accept_in_the_list(self, rel: str) -> tuple[Path, str]:
        root, _out = self.new_names(rel)
        text = (root / ".doppel" / "import_review.txt").read_text(encoding="utf-8")
        return root, self.command(text, "  doppel import ")

    def compiler_names(self, rel: str) -> tuple[Path, str]:
        root = self.project(rel)
        (root / "mix.c").write_text(SOURCE, encoding="utf-8")
        Project(root).export()
        _code, out, _err = self.run_cli("check", str(root), "--no-compile")
        return root, self.command(out, "doppel compiler-names add", ", then export again")

    def other_twin(self, rel: str) -> tuple[Path, str]:
        other = self.tmp / "other"
        other.mkdir(exist_ok=True)
        (other / "keep.txt").write_text("not a twin\n", encoding="utf-8")
        root = self.exported(rel, twin=str(other))
        return root, self.trust_command("check", str(root), "--no-compile")

    def named_twin(self, rel: str) -> tuple[Path, str]:
        root = self.project(rel, twin_dir=str(self.tmp / "chosen"))
        return root, self.trust_command("export", str(root))

    def out_folder(self, rel: str, folder: str = "chosen") -> tuple[Path, str]:
        root = self.project(rel)
        return root, self.trust_command("export", str(root), "--out", str(self.tmp / folder), "--out-from-config")

    def tools(self, rel: str) -> tuple[Path, str]:
        root = self.project(rel, compile_flags=["-DLEVEL=1"])
        return root, self.trust_command("export", str(root))

    def trust_command(self, *argv: str) -> str:
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        return self.command(err, "doppel trust")

    def set_member(self, name: str) -> str:
        file = self.tmp / "set.json"
        file.write_text(json.dumps({"members": [{"n": 1, "root": f"//{self.name}/share/{name}"}]}), encoding="utf-8")
        return self.trust_command("translate", "--set", str(file), "--to-twin", "--text", "x")


class OnlyPlainSigns(Commands):
    def plain(self, command: str) -> None:
        """Plain signs, and double quotes only around a whole word."""
        rest = re.sub(r'"([A-Za-z0-9 ._\-/:\\]*)"', r"\1", command)
        self.assertEqual("".join(sorted(set(rest) - set(PLAIN))), "", "these signs stand in the printed command")

    def test_init_restore(self):
        self.plain(self.restore(FOLDER)[1])

    def test_init_neutral_folder(self):
        """Outside Windows the folder in the example is fixed text of the program with a "~" in it. Only this end is
        taken off: a "~" from the project still counts."""
        command = self.neutral(FOLDER)[1]
        if not WINDOWS:
            example = " --twin-root ~/doppel-twins"
            self.assertEqual(command[-len(example):], example)
            command = command[:-len(example)]
        self.plain(command)

    def test_import_accept(self):
        self.plain(self.accept(FOLDER)[1])

    def test_import_accept_ends_its_line(self):
        """No path follows the command on its line."""
        out = self.new_names(FOLDER)[1]
        line = next(line for line in out.splitlines() if "--accept fn_9999" in line)
        self.assertNotIn("MARKER", line.split("--accept", 1)[1])

    def test_import_accept_in_the_list(self):
        self.plain(self.accept_in_the_list(FOLDER)[1])

    def test_compiler_names(self):
        self.plain(self.compiler_names(FOLDER)[1])

    def test_a_folder_that_is_no_twin(self):
        self.plain(self.other_twin(FOLDER)[1])

    def test_a_twin_folder_in_the_settings(self):
        self.plain(self.named_twin(FOLDER)[1])

    def test_an_out_folder_from_the_settings(self):
        self.plain(self.out_folder(FOLDER)[1])

    def test_an_out_folder_from_the_settings_in_an_ordinary_project(self):
        self.plain(self.out_folder("pq", FOLDER)[1])

    def test_an_out_folder_is_named_in_one_line(self):
        """The text in front of the command names the folder, and stays one line."""
        folder = f"chosen{BREAK}MARKER"
        root = self.project("pq")
        code, out, err = self.run_cli("export", str(root), "--out", str(self.tmp / folder), "--out-from-config")
        self.assertEqual(code, 2, out + err)
        text = err.split("confirm it once")[0]
        self.assertIn("MARKER", text)
        self.assertEqual(len(text.splitlines()), 1, "lines in front of the command")

    def test_tools_in_the_settings(self):
        self.plain(self.tools(FOLDER)[1])

    def test_a_member_of_a_set(self):
        self.plain(self.set_member(f"x{OTHER}MARKER"))


class TheTextInFrontOfACommand(Commands):
    """A name or a line from the project or the twin adds no line there and holds no control character."""

    def in_one_line(self, text: str) -> None:
        self.assertIn("MARKER", text)
        self.assertEqual(len(text.splitlines()), 1, "lines in front of the command")

    def test_the_line_of_the_twin(self):
        root, out = self.new_names("pq", behind=b"  # a\x1bb\x07MARKER")
        listed = (root / ".doppel" / "import_review.txt").read_text(encoding="utf-8")
        for place, said in (("printed", out), ("the list", listed)):
            with self.subTest(place):
                front = said.split("--accept fn_9999")[0]
                self.assertIn("MARKER", front)
                self.assertEqual({c for c in front if unicodedata.category(c) == "Cc"} - {"\n"}, set())

    def test_a_byte_that_is_not_utf8(self):
        """In the list it stays as it is in the twin, printed it is written in signs. The others become a blank, and
        the entry is one line. The entry is made up: import cuts a line of the twin at the last two signs."""
        root = self.exported("pq")
        report = ImportReport(refused=["m.py"], alias_open=["caf\udce9\x1b\x85\u2028MARKER"])
        listed = Path(Project(root)._write_alias_review(report)).read_bytes()
        with mock.patch.object(Project, "import_changes", return_value=report):
            self.run_cli("import", str(root))
        with self.subTest("the byte"):
            self.assertIn(b"caf\xe9 ", listed)
        with self.subTest("the other signs"):
            self.assertEqual([line[-9:] for line in listed.splitlines() if b"MARKER" in line], [b"   MARKER"])
        with self.subTest("printed"):
            self.assertIn("  caf\\udce9   MARKER", self.said.splitlines())

    def test_the_name_of_a_file(self):
        root, out = self.new_names("pq", name=f"m{BREAK}MARKER.py")
        listed = (root / ".doppel" / "import_review.txt").read_text(encoding="utf-8")
        for place, said, start in (("printed", out, "NOT MERGED"), ("the list", listed, "Files: ")):
            with self.subTest(place):
                self.assertIn("MARKER.py", self.command(said, start))

    def test_the_line_of_an_accepted_name(self):
        root, _out = self.new_names("pq", behind=b"  # a\x1bb\x07MARKER")
        code, out, err = self.run_cli("import", str(root), "--accept", "fn_9999", "v_9998")
        self.assertEqual(code, 0, err)
        self.assertIn("MARKER", out)
        self.assertEqual({c for c in out if unicodedata.category(c) == "Cc"} - {"\n"}, set())

    def test_each_list_that_import_prints(self):
        """What import names above the command, one list at a time, with a made-up entry."""
        root = self.exported("pq")
        for name in ("changed", "merged", "new", "conflicts", "deleted", "removed", "comments_kept", "encoding_kept",
                     "alias_warnings", "blocked", "unsafe", "review", "secret_requests", "alias_resolved",
                     "twin_updated"):
            with self.subTest(name):
                report = ImportReport()
                getattr(report, name).append("a\n\u2028\x1bMARKER")
                with mock.patch.object(Project, "import_changes", return_value=report):
                    self.run_cli("import", str(root))
                self.assertIn("a   MARKER", self.said)

    def test_each_list_that_check_prints(self):
        """The same for ``check``."""
        root = self.exported("pq")
        entry = "a\u2028\x9bMARKER"
        leak = {"leaks": ["b"], "leak_items": [("b.py", 1, [("name part", "b")])]}
        for name, values in {
            "round trip": {"roundtrip_failures": [entry]},
            "a leak": {**leak, "leaks": [entry]},
            "top files": {"leaks": ["b", "c"], "leak_items": [*leak["leak_items"], (entry, 1, [("name part", "c")])]},
            "place of the full list": {**leak, "leaks_file": entry},
            "author": {**leak, "author_lines": {entry: ["b.py:1"]}},
            "authors to allow": {**leak, "author_lines": {"b": ["b.py:1"]}, "leak_allow_suggestion": [entry]},
            "name part": {**leak, "part_leak_words": {entry: 1}},
            "name parts to allow": {**leak, "part_leak_words": {"b": 1}, "part_leak_allow": [entry]},
            "common name part": {"part_hint_words": {entry: 1}},
            "warning": {"warnings": [entry]},
            "credential": {"secret_warnings": [entry]},
            "credential, a hint": {"secret_hints": [entry]},
            "name in prose": {"hints": [entry]},
            "compiler name": {"compiler_hints": [f"b -> {entry}"]},
        }.items():
            with self.subTest(name):
                with mock.patch.object(Project, "check", return_value=CheckReport(**values)):
                    self.run_cli("check", str(root), "--no-compile")
                self.assertIn("a  MARKER", self.said)

    def test_the_place_of_the_settings(self):
        root = self.project(f"x{BREAK}MARKER")
        code, out, err = self.run_cli("init", str(root))
        self.assertEqual(code, 0, err)
        self.assertIn("MARKER", self.command(out, "config: "))

    def test_a_project_whose_folder_is_no_twin(self):
        self.other_twin(f"x{BREAK}MARKER")
        self.in_one_line(self.said.split("If the project came")[1].split("confirm it once")[0])

    def test_the_place_of_earlier_settings(self):
        root = self.project(f"x{BREAK}MARKER", ignore=["old"])
        os.rename(root / ".doppel", root / ".doppel.bak")
        code, out, err = self.run_cli("init", str(root))
        self.assertEqual(code, 0, err)
        self.in_one_line(out.split("a previous config of")[1].split("restore it with")[0])


class AWordInPlaceOfThePath(Commands):
    """A path that is not plain does not stand in the command. The message names it on a line of its own, and says how
    to write the command without it."""

    FOLDERS = ("work (new)", "\u05e4\u05e8\u05d5\u05d9\u05e7\u05d8")
    PROJECT = "PROJECT stands for the path of your project: "
    TWIN = "FOLDER stands for the path of the twin folder: "
    NOT_COPIED = "  Do not copy this path into the command. Write the folder as in your own command"
    A_DOT = ", or stand in the project folder and write a dot (.) in place of PROJECT."

    def paths(self, said: str, start: str) -> set[str]:
        return {line.split(start, 1)[1] for line in said.splitlines() if start in line}

    def line_below(self, start: str) -> str:
        lines = self.said.splitlines()
        return next((lines[n + 1] for n, line in enumerate(lines) if start in line), "")

    def test_the_way_to_write_it(self):
        self.out_folder("work (new)", "twins (new)")
        self.assertEqual(self.line_below(self.PROJECT), self.NOT_COPIED + self.A_DOT)
        self.assertEqual(self.line_below(self.TWIN), self.NOT_COPIED + ".")

    def test_a_dot_for_a_member_of_a_set(self):
        """Named only where it works: elsewhere the project does not get the name that stands in the set file."""
        self.set_member("work (new)")
        self.assertEqual(self.line_below(self.PROJECT), self.NOT_COPIED + (self.A_DOT if WINDOWS else "."))

    def in_the_folder(self, root: Path, *argv: str) -> str:
        """The command, given to the program itself, by someone who stands in the project folder."""
        before = os.getcwd()
        os.chdir(root)
        try:
            code, out, err = self.run_cli(*argv)
        finally:
            os.chdir(before)
        self.assertEqual(code, 0, out + err)
        return out

    def settings(self, root: Path) -> dict:
        return json.loads((root / ".doppel" / "config.json").read_text(encoding="utf-8"))

    def test_guard_a_dot_is_the_project(self):
        name = "work (new)"
        with self.subTest("init"):
            root = self.init_again(f"p1/{name}")[0]
            self.in_the_folder(root, "init", ".", "--restore")
            self.assertEqual(self.settings(root)["ignore"], ["old"])
        with self.subTest("init, a neutral folder"):
            self.in_the_folder(root, "init", ".", "--twin-root", str(self.tmp / "neutral"))
            self.assertEqual(self.settings(root)["twin_root"], str(self.tmp / "neutral"))
        with self.subTest("import"):
            root = self.new_names(f"p2/{name}")[0]
            self.in_the_folder(root, "import", ".", "--accept", "fn_9999", "v_9998")
            self.assertIn("def fn_9999(v_9998):", (root / "m.py").read_text(encoding="utf-8"))
        with self.subTest("compiler-names"):
            root = self.compiler_names(f"p3/{name}")[0]
            self.in_the_folder(root, "compiler-names", "add", ".", "acc40_t")
            self.assertEqual(self.settings(root)["compiler_names"], ["acc40_t"])
        with self.subTest("trust"):
            root = self.tools(f"p4/{name}")[0]
            self.in_the_folder(root, "trust", ".")
            self.in_the_folder(root, "export", ".")
        with self.subTest("trust, a twin folder"):
            root = self.out_folder(f"p5/{name}")[0]
            twin = str(self.tmp / "chosen")
            self.in_the_folder(root, "trust", ".", "--twin", twin)
            self.in_the_folder(root, "export", ".", "--out", twin, "--out-from-config")

    def test_the_project(self):
        for rel in self.FOLDERS:
            for way in (self.restore, self.neutral, self.accept, self.accept_in_the_list, self.compiler_names,
                        self.other_twin, self.named_twin, self.out_folder, self.tools):
                with self.subTest(way=way.__name__, rel=rel):
                    root, command = way(f"{way.__name__}/{rel}")
                    self.assertIn('"PROJECT"', command.split())
                    said = self.said
                    if way == self.accept_in_the_list:
                        said = (root / ".doppel" / "import_review.txt").read_text(encoding="utf-8")
                    self.assertEqual(self.paths(said, self.PROJECT), {str(root)})

    def test_the_twin_folder(self):
        for n, folder in enumerate(self.FOLDERS):
            with self.subTest(folder):
                command = self.out_folder(f"p{n}", folder)[1]
                self.assertEqual(command.split()[-2:], ["--twin", '"FOLDER"'])
                self.assertEqual(self.paths(self.said, self.TWIN), {str(self.tmp / folder)})
                self.assertEqual(self.paths(self.said, self.PROJECT), set())

    def test_a_member_of_a_set(self):
        self.assertEqual(self.set_member("work (new)").split()[-1], '"PROJECT"')
        self.assertEqual(self.paths(self.said, self.PROJECT), {f"//{self.name}/share/work (new)"})

    def test_a_member_of_a_set_with_a_line_break(self):
        """The name in the file is judged, not the one that is shown."""
        self.assertEqual(self.set_member("a\nb").split()[-1], '"PROJECT"')
        self.assertEqual(self.paths(self.said, self.PROJECT), {f"//{self.name}/share/a b"})

    def test_guard_the_start_of_a_trust_command(self):
        """The VS Code extension finds these messages by this start, whatever the folder is called."""
        for rel in (*ORDINARY, *self.FOLDERS):
            for way in (self.other_twin, self.named_twin, self.out_folder, self.tools):
                with self.subTest(way=way.__name__, rel=rel):
                    self.assertTrue(way(f"{way.__name__}/{rel}")[1].startswith('doppel trust "'))
            with self.subTest(way="set_member", rel=rel):
                self.assertTrue(self.set_member(rel).startswith('doppel trust "'))

    def test_guard_an_ordinary_path_needs_no_such_line(self):
        for n, folder in enumerate(ORDINARY):
            with self.subTest(folder):
                self.out_folder(f"p{n}/{folder}", folder)
                self.assertNotIn(" stands for ", self.said)
                self.assertNotIn(self.NOT_COPIED, self.said)


class OrdinaryFolders(Commands):
    """The command names the project, as one word."""

    def first_word(self, command: str, start: str) -> str:
        found = re.match(r'"([^"]*)"(?: |$)|(\S+)', command[len(start):].lstrip())
        self.assertIsNotNone(found)
        return found.group(1) or found.group(2)

    def test_guard_the_project_is_named(self):
        for rel in ORDINARY:
            for way, start in ((self.restore, "doppel init"), (self.accept, "doppel import"),
                               (self.compiler_names, "doppel compiler-names add"), (self.other_twin, "doppel trust"),
                               (self.named_twin, "doppel trust"), (self.out_folder, "doppel trust"),
                               (self.tools, "doppel trust")):
                with self.subTest(way=way.__name__, rel=rel):
                    root, command = way(f"{way.__name__}/{rel}")
                    self.assertEqual(self.first_word(command, start), str(root))

    def test_guard_names_and_folders_after_the_project(self):
        tokens = self.accept("p1")[1].split(" --accept ")[1].split()
        self.assertEqual(set(tokens), {"fn_9999", "v_9998"})        # all of them, and nothing else after them
        self.assertEqual(self.compiler_names("p2")[1].split('"')[-1].split(), ["acc40_t"])
        for n, folder in enumerate(ORDINARY):
            with self.subTest(folder):
                command = self.out_folder(f"q{n}", folder)[1]
                self.assertEqual(self.first_word(command, command.split("--twin")[0] + "--twin"),
                                 str(self.tmp / folder))

    def test_guard_a_member_of_a_set(self):
        self.assertIn("share/gauge", self.set_member("gauge"))

    def test_guard_the_neutral_folder(self):
        root, command = self.neutral("plain-name_1.0")
        self.assertEqual(self.first_word(command, "doppel init"), str(root))

    def test_the_neutral_folder_with_a_blank(self):
        root, command = self.neutral("two words")
        self.assertEqual(self.first_word(command, "doppel init"), str(root))


class CommandsInTheSource(unittest.TestCase):
    def test_guard_a_folder_in_a_command(self):
        """For a message that is added later: the first value of a command, and the value of an option that takes a
        folder, come from ``in_command``. Only f-strings are looked at, each one by itself."""
        behind = re.compile(r"(?:doppel [a-z][a-z-]*(?: [a-z]+)?|--(?:out|set|to|twin|twin-root)) [\"']?$")
        seen, others = 0, []
        for file in sorted((Path(__file__).resolve().parents[1] / "doppelcode").rglob("*.py")):
            for text in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                before = ""
                for part in text.values if isinstance(text, ast.JoinedStr) else ():
                    if isinstance(part, ast.Constant):
                        before += part.value
                        continue
                    value = ast.unparse(part.value)
                    if behind.search(before):
                        if value.startswith(("in_command(", "places.in_command(")):
                            seen += 1
                        elif value not in ("args.action", "example"):       # words of the program itself
                            others.append(f"{file.name}: {value}")
                    before += "{}"
        self.assertEqual(others, [])
        self.assertTrue(seen, "no command found: the search does not work any more")


if __name__ == "__main__":
    unittest.main()
