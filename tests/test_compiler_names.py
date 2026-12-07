"""Names the compiler itself provides.

A C project can use types and keywords that its compiler provides (fixed-point types, for example) without any
header on this machine defining them. The project never declares them, so before this they were renamed like the
project's own names, and the twin no longer compiled with the real compiler. Now:
- "compiler_names" in the project config lists such names; they are never renamed (the config always wins);
- `doppel compiler-names add / remove / list PROJECT NAME...` edits that list (like `withhold add / remove`);
- a built-in list of common compiler-provided names is kept too, but only when the project never declares the name
  (a project variable or type of that name is still renamed);
- check gives a hint for a renamed name that looks compiler-provided: the project never declares it and uses it
  as a type, or it ends in _t or starts with __. A hint never changes check's exit code.
Fixtures are invented.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli
from doppelcode.project import Project

SRC = """static acc40_t total;
static accum level_sum;
char16_t label_ch;

sat16 gain_step(sat16 x_in, int y_in)
{
    total += x_in;
    level_sum += y_in;
    return x_in;
}
"""
OWN = """typedef int ramp_len_t;
static int accum = 3;

ramp_len_t ramp_take(ramp_len_t n_in)
{
    return n_in + accum;
}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_1162_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        # no compiler: the names must be kept by the rules under test, not by headers found on this machine
        self.cc = mock.patch("doppelcode.headers.find_compiler", return_value=None)
        self.cc.start()

    def tearDown(self):
        self.cc.stop()
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, src: str, config: dict | None = None, name: str = "pq") -> Path:
        root = self.tmp / name
        (root / "src").mkdir(parents=True)
        (root / "src" / "dsp.c").write_text(src, encoding="utf-8")
        (root / ".doppel").mkdir()
        if config is not None:
            (root / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        return root

    def export(self, root: Path) -> tuple[Project, str]:
        twin = self.tmp / f"twin_{root.name}"
        Project(root, twin).export()
        p = Project(root)
        return p, (twin / p.vault.baseline["src/dsp.c"]["twin"]).read_text(encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()


class ConfigList(Base):
    def test_listed_names_are_never_renamed(self):
        p, twin = self.export(self.project(SRC, {"compiler_names": ["acc40_t", "sat16"]}))
        self.assertIn("static acc40_t ", twin)
        self.assertIn("sat16 ", twin)
        self.assertNotIn("acc40_t", p.vault.words)
        self.assertIn("compiler_names", p.vault.data["keep_reasons"]["acc40_t"])

    def test_the_config_wins_over_a_project_declaration(self):
        p, twin = self.export(self.project(OWN, {"compiler_names": ["ramp_len_t"]}))
        self.assertIn("ramp_len_t", twin)
        self.assertNotIn("ramp_len_t", p.vault.words)


class BuiltInList(Base):
    def test_common_compiler_names_are_kept_when_the_project_never_declares_them(self):
        p, twin = self.export(self.project(SRC))
        self.assertIn("static accum ", twin)
        self.assertIn("char16_t ", twin)
        self.assertIn("compiler-provided", p.vault.data["keep_reasons"]["accum"])
        self.assertIn("acc40_t", p.vault.words, "not in the built-in list: renamed (check hints about it)")

    def test_a_project_declaration_of_the_same_word_is_renamed(self):
        p, twin = self.export(self.project(OWN))
        self.assertIn("accum", p.vault.words, "the project's own variable 'accum' is renamed")
        self.assertNotIn(" accum ", twin)


class DeclarationForms(Base):
    """A built-in name the project declares in any declaration form is the project's own name and is renamed."""

    def renamed(self, src: str, name: str, tag: str) -> bool:
        p, _twin = self.export(self.project(src, name=tag))
        return name in p.vault.words

    def test_a_second_declarator(self):
        self.assertTrue(self.renamed("static int total, accum;\nint f(void) { return total + accum; }\n", "accum", "d1"))
        self.assertTrue(self.renamed("static int total = 2, *accum;\nint f(void) { return total + *accum; }\n",
                                     "accum", "d2"))

    def test_an_enum_constant(self):
        self.assertTrue(self.renamed("enum mode { lin, sat };\nint f(enum mode m) { return m == sat; }\n", "sat", "e1"))
        self.assertTrue(self.renamed("enum { lin = 1, sat = 2 };\nint f(int m) { return m == sat; }\n", "sat", "e2"))

    def test_a_function_pointer(self):
        self.assertTrue(self.renamed("static int (*fract)(void);\nint f(void) { return fract(); }\n", "fract", "f1"))
        self.assertTrue(self.renamed("static int (*fract[4])(int);\nint f(void) { return fract[0](1); }\n",
                                     "fract", "f2"))

    def test_uses_that_are_not_declarations_keep_the_name(self):
        self.assertFalse(self.renamed("int f(int total) { return g(total, accum); }\n", "accum", "n1"))
        self.assertFalse(self.renamed("int t[2] = { sat, 1 };\n", "sat", "n2"))
        self.assertFalse(self.renamed("int f(int x) { return (*fract)(x); }\n", "fract", "n3"))
        self.assertFalse(self.renamed("int f(int x) { int y; y = x, accum; return y; }\n", "accum", "n4"))


class CheckHint(Base):
    def test_a_renamed_type_the_project_never_declares_gets_a_hint(self):
        root = self.project(SRC)
        self.export(root)
        code, text = self.run_cli("check", str(root), "--no-compile")
        self.assertIn("compiler-provided", text)
        line = next(ln for ln in text.splitlines() if "compiler-provided" in ln)
        self.assertIn("acc40_t", line)
        self.assertIn("sat16", line)
        self.assertNotIn("total", line)
        self.assertIn("doppel compiler-names add", text)
        self.assertEqual(code, 0, f"a hint does not change the exit code\n{text}")

    def test_no_hint_for_the_project_own_types_or_listed_names(self):
        root = self.project(OWN, name="po")
        self.export(root)
        _code, text = self.run_cli("check", str(root), "--no-compile")
        self.assertNotIn("compiler-provided", text)
        root2 = self.project(SRC, {"compiler_names": ["acc40_t", "sat16"]}, name="pl")
        self.export(root2)
        _code, text = self.run_cli("check", str(root2), "--no-compile")
        self.assertNotIn("compiler-provided", text)


class Command(Base):
    def test_add_list_remove(self):
        root = self.project(SRC)
        code, text = self.run_cli("compiler-names", "add", str(root), "acc40_t", "sat16")
        self.assertEqual(code, 0, text)
        self.assertIn("added: acc40_t", text)
        cfg = json.loads((root / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["compiler_names"], ["acc40_t", "sat16"])
        code, text = self.run_cli("compiler-names", "add", str(root), "acc40_t")
        self.assertEqual(code, 0, text)
        self.assertIn("already listed: acc40_t (nothing changed)", text)
        code, text = self.run_cli("compiler-names", "list", str(root))
        self.assertEqual(code, 0, text)
        self.assertIn("acc40_t", text)
        self.assertIn("accum", text, "list shows the built-in names too")
        code, text = self.run_cli("compiler-names", "remove", str(root), "sat16", "q7_t")
        self.assertEqual(code, 0, text)
        self.assertIn("removed: sat16", text)
        self.assertIn("not listed: q7_t", text)
        cfg = json.loads((root / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["compiler_names"], ["acc40_t"])

    def test_json(self):
        root = self.project(SRC)
        buf = io.BytesIO()
        wrapper = io.TextIOWrapper(buf, encoding="ascii")
        with mock.patch("sys.stdout", wrapper):
            code = cli.main(["compiler-names", "add", str(root), "acc40_t", "--json"])
            wrapper.flush()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue().decode("ascii")), {"changed": ["acc40_t"], "unchanged": []})

    def test_a_bad_name_changes_nothing(self):
        root = self.project(SRC, {"compiler_names": []})
        code, text = self.run_cli("compiler-names", "add", str(root), "acc40_t", "not a name")
        self.assertEqual(code, 2, text)
        cfg = json.loads((root / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["compiler_names"], [])

    def test_the_next_export_keeps_an_added_name(self):
        root = self.project(SRC)
        self.run_cli("compiler-names", "add", str(root), "acc40_t")
        _p, twin = self.export(root)
        self.assertIn("static acc40_t ", twin)


if __name__ == "__main__":
    unittest.main()
