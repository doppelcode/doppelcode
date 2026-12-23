"""A withheld C++ function with a long, unusual return type must not stall export.

The return type is read to write the stub of the withheld function. The qualifier before the function's name
(``Class::``, ``ns ::``) is cut off; what is left must stay exactly the same as before, so the pattern it had before
is kept here and compared.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import doppel_home, in_time  # noqa: E402,F401  (the run's temporary per-user folder)

from doppelcode import withhold  # noqa: E402

BEFORE = re.compile(r"(?:\w+\s*(?:<[^<>]*>)?\s*::\s*)+$")
LONG = 200_000          # the search from the front needed many minutes for this


def read(head: str) -> str | None:
    src = head + " f("
    return withhold.return_type(src, len(src), "f")


class ReturnTypeTests(unittest.TestCase):
    def test_long_types_end_in_time(self):
        for name, text in {"a space before the colons": "a ::" * 40 + " x", "with arguments": "a <b> ::" * 40 + " x",
                           "spaces on both sides": "a  ::  " * 40 + " x", "no space": "a::" * LONG + " x",
                           "one long word": "a" * LONG, "a long argument": "a<" + "0" * LONG}.items():
            with self.subTest(name):
                src = text + " f("
                self.assertEqual(in_time.call("withhold", "return_type", src, len(src), "f"),
                                 [" ".join(text.split())])
        with self.subTest("a long qualifier, cut off"):
            src = "int " + "a::" * LONG + "f("
            self.assertEqual(in_time.call("withhold", "return_type", src, len(src), "f"), ["int"])

    def test_long_rows_of_openings_without_an_end(self):
        """What stands before the type and is left out (`[[...]]`, `__attribute__((...))`, `__declspec(...)`,
        `template <...>`), opened many times and never closed. A type with '(' or '[' cannot be read: None."""
        for opening, want in {"[[ ": None, "__attribute__((": None, "__declspec(": None,
                              "template<": "template<" * (LONG // 2)}.items():
            with self.subTest(opening):
                src = opening * (LONG // 2) + " f("
                self.assertEqual(in_time.call("withhold", "return_type", src, len(src), "f"), [want])

    def test_same_type_as_before_for_every_short_text(self):
        cut = 0
        for n in range(8):
            for chars in itertools.product("a :<>", repeat=n):
                head = "".join(chars)
                text = head.strip()
                old = BEFORE.sub("", text)
                cut += old != text
                if read(head) != " ".join(old.split()):
                    self.fail(f"{head!r}: before {old!r}, now {read(head)!r}")
        self.assertGreater(cut, 100)             # the comparison saw qualifiers that are cut off

    def test_known_types(self):
        for head, want in {"int ns::": "int", "int ns ::": "int", "int ns:: ": "int", "int a::b ::": "int",
                           "std::string T<int>::": "std::string", "std::string T<int> ::": "std::string",
                           "std::vector<int> T <int> :: ": "std::vector<int>", "Radio::": "",
                           "ns::T": "ns::T", "const ns::T &": "const ns::T &"}.items():
            self.assertEqual(read(head), want, head)


class ExportTests(unittest.TestCase):
    def test_export_ends(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_type_")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        orig, twin = tmp / "proj", tmp / "twin"
        (orig / "core").mkdir(parents=True)
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({"core_modules": ["core/"]}), encoding="utf-8")
        (orig / "core" / "main.cpp").write_text("a ::" * 40 + " x f(void)\n{\n    return 0;\n}\n", encoding="utf-8")
        got = in_time.command("export", orig, "--out", twin)
        self.assertIsNotNone(got, "export did not end")
        self.assertEqual(got[0], 0, got[1])


if __name__ == "__main__":
    unittest.main()
