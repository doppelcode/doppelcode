"""In a working set, each project's text is renamed with its own vault only.

Found in a chat test: a Python project's request text showed "B (T_0025)": 255 where its code has "B (uint8)": 255;
T_0025 was the C project's twin name for its typedef uint8. A line or code block that points to one project (its
folder in a path, or a name outside string literals that only its vault knows) is translated with that vault only;
a word in a string literal is never evidence. Fixtures are invented (valve_ctl in C, port_tool in Python).
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli
from doppelcode.project import Project

TYPES_H = """typedef unsigned char uint8;
typedef signed char int8;
typedef unsigned short uint16;
typedef unsigned int uint32;
uint8 valve_level(uint16 raw);
"""
VALVE_C = """#include "types.h"
uint8 valve_level(uint16 raw)
{
    int8 d = 0;
    uint32 t = raw;
    return (uint8)(t + d);
}
"""
DECODE_PY = """FORMATS = {
    "B (uint8)": 255,
    "b (int8)": 127,
    "H (uint16)": 65535,
    "I (uint32)": 1,
    "Q (uint64)": 2,
}


def decode_frame(data):
    return FORMATS.get(data)
"""


class OwnVaultOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_own_")).resolve()
        self.valve = self.make("valve_ctl", {"src/types.h": TYPES_H, "src/valve.c": VALVE_C}, 1)
        self.port = self.make("port_tool", {"decode.py": DECODE_PY}, 2)
        self.set_file = self.tmp / "set.json"
        self.set_file.write_text(json.dumps({"members": [{"n": 1, "root": str(self.valve.root)},
                                                         {"n": 2, "root": str(self.port.root)}]}), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str], n: int) -> Project:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        Project(root, self.tmp / "set" / f"project_{n}").export()
        return Project(root)

    def to_twin(self, text: str) -> str:
        raw, err = io.BytesIO(), io.StringIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", new=out), contextlib.redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            code = cli.main(["translate", "--set", str(self.set_file), "--to-twin", "--json", "--text", text])
        out.flush()
        self.assertIn(code, (0, 3), err.getvalue())
        return json.loads(raw.getvalue().decode("utf-8"))["text"]

    def test_the_fixture_c_vault_renames_the_type_names_and_the_python_twin_keeps_them(self):
        """Without this the tests below would pass vacuously."""
        for t in ("uint8", "int8", "uint16", "uint32"):
            self.assertRegex(self.valve.vault.words.get(t, ""), r"^T_", t)
            self.assertNotIn(t, self.port.vault.words)
        twin = (self.tmp / "set" / "project_2" / "decode.py").read_text(encoding="utf-8")
        self.assertIn('"B (uint8)": 255', twin)

    def test_a_python_code_block_keeps_its_strings(self):
        text = self.to_twin('Why does decode_frame miss some?\n```\nFORMATS = {\n    "B (uint8)": 255,\n'
                            '    "b (int8)": 127,\n    "Q (uint64)": 2,\n}\n```')
        self.assertIn('"B (uint8)": 255', text, text)
        self.assertIn('"b (int8)": 127', text)
        self.assertNotRegex(text, r"T_\d", "no C type name in the Python project's text")
        self.assertIn(self.port.vault.words["FORMATS"], text, "the block's own names are renamed")

    def test_a_line_with_the_python_projects_path_uses_its_vault_only(self):
        text = self.to_twin('In project_2/decode.py the entry "H (uint16)": 65535 is wrong.')
        self.assertIn('"H (uint16)": 65535', text)
        self.assertNotRegex(text, r"T_\d")

    def test_the_c_projects_own_text_still_gets_its_type_names(self):
        text = self.to_twin("Why does valve_level return uint8 and not uint16?")
        self.assertIn(self.valve.vault.words["uint8"], text)
        self.assertIn(self.valve.vault.words["uint16"], text)

    def to_twin_json(self, text: str) -> dict:
        raw, err = io.BytesIO(), io.StringIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", new=out), contextlib.redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            cli.main(["translate", "--set", str(self.set_file), "--to-twin", "--json", "--text", text])
        out.flush()
        return json.loads(raw.getvalue().decode("utf-8"))

    def test_a_line_about_no_project_keeps_a_quoted_word_another_twin_already_shows(self):
        """A line that names no project, quoting the Python project's string: the word is text in the
        Python twin, so it is not the C project's type name (it was "B (T_0001)")."""
        data = self.to_twin_json('Why is "B (uint8)": 255 rejected?')
        self.assertIn('"B (uint8)": 255', data["text"])
        self.assertNotRegex(data["text"], r"T_\d")
        self.assertFalse([w for w in data.get("warnings", []) if w.get("text") == "uint8"], data.get("warnings"))

    def test_a_quoted_name_no_other_twin_shows_is_still_renamed(self):
        """Privacy first: a real name only the C project has, quoted in a line about no project, is still renamed."""
        text = self.to_twin('Why is "valve_level" slow?')
        self.assertNotIn("valve_level", text)
        self.assertIn(self.valve.vault.words["valve_level"], text)

    def test_a_line_about_both_projects_is_unchanged_behavior(self):
        text = self.to_twin("Compare valve_level and decode_frame.")
        self.assertIn(self.valve.vault.words["valve_level"], text)
        self.assertIn(self.port.vault.words["decode_frame"], text)


if __name__ == "__main__":
    unittest.main()
