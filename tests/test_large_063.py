"""Fixes for large codebases."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import headers, pyparse, secretconst  # noqa: E402
from doppelcode.project import LEAK_KINDS, Project, unsafe_includes  # noqa: E402


class Base(unittest.TestCase):
    NAME = "p"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_063_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str], config: dict) -> tuple[Path, Path]:
        orig, twin = self.tmp / self.NAME, self.tmp / f"{self.NAME}_twin"
        for rel, text in files.items():
            (orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        return orig, twin


class RelativeIncludeTests(Base):
    """'..' includes that stay inside the twin are compiled; leaving it, absolute, UNC are refused."""

    def test_rules(self):
        files = {"mod_0032.h", "src/mod_0433.h"}.__contains__
        src = ('#include "../mod_0032.h"\n#include "../src/mod_0433.h"\n#include "../../outside.h"\n'
               '#include "\\\\\\\\server\\\\share\\\\x.h"\n#include "C:\\\\x.h"\n#include "/etc/passwd"\n')
        self.assertEqual(unsafe_includes(src, 2, "celt/arm/x.c", files, ["celt", "src"]),
                         ['"../../outside.h"', '"\\\\\\\\server\\\\share\\\\x.h"', '"C:\\\\x.h"', '"/etc/passwd"'])
        self.assertEqual(unsafe_includes('#include "../src/mod_0433.h"\n', 1, "tests/t.c", files, ["", "src"]), [])
        # not next to the including file: searched in every -I folder, and from the root folder it escapes
        self.assertEqual(unsafe_includes('#include "../gone.h"\n', 1, "tests/t.c", files, ["", "src"]),
                         ['"../gone.h"'])
        self.assertEqual(len(unsafe_includes(src)), 6)                 # without the file: every '..' refused

    @unittest.skipUnless(headers.find_compiler(None), "no C compiler")
    def test_check_compiles_a_twin_with_parent_includes(self):
        orig, twin = self.project({
            "util.h": "int util_add(int a, int b);\n",
            "util.c": '#include "util.h"\nint util_add(int a, int b) { return a + b; }\n',
            "arm/fast.c": '#include "../util.h"\nint fast_twice(int a) { return util_add(a, a); }\n'}, {})
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(rep.unsafe_includes, [])
        self.assertEqual((rep.compiled, rep.compile_errors), (2, []))
        fast = next(p for p in twin.rglob("*.c") if "arm" in p.parent.name or p.parent != twin)
        fast.write_text('#include "../../outside.h"\n' + fast.read_text(encoding="utf-8"), encoding="utf-8")
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(len(rep.unsafe_includes), 1)
        self.assertEqual(rep.compiled, 0)


class LeakReportTests(Base):
    """Leaks grouped by kind, serious ones first, full list in a file, leak_allow, common build words."""

    NAME = "zorbo"
    FILES = {
        "zorbo.c": "int zorbo_enable_feature(int x) { return x; }\nint zorbo_version_get(void) { return 3; }\n",
        "CMakeLists.txt": ("cmake_minimum_required(VERSION 3.10)\nproject(zorbo C)\n"
                           "option(ZORBO_ENABLE_FEATURE \"x\" ON)\nset(TOOLS C:/tools/bin)\n"
                           "add_library(zorbo zorbo.c)\n")}

    def test_grouped_and_ordered(self):
        orig, twin = self.project(self.FILES, {})
        self.ai_writes_a_path(twin)
        rep = Project(orig).check(compile_check=False)
        kinds = {k for _, _, items in rep.leak_items for k, _ in items}
        self.assertIn("sensitive term", kinds)                       # the project folder name "zorbo"
        self.assertIn("absolute path", kinds)
        self.assertEqual(rep.leak_items[0][2][0][0], "absolute path")  # most serious first
        self.assertTrue(kinds <= set(LEAK_KINDS))
        text = " ".join(rep.leaks)
        for common in ("'enable'", "'feature'", "'version'", "'cmake'", "'option'"):
            self.assertNotIn(common, text)                           # build words are common
        self.assertTrue(Path(rep.leaks_file).is_file())
        lines = Path(rep.leaks_file).read_text(encoding="utf-8").splitlines()
        # then the hints, if any; 0.7.0b14: each line ends with where it is ("[text file]", "[string]", ...)
        self.assertEqual([re.sub(r" \[[a-z ,]+\]$", "", ln) for ln in lines[:len(rep.leaks)]], rep.leaks)
        self.assertTrue(all(re.search(r" \[[a-z ,]+\]$", ln) for ln in lines[:len(rep.leaks)]))

    @staticmethod
    def ai_writes_a_path(twin: Path) -> None:
        mk = twin / "CMakeLists.txt"
        mk.write_text(mk.read_text(encoding="utf-8") + "set(OUT C:/work/out)\n", encoding="utf-8")

    def test_leak_allow(self):
        orig, twin = self.project(self.FILES, {"leak_allow": ["zorbo", "C:/work/out"]})
        self.ai_writes_a_path(twin)
        rep = Project(orig).check(compile_check=False)
        kinds = {k for _, _, items in rep.leak_items for k, _ in items}
        self.assertEqual(kinds, {"absolute path"})                   # never suppressed

    def test_preprocessor_words_are_not_names(self):
        """An audio codec: a Python variable 'endif' was renamed, and every C '#endif' counted as a leak."""
        orig, _ = self.project({"parse.py": "def scan(lines):\n    endif = [l for l in lines if l]\n    return endif\n",
                                "a.c": '#include "config.h"\n#ifdef X\nint a(void) { return 1; }\n#endif\n'}, {})
        rep = Project(orig).check(compile_check=False)
        self.assertFalse([l for l in rep.leaks if "endif" in l or ": config" in l], rep.leaks)

    def test_build_language_words_not_renamed(self):
        """An audio codec: CMake 'endif()' became 'v_0056()' because a Python variable is called 'endif'."""
        orig, twin = self.project({
            "parse.py": "def scan(lines):\n    endif = [l for l in lines if l]\n    option = 1\n    return endif, option\n",
            "a.c": "#define USE_FAST 1\nint a(void) { return USE_FAST; }\n",
            "CMakeLists.txt": "if(WIN32)\n  option(USE_FAST \"x\" ON)\n  add_definitions(-DUSE_FAST)\nendif()\n",
            "rules.mk": "ifeq ($(OS),Windows_NT)\nCFLAGS += -DUSE_FAST\nendif\n"}, {})
        cm = (twin / "CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("endif()", cm)
        self.assertIn("option(", cm)
        self.assertRegex(cm, r"option\(M_\d{4} ")                         # the project's macro: renamed
        mk = next(twin.glob("*.mk")).read_text(encoding="utf-8")
        self.assertTrue(mk.rstrip().endswith("endif"), mk)
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertFalse([l for l in rep.leaks if "endif" in l or "option" in l], rep.leaks)

    def test_cli_summary_fits(self):
        import io
        from contextlib import redirect_stdout
        from doppelcode import cli
        orig, _ = self.project(self.FILES, {"rename_files": True, "comments": "scrub", "build_names": "keep"})
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["check", str(orig), "--no-compile", "--max-leaks", "2"])
        out = buf.getvalue()
        self.assertIn("by kind:", out)
        self.assertIn("leaks.txt", out)
        self.assertLessEqual(sum(1 for l in out.splitlines() if l.startswith("  ") and ":" in l and "by kind" not in l
                                 and "top files" not in l and "Fix:" not in l
                                 and "name parts by word" not in l and "leak_allow" not in l
                                 and "Words that may stay" not in l), 2)


class SuggestTests(Base):
    """Ranked candidates, one line per table, secret_files / secret_functions."""

    C = ("static const float coef[12] = {0.1f, 0.22f, 0.37f, 0.41f, 0.5f, 0.63f, 0.71f, 0.85f, 0.9f, 0.93f, "
         "0.97f, 0.99f};\n\nint gate(float x)\n{\n    float g = x * 0.12345f;\n    if (x > 0.731f) return 1;\n"
         "    return g > 0;\n}\n\nint other(float x)\n{\n    return x * 0.12345f > 2;\n}\n")

    def test_ranked(self):
        cands = secretconst.suggest(self.C, "f.c", "c")
        ranked = sorted(cands, key=secretconst.rank_key)
        self.assertEqual(ranked[0].text, "table of 12 numbers")
        self.assertEqual(sum(c.text.startswith("table") for c in cands), 1)          # one line per table
        rules = [c.rule for c in ranked]
        self.assertLess(rules.index("compared with a variable"), rules.index("tuned float"))

    def test_cli_top(self):
        import io
        from contextlib import redirect_stdout
        from doppelcode import cli
        orig, _ = self.project({"f.c": self.C}, {})
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["secrets", "suggest", str(orig), "--top", "2"])
        out = buf.getvalue()
        self.assertIn("The top 2, ranked", out)
        self.assertIn("table of 12 numbers", out.splitlines()[1])
        self.assertIn("Candidates per file:", out)

    def test_secret_functions_and_files(self):
        files = {"f.c": self.C, "g.c": "float g_scale(float x) { return x * 0.12345f; }\n"}
        orig, twin = self.project(files, {"secret_functions": ["f.c::gate"]})
        f_twin = next(t for t in (p.read_text(encoding="utf-8") for p in twin.glob("*.c")) if "K_" in t)
        gate, other = f_twin.split("\n\nint ")[1:3]
        self.assertNotIn("0.12345", gate)
        self.assertNotIn("0.731", gate)
        self.assertIn("0.12345", other)                                            # outside gate(): kept
        shutil.rmtree(self.tmp)
        self.tmp.mkdir()
        orig, twin = self.project(files, {"secret_files": ["f.c"]})
        texts = sorted(p.read_text(encoding="utf-8") for p in twin.glob("*.c"))
        f_twin = next(t for t in texts if "K_" in t)
        for v in ("0.731", "0.12345", "0.97f"):
            self.assertNotIn(v, f_twin)
        self.assertIn("0.12345", next(t for t in texts if t is not f_twin))      # g.c is not covered
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])


class LargeIdTests(Base):
    """A large C project: more than 9,999 comments; placeholders cmt_10000 and up were not restored (round trip failed
    for 634 files, and an import would have written the placeholders into the original)."""

    def test_ids_past_9999(self):
        files = {"a.c": "/* first */\nint a_one(void) { return 1; }\n"}
        orig, twin = self.project(files, {"comments": "hide", "strings": "hide"})
        vault = orig / ".doppel" / "vault.json"
        data = json.loads(vault.read_text(encoding="utf-8"))
        data["counters"] = {k: 9999 for k in ("cmt_", "str_", "v_", "fn_", "T_", "M_", "w_", "file_")}
        vault.write_text(json.dumps(data), encoding="utf-8")
        (orig / "b.c").write_text('/* second */\n/* third */\n#include <stdio.h>\nint b_two(int b_arg)\n{\n'
                                  '    /* fourth */\n    printf("Value %d\\n", b_arg);\n    return b_arg;\n}\n',
                                  encoding="utf-8")
        Project(orig).export()
        text = "".join(p.read_text(encoding="utf-8") for p in twin.rglob("*.c"))
        self.assertRegex(text, r"cmt_1000\d")
        self.assertRegex(text, r"(fn|v)_1000\d")
        rep = Project(orig).check(compile_check=False)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))
        b = next(p for p in twin.rglob("*.c") if "cmt_1000" in p.read_text(encoding="utf-8"))
        b.write_text(b.read_text(encoding="utf-8") + "\nint extra(void) { return 2; }\n", encoding="utf-8")
        self.assertEqual(Project(orig).import_changes().refused, [])
        back = (orig / "b.c").read_text(encoding="utf-8")
        self.assertIn("/* fourth */", back)
        self.assertNotIn("cmt_", back)
        self.assertIn('printf("Value %d\\n", b_arg);', back)


class HiddenStringShapeTests(Base):
    """strings: hide on an audio library and an audio codec: docstrings with quotes in braces, f"{{ url }}", nested fields."""

    SRC = ('def connect(header, widths, rows, name, n):\n'
           '    """Connect to {"xlim_changed", "ylim_changed"} events."""\n'
           '    q = f"""\n    u_{n}: user(login: "{name}") {{\n        nodes {{ url }}\n    }}\n    """\n'
           '    line = [f"{h:{widths[i]}}" for i, h in enumerate(header)]\n'
           "    out = f'{name[:-4] + f\"_{n}.bin\"} written'\n"
           '    return q, line, out, "Rows: %d of {0}".format(rows)\n')

    def test_twin_parses_and_matches(self):
        import ast
        orig, twin = self.project({"m.py": self.SRC}, {"strings": "hide", "comments": "hide"})
        text = next(twin.glob("*.py")).read_text(encoding="utf-8")
        ast.parse(text)
        self.assertNotIn("xlim_changed", text)
        self.assertNotIn("nodes", text)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))
        p = next(twin.glob("*.py"))
        p.write_text(text + "\n\ndef extra():\n    return 1\n", encoding="utf-8")
        self.assertEqual(Project(orig).import_changes().refused, [])
        self.assertEqual((orig / "m.py").read_text(encoding="utf-8"), self.SRC + "\n\ndef extra():\n    return 1\n")


class ImportedModuleKeyTests(Base):
    """An audio library: the dict key 'numpy' (version info) renamed 'import numpy as np' to 'import w_0027 as np'."""

    def test_module_name_kept(self):
        src = ('import os.path\nimport numpy as np\n\n\ndef versions():\n'
               '    return {"numpy": np.__version__, "path": os.path.sep, "mine": 1}\n')
        orig, twin = self.project({"m.py": src}, {"strings": "hide"})
        text = next(twin.glob("*.py")).read_text(encoding="utf-8")
        self.assertIn("import numpy as np", text)
        self.assertIn("import os.path", text)
        self.assertNotIn('"mine"', text)                                   # the project's own key: aliased

    def test_dotted_module_string_renamed_not_hidden(self):
        """An audio library: importlib.resources.files("audiolib.util.example_data") was hidden as "str_1444"."""
        files = {"pkg/__init__.py": "", "pkg/data/__init__.py": "",
                 "pkg/loader.py": ('import importlib.resources\n\n\ndef registry():\n'
                                   '    return importlib.resources.files("pkg.data").joinpath("Registry of examples")\n')}
        orig, twin = self.project(files, {"strings": "hide", "rename_dirs": True})
        text = next(p for p in twin.rglob("*.py") if "importlib" in p.read_text(encoding="utf-8")).read_text(
            encoding="utf-8")
        # renamed like the import, not hidden as str_: the dotted name must be the twin's own package path.
        # Which parts get an alias depends on the scan, which differs between Python 3.11 and 3.12+ (the CI
        # failure looked like Linux vs Windows, but it was the Python version), so the test checks the folders the
        # string names instead of one spelling.
        m = re.search(r'files\("([\w.]+)"\)', text)
        self.assertIsNotNone(m, text)
        dotted = m.group(1)
        self.assertNotRegex(dotted, r"^str_\d{4,}$")
        self.assertNotEqual(dotted, "pkg.data")
        self.assertTrue((twin.joinpath(*dotted.split(".")) / "__init__.py").is_file(), dotted)
        self.assertNotIn("Registry of examples", text)
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])

    def test_pycache_in_twin_is_not_a_change(self):
        orig, twin = self.project({"m.py": "def f():\n    return 1\n"}, {})
        (twin / "__pycache__").mkdir()
        (twin / "__pycache__" / "m.cpython-314.pyc").write_bytes(b"\0")
        self.assertEqual(Project(orig).pending_twin_changes(), [])
        Project(orig).export()                                             # no "not imported yet" refusal


class SmallItemTests(Base):
    """No SyntaxWarning from project Python files; missing headers listed in .doppel/missing.txt."""

    def test_no_syntax_warning(self):
        src = 'import re\nPAT = "' + chr(92) + 'm+"\n'
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            pyparse.parse(src)
            orig, _ = self.project({"m.py": src + "def f():\n    return re.findall(PAT, 'x')\n"}, {})
        self.assertEqual([w for w in caught if issubclass(w.category, SyntaxWarning)], [])

    def test_missing_list(self):
        orig, _ = self.project({"a.c": '#include "generated_tables.h"\nint a(void) { return 1; }\n'}, {})
        missing = orig / ".doppel" / "missing.txt"
        self.assertTrue(missing.is_file())
        self.assertIn("header  generated_tables.h", missing.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
