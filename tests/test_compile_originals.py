"""The compile check looks at the original files before a compiler gets them, as it does at the twin.

An original that names a file by a path with two slashes at its start keeps the compile check from running, and check
names it. No compiler runs in these tests: the function that starts it is replaced and writes down what it was asked.
Fixtures are invented.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_named_folders import Base  # noqa: E402
from tests.test_places import folder_link  # noqa: E402
from tests.test_state_folder import remove_link  # noqa: E402
from doppelcode import places  # noqa: E402
from doppelcode.project import Project  # noqa: E402

CODE = "int soften(int chunk)\n{\n    return chunk * 2;\n}\n"
# {n}: the name as it is; {e}: the name inside a C string
FORMS = {
    "plain": '#include "{n}"\n',
    "angle": "#include <{n}>\n",
    "blanks": '  #  include   "{n}"\n',
    "question": '#if __has_include("{n}")\n#endif\n',
    "macro": '#define WHERE "{n}"\n#include WHERE\n',
    "macro angle": "#define WHERE <{n}>\n#include WHERE\n",
    "continued": '#include \\\n"{n}"\n',
    "continued word": '#inc\\\nlude "{n}"\n',
    "continued, Windows lines": '#include \\\r\n"{n}"\r\n',
    "other sign": '%:include "{n}"\n',
    "comment before": '/* a */ #include "{n}"\n',
    "comment over two lines": '#include /* a\n*/ "{n}"\n',
    "comment over two lines, angle": "#include /* a\n*/ <{n}>\n",
    "line comment first": '// a /*\n#include /* b\n*/ "{n}"\n',
    "in a comment": '/* #include "{n}" */\n',
    "assembly": 'asm(".incbin \\"{e}\\"");\n',
    "assembly include": 'asm(".include \\"{e}\\"");\n',
    "assembly in pieces": 'asm(".incbin "\n    "\\"{e}\\"");\n',
    "a header taken in whole": 'import "{n}";\n',
    "a header taken in whole, angle": "  export  import <{n}>;\n",
    "a header taken in whole, comment": '/* a */ import /* b */ "{n}";\n',
}
FINE = {
    "above": '#include "../x.h"\n',
    "a drive": '#include "C:/none/x.h"\n',
    "from the start": "#include </none/x.h>\n",
    "an address": '#define HELP "https://example.com//x"\n',
    "two slashes only": '#define MARK "//"\n',
    "a comment": '#include "x.h" // "x"\n#include "x.h" //x\n#include "x.h"//x\n#include <x.h>//x\n',
    "no directive": 'const char *mark = "//none/x";\n',
}


class CompileOriginals(Base):
    def setUp(self):
        super().setUp()
        self.calls: list[list[str]] = []
        compiler = str(self.tmp / "cc")
        for name in ("find_compiler", "find_cxx_compiler"):
            change = mock.patch(f"doppelcode.headers.{name}", return_value=compiler)
            change.start()
            self.addCleanup(change.stop)
        self.others = looked_at.other_places("x.h")

    def exported_c(self, rel: str = "one", **config) -> Path:
        root = self.project(rel, **config)
        (root / "m.c").write_text('#include "m.h"\n' + CODE, encoding="utf-8")
        (root / "m.h").write_text("int soften(int chunk);\n", encoding="utf-8")
        with mock.patch("doppelcode.headers.find_compiler", return_value=None):
            Project(root).export()
        return root

    def start(self, args, **_kwargs):
        self.calls.append([str(a) for a in args])
        return subprocess.CompletedProcess(args, 0, "", "")

    def check(self, root: Path, *more: str) -> str:
        """The output of check, with the compiler replaced."""
        self.calls.clear()
        fake = types.SimpleNamespace(run=self.start, CompletedProcess=subprocess.CompletedProcess,
                                     SubprocessError=subprocess.SubprocessError)
        with mock.patch("doppelcode.project.subprocess", fake):
            _code, out, err = self.run_cli("check", str(root), *more)
        self.assertNotIn("Traceback", err)
        return out

    @staticmethod
    def put(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))              # the line ends as they are

    def test_every_form(self):
        root = self.exported_c()
        for label, form in FORMS.items():
            for name in self.others:
                self.put(root / "m.c", form.replace("{n}", name).replace("{e}", name.replace("\\", "\\\\")) + CODE)
                with self.subTest(form=label, name=name):
                    out = self.check(root)
                    self.assertEqual(self.calls, [])
                    self.assertEqual(out.count("NOT CHECKED m.c: "), 1, out)

    def test_one_line_for_each_file(self):
        root = self.exported_c(exclude=["third/*"])
        for rel in ("m.h", "new.h", "third/t.h"):           # known, not exported yet, not renamed
            self.put(root / rel, f'#include "{self.others[0]}"\n#include <{self.others[0]}>\n')
        out = self.check(root)
        self.assertEqual(self.calls, [])
        for rel in ("m.h", "new.h", "third/t.h"):
            self.assertEqual(out.count(f"NOT CHECKED {rel}: "), 1, out)
        self.assertNotIn("NOT CHECKED m.c", out)

    def test_the_machine_code_is_not_called_identical(self):
        root = self.exported_c()
        self.put(root / "m.c", f'#include "{self.others[0]}"\n' + CODE)
        out = self.check(root, "--objects")
        self.assertEqual(self.calls, [])
        self.assertIn("machine code: not compared", out)
        self.assertNotIn("identical", "".join(ln for ln in out.splitlines() if ln.startswith("machine code")))

    def test_named_also_when_the_twin_has_it_too(self):
        root = self.exported_c()
        self.put(root / "m.c", f'#include "{self.others[0]}"\n' + CODE)
        with mock.patch("doppelcode.headers.find_compiler", return_value=None):
            Project(root).export()
        out = self.check(root)
        self.assertEqual(self.calls, [])
        self.assertIn("NOT RUN", out)
        self.assertEqual(out.count("NOT CHECKED m.c: "), 1, out)

    def twin_file(self, root: Path, rel: str) -> Path:
        vault = self.vault(root)
        return Path(vault["twin"]) / vault["baseline"][rel]["twin"]

    def test_the_twin_is_looked_at_in_the_same_way(self):
        """In addition to its own rule for includes. A new file, and one that is not renamed, are looked at too."""
        root = self.exported_c(exclude=["third/*"])
        self.put(root / "third" / "t.h", "int near_by;\n")
        with mock.patch("doppelcode.headers.find_compiler", return_value=None):
            Project(root).export()
        known, third = self.twin_file(root, "m.c"), self.twin_file(root, "third/t.h")
        for path in (known, third, known.with_name("added.h")):
            before = path.read_bytes() if path.exists() else b""
            for label, form in FORMS.items():
                for name in self.others:
                    text = form.replace("{n}", name).replace("{e}", name.replace("\\", "\\\\"))
                    path.write_bytes(text.encode("utf-8") + before)
                    with self.subTest(file=path.name, form=label, name=name):
                        out = self.check(root)
                        self.assertEqual(self.calls, [])
                        self.assertIn("compile:     NOT RUN - the twin", out)
                        self.assertNotIn("NOT CHECKED", out)
            path.write_bytes(before)

    def test_a_text_the_user_wrote_is_no_fault_of_the_twin(self):
        """The export brings such a macro into the twin, with other names in it."""
        root = self.exported_c(strings="keep")
        self.put(root / "m.c", '#define LINE "\\\\n"\n#define PLACE "//soften/x"\n' + CODE)
        with mock.patch("doppelcode.headers.find_compiler", return_value=None):
            Project(root).export()
        out = self.check(root)
        self.assertEqual(self.calls, [])
        self.assertEqual(out.count("NOT CHECKED m.c: "), 1, out)
        self.assertNotIn("the twin includes files outside itself", out)
        self.assertIn("compile:     NOT RUN - ", out)

    def test_other_text_in_the_twin_is_compiled_as_before(self):
        root = self.exported_c()
        path = self.twin_file(root, "m.c")
        before = path.read_bytes()
        for label in ("an address", "two slashes only", "a comment", "no directive"):
            path.write_bytes(FINE[label].encode("utf-8") + before)
            with self.subTest(form=label):
                self.check(root)
                self.assertTrue(any(call[-1] == str(path) for call in self.calls), self.calls)

    @unittest.skipUnless(os.name == "nt", "what a link says tells the computer on Windows only")
    def test_a_link_to_another_place_in_the_project(self):
        """A compiler follows a link by itself, when a file names something below it."""
        root = self.exported_c()
        far = self.tmp / "far"
        far.mkdir()
        self.assertTrue(folder_link(root / "lib", far))
        self.addCleanup(os.rmdir, root / "lib")
        self.put(root / "m.c", '#include "lib/x.h"\n' + CODE)
        with mock.patch.object(places, "LEAVE_OUT_LINKS_OUTSIDE", False, create=True):
            self.check(root)
        self.assertTrue(self.calls)                         # a link on this computer, with the switch off
        for ignore in ([], ["lib"]):
            (root / ".doppel" / "config.json").write_text(json.dumps({"ignore": ignore}), encoding="utf-8")
            with self.subTest(ignore=ignore), mock.patch.object(places, "_link_text", return_value=self.others[0]):
                out = self.check(root)
                self.assertEqual(self.calls, [])
                self.assertIn("compile:     NOT RUN", out)
                self.assertEqual(out.count("NOT CHECKED lib: a link to a place"), 1, out)
                self.assertNotIn(self.WAY_OUT, out)         # ignored or not, it stops the compile check

    WAY_OUT = 'With this link or its folder on "ignore" in .doppel/config.json it does not stop the compile check'

    def test_a_link_out_of_the_project(self):
        """To a place on this computer: left out, so no compiler starts. On the ignore list it does not count."""
        root = self.exported_c()
        far = self.tmp / "far"
        far.mkdir()
        self.assertTrue(folder_link(root / "lib", far))
        self.addCleanup(remove_link, root / "lib")
        out = self.check(root)
        self.assertEqual(self.calls, [])
        self.assertIn("compile:     NOT RUN", out)
        self.assertEqual(out.count(f"NOT CHECKED lib: {places.LINK_OUTSIDE}"), 1, out)
        self.assertEqual(out.count(self.WAY_OUT), 1, out)
        with mock.patch.object(places, "outside_file", return_value="program", create=True):
            out = self.check(root)                          # to a file that export does not take: no failure of its own
        self.assertEqual(self.calls, [])
        self.assertIn("compile:     NOT RUN", out)
        self.assertNotIn("left out:", out)
        (root / ".doppel" / "config.json").write_text(json.dumps({"ignore": ["lib"]}), encoding="utf-8")
        out = self.check(root)
        self.assertTrue(self.calls)
        self.assertNotIn("NOT CHECKED lib", out)
        far.rmdir()                                         # now a link to nothing: it is named, nothing more
        (root / ".doppel" / "config.json").write_text(json.dumps({"ignore": []}), encoding="utf-8")
        out = self.check(root)
        self.assertTrue(self.calls)
        self.assertNotIn("NOT CHECKED lib", out)
        self.assertRegex(out, r"(?m)^links: +1 not followed \(a link to nothing\): lib$")

    def test_other_names_are_compiled_as_before(self):
        root = self.exported_c()
        for label, text in FINE.items():
            self.put(root / "m.c", text + CODE)
            with self.subTest(form=label):
                out = self.check(root)
                self.assertTrue(any(call[-1] == str(root / "m.c") for call in self.calls), self.calls)
                self.assertNotIn("NOT CHECKED m.c", out)


if __name__ == "__main__":
    unittest.main()
