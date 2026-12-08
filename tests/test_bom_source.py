"""A Python file saved with a UTF-8 byte order mark (U+FEFF at the start, as some Windows editors write it).

Python runs such a file. DoppelCode must treat it as the same code without the mark:
* export renames every name (methods, attributes and parameters too, not only the class names);
* the twin keeps the mark, and the round trip gives the original bytes back;
* check compares the syntax trees of the file instead of reporting it NOT CHECKED;
* positions on line 1 still count the mark, so they match the text that holds it.
Fixtures are invented.
"""

from __future__ import annotations

import ast
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from doppelcode import pyparse  # noqa: E402
from doppelcode.project import Project  # noqa: E402

BOM = b"\xef\xbb\xbf"

GAUGE = '''"""Gauge unit."""


class FlowGauge:
    def __init__(self, scale_factor):
        self.scale_factor = scale_factor

    def gauge_reading(self, raw_value):
        return raw_value * self.scale_factor


meter = FlowGauge(2)
print(meter.gauge_reading(21))
'''

OWN_NAMES = ("FlowGauge", "scale_factor", "gauge_reading", "raw_value", "meter")


class BomPythonFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_bom_")).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self, folder: str, data: bytes) -> tuple[Path, bytes]:
        root = self.tmp / folder
        root.mkdir()
        (root / "flow.py").write_bytes(data)
        Project(root, self.tmp / (folder + "_twin")).export()
        twin = next((self.tmp / (folder + "_twin")).glob("*.py"))
        return root, twin.read_bytes()

    def test_every_name_is_renamed(self):
        _root, twin = self.export("meter_bom", BOM + GAUGE.encode("utf-8"))
        text = twin.decode("utf-8")
        for name in OWN_NAMES:
            self.assertNotIn(name, text, "a name of the project reached the twin")

    def test_same_twin_as_without_the_mark(self):
        _a, with_mark = self.export("meter_a", BOM + GAUGE.encode("utf-8"))
        _b, without = self.export("meter_b", GAUGE.encode("utf-8"))
        self.assertTrue(with_mark.startswith(BOM), "the twin keeps the mark")
        self.assertEqual(with_mark[len(BOM):], without)

    def test_check_compares_the_file(self):
        root, _twin = self.export("meter_bom", BOM + GAUGE.encode("utf-8"))
        rep = Project(root).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.not_checked, [])
        self.assertEqual((rep.python_checked, rep.python_differ), (1, []))

    def test_line_one_positions_count_the_mark(self):
        src = "﻿span = 1\n"
        tree = pyparse.parse(src)
        name = next(n for n in ast.walk(tree) if isinstance(n, ast.Name))
        line = src.splitlines()[0].encode("utf-8")
        self.assertEqual(line[name.col_offset:name.end_col_offset], b"span")
        self.assertEqual(name.lineno, 1)

    def test_a_mark_inside_the_code_is_still_an_error(self):
        with self.assertRaises(SyntaxError):
            pyparse.parse("span = 1\n﻿span = 2\n")


if __name__ == "__main__":
    unittest.main()
