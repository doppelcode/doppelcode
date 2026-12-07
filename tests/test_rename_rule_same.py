"""translate --to-twin and export use the same renaming rule.

Every name the vault renamed is translated to the same twin name wherever a request writes it as code (in
backticks, in a code fence, followed by "(" or "[", after "." or "->"), for one project and for a working set; a
lone common word in prose ("the block is wrong") stays a word, as before. Every original identifier the twin keeps
is recorded in the vault with the reason export kept it ("count": a library name), and lookup shows it.
Fixtures are invented.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli, headers, lexer
from doppelcode.languages import is_code
from doppelcode.project import Project
from doppelcode.prompt import CODE_KINDS, PromptTranslator
from doppelcode.workset import SetTranslator

C_SRC = """#include <string.h>
struct frame { int block; int count; };
static int data[8];
int cipher_round(int block, int count)
{
    int smooth = block + count;
    data[0] = smooth;
    memset(data, 0, sizeof data);
    return smooth * 2;
}
"""
PY_SRC = """import json


def smooth(block, count=3):
    data = [block] * count
    return json.dumps(sum(data))
"""
CODE_FORMS = ("`{w}`", "```\n{w} = 1;\n```", "{w}(x)", "{w}[0]", "s.{w}", "s->{w}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_1146_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.git = mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value="")
        self.git.start()

    def tearDown(self):
        self.git.stop()
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str], n: int | None = None) -> Project:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        out = self.tmp / ("set" if n else "twins") / (f"project_{n}" if n else name)
        Project(root, out).export(name_space=n if n else -1)
        return Project(root)

    @staticmethod
    def renamed(p: Project) -> dict[str, str]:
        kinds = p.vault.data["kinds"]
        return {w: a for w, a in p.vault.words.items() if kinds.get(w) in CODE_KINDS}


class SameRule(Base):
    def test_single_project_code_forms_get_the_twin_name(self):
        for name, files in (("pc", {"m.c": C_SRC}), ("pp", {"m.py": PY_SRC})):
            p = self.make(name, files)
            pt = PromptTranslator(p)
            words = self.renamed(p)
            self.assertIn("block", words, name)
            for w, alias in words.items():
                for form in CODE_FORMS:
                    with self.subTest(project=name, word=w, form=form):
                        out = pt.to_twin(form.format(w=w)).text
                        self.assertIn(alias, out)
                        self.assertNotRegex(out, rf"(?<!\w){re.escape(w)}(?!\w)")

    def test_working_set_code_forms_get_the_twin_name(self):
        pc = self.make("pc", {"m.c": C_SRC}, 1)
        pp = self.make("pp", {"m.py": PY_SRC}, 2)
        st = SetTranslator([(1, pc), (2, pp)])
        for p in (pc, pp):
            for w, alias in self.renamed(p).items():
                if w in self.renamed(pc) and w in self.renamed(pp):
                    continue                                   # in both: asked "Which project?" (tested elsewhere)
                for form in CODE_FORMS:
                    with self.subTest(word=w, form=form):
                        self.assertIn(alias, st.to_twin(form.format(w=w)).text)

    def test_prose_keeps_a_lone_common_word_as_before(self):
        p = self.make("pc", {"m.c": C_SRC})
        self.assertEqual(PromptTranslator(p).to_twin("the block is wrong").text, "the block is wrong")


class KeepReasons(Base):
    def twin_idents_kept(self, p: Project, twin: Path) -> set[str]:
        aliases = set(p.vault.words.values())
        out: set[str] = set()
        for b in p.vault.baseline.values():
            if is_code(b["mode"]):
                text = (twin / b["twin"]).read_text(encoding="utf-8")
                out |= {t.text for t in lexer.tokenize(text, b["mode"]) if t.kind == lexer.IDENT} - aliases
        return out

    def test_every_kept_identifier_has_a_reason(self):
        # C's count is a library name only through string.h, which DoppelCode reads with a C compiler's help: where
        # it cannot (no compiler, or one whose include folders it cannot get) the C case is skipped (count is then
        # the project's own name and is renamed)
        cc = headers.find_compiler(None)
        string_h = headers.harvest({"string.h"}, headers.system_include_dirs(cc))[0] if cc else set()
        cases = (("pc", {"m.c": C_SRC}), ("pp", {"m.py": PY_SRC})) if "count" in string_h else \
            (("pp", {"m.py": PY_SRC}),)
        for name, files in cases:
            p = self.make(name, files)
            reasons = p.vault.data.get("keep_reasons", {})
            kept = self.twin_idents_kept(p, self.tmp / "twins" / name)
            self.assertIn("count", kept, name)
            for ident in kept:
                with self.subTest(project=name, ident=ident):
                    self.assertTrue(reasons.get(ident), f"{ident} has no keep reason")
            # C: string.h has it; Python: a method name of the language's own types (list.count)
            self.assertIn("library" if name == "pc" else "built-in", reasons["count"], (name, reasons["count"]))

    def test_lookup_shows_the_reason(self):
        p = self.make("pp", {"m.py": PY_SRC})          # Python: no compiler needed for the reason
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["lookup", str(p.root), "count"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("kept", out.getvalue())
        self.assertIn("built-in", out.getvalue())


if __name__ == "__main__":
    unittest.main()
