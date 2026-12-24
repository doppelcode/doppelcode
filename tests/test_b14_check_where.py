"""What check says about a Python tool that uses a serial library.

* The version is 0.7.0b14 (doppel --version and pip show agree).
* ``port`` that the twin keeps as the serial library's name (a keyword argument, an attribute) is a hint, also when
  the project folder's name contains it ("ZelPort_Frame_Logger" is not a codename word by word); a word in
  sensitive_terms stays a leak. Every leak line says where it is: in code, in a string, in a comment, in a text file
  or in a file name, so the user knows which fix applies (allow the word, or hide strings).
* A docstring "Connect/disconnect" is not a path: it must not give "Connect" a folder alias, or every string
  "Connect" would be reported as a file name the twin shows. A real file name opened by the code stays a finding.
Fixtures are invented.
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

from doppelcode import __version__  # noqa: E402
from doppelcode import cli  # noqa: E402
from doppelcode.project import Project  # noqa: E402

TOOL = '''import json
import serial

SETTINGS_FILE = "bench_settings.json"


class BenchReader:
    """Reads sample frames from a serial line"""

    def __init__(self, port, baudrate):
        self.port = port
        self.baudrate = baudrate
        self.link = None

    def open_link(self):
        try:
            self.link = serial.Serial(port=self.port, baudrate=self.baudrate, timeout=0.1)
        except OSError as e:
            raise RuntimeError(f"cannot open {self.port}: {e}")


class BenchSession:
    def __init__(self, reader):
        self.reader = reader
        self.window = 0
        self.start_title = "Connect"
        self.hint_title = "Connect to see the rate"
        self.port_title = "Line port:"
        self.quasar_offset = 0
        self.gain_title = "Quasar gain"
        with open(SETTINGS_FILE) as f:
            self.settings = json.load(f)

    def port_choices(self):
        return [self.port_title]

    def toggle_auto_capture(self):
        """Toggle the auto capture"""
        return self.window

    def toggle_link(self):
        """Connect/disconnect"""
        print(f"Samples in window: {self.window}")
        # quasar line: the Port to open
        self.quasar_gain = 2
'''


class _Base(unittest.TestCase):
    folder = "ZelPort_Frame_Logger"
    config: dict = {}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b14w_")).resolve()
        self.root = self.tmp / self.folder
        self.root.mkdir()
        (self.root / "bench_tool.py").write_text(TOOL, encoding="utf-8")
        (self.root / "bench_settings.json").write_text('{"port": "COM3"}\n', encoding="utf-8")
        (self.root / ".doppel").mkdir()
        cfg = {"hide_output_strings": True, "comments": "hide", "strings": "scrub", **self.config}
        (self.root / ".doppel" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        Project(self.root, self.tmp / "tw").export()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self):
        return Project(self.root).check(compile_check=False)

    @staticmethod
    def parts(rep) -> set[str]:
        return {t.split("'")[1] for _rel, _line, items in rep.leak_items for k, t in items if k == "name part"}


class Version(unittest.TestCase):
    def test_the_version_is_b15_post2(self):
        self.assertEqual(__version__, "0.7.0b15.post2")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--version"])
        self.assertEqual(out.getvalue().strip(), "DoppelCode 0.7.0b15.post2")


class LibraryWordInFolderName(_Base):
    def test_port_the_twin_keeps_is_a_hint_even_when_the_folder_name_has_it(self):
        rep = self.check()
        self.assertNotIn("port", self.parts(rep), rep.leaks)
        self.assertIn("port", rep.part_hint_words, "reported as a hint, not dropped")
        self.assertIn("quasar", self.parts(rep), "a part only the project's names have stays a leak")


class SensitiveTermStaysALeak(_Base):
    config = {"sensitive_terms": ["port"]}

    def test_a_word_the_owner_named_sensitive_is_never_a_library_hint(self):
        rep = self.check()
        self.assertTrue(any(k == "sensitive term" and t == "port" for _r, _l, items in rep.leak_items
                            for k, t in items), rep.leaks)


class WhereEachLeakIs(_Base):
    def test_every_leak_line_says_code_string_comment_text_or_file_name(self):
        rep = self.check()
        self.assertEqual(set(rep.leak_where), {(rel, line) for rel, line, _ in rep.leak_items})
        lines = TOOL.splitlines()
        twin_of = {r: b["twin"] for r, b in Project(self.root).vault.baseline.items()}
        at = {(rel, line): w for (rel, line), w in rep.leak_where.items()}
        # "Toggle the auto capture" (a docstring) and "Quasar gain" (a title) are text in strings; "Samples in
        # window" is printed, and the twin hides printed text (hide_output_strings): no leak there
        doc = lines.index('        """Toggle the auto capture"""') + 1
        title = lines.index('        self.gain_title = "Quasar gain"') + 1
        printed = lines.index('        print(f"Samples in window: {self.window}")') + 1
        mod = twin_of["bench_tool.py"]
        self.assertEqual(at.get((mod, doc)), "string", rep.leaks)
        self.assertEqual(at.get((mod, title)), "string", rep.leaks)
        self.assertNotIn((mod, printed), at)
        # the real data file the code opens by name: in code, and the file itself is in the twin under its name
        cfg_line = lines.index('SETTINGS_FILE = "bench_settings.json"') + 1
        self.assertTrue(any(rel == mod and line == cfg_line for rel, line, _ in rep.leak_items), rep.leaks)
        self.assertEqual(at[(mod, cfg_line)], "string")

    def test_the_printed_lines_and_the_json_list_carry_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["check", str(self.root), "--no-compile", "--leaks-all"])
        lines = out.getvalue().splitlines()
        start = next(i for i, ln in enumerate(lines) if ln.startswith("leaks:"))
        printed = []
        for ln in lines[start + 1:]:
            if not ln.startswith("  "):
                break
            if ln.startswith(("  mod_", "  bench")):
                printed.append(ln)
        self.assertTrue(printed)
        self.assertTrue(all(ln.rstrip().endswith(("[code]", "[string]", "[comment]", "[text file]", "[file name]",
                                                  "[code, string]", "[string, comment]", "[code, comment]"))
                            for ln in printed), printed)
        items = json.loads((self.root / ".doppel" / "leaks.json").read_text(encoding="utf-8"))
        self.assertEqual(items["version"], 1)
        self.assertTrue(items["items"])
        for it in items["items"]:
            self.assertEqual(set(it), {"file", "line", "kind", "text", "word", "where"})
            self.assertIn(it["where"], ("code", "string", "comment", "text file", "file name"))
        kinds = {(it["kind"], it["word"]) for it in items["items"]}
        self.assertIn(("name part", "quasar"), kinds)


class SlashInProseIsNoPath(_Base):
    def test_connect_slash_disconnect_gives_no_folder_alias_and_no_file_name_leak(self):
        vault = Project(self.root).vault
        self.assertNotEqual(vault.data["kinds"].get("Connect"), "dir", "prose with a slash is not a folder")
        rep = self.check()
        self.assertFalse([1 for _r, _l, items in rep.leak_items for k, t in items if t == "Connect"], rep.leaks)

    def test_an_older_vault_with_that_alias_is_cleaned_by_the_next_export(self):
        # an older vault: "Connect" with a folder alias, active in the twin
        p = Project(self.root)
        p.vault.assign("Connect", "dir", "kind", set())
        p.vault.save()
        Project(self.root, self.tmp / "tw").export()
        rep = self.check()
        self.assertFalse([1 for _r, _l, items in rep.leak_items for k, t in items if t == "Connect"], rep.leaks)

    def test_a_real_path_in_a_string_still_gets_its_alias(self):
        (self.root / "data").mkdir()
        (self.root / "data" / "rates.csv").write_text("1,2\n", encoding="utf-8")
        src = (self.root / "bench_tool.py").read_text(encoding="utf-8")
        (self.root / "bench_tool.py").write_text(src + 'LOG_DIR = "data/archive"\nDEV = "/dev/ttyUSB"\n',
                                                 encoding="utf-8")
        Project(self.root, self.tmp / "tw").export()
        kinds = Project(self.root).vault.data["kinds"]
        self.assertEqual(kinds.get("archive"), "data", "data/archive: 'data' is a folder of the project")
        self.assertEqual(kinds.get("ttyUSB"), "data", "a path from the root is a path")


if __name__ == "__main__":
    unittest.main()
