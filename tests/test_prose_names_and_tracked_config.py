"""Two rules.

1. Prose words in translate stay words, except a word in backticks or directly before "(", which is a name and is
   translated. Translate already did so, and more (block[i], ctx.block, p->block are
   names too); these tests pin the rule in whole sentences, for one project and for a working set.
2. .doppel/config.json may be committed; check warns when git tracks it and it lists private words (sensitive
   terms, secret values or symbols, withheld purposes).
Fixtures are invented.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode.project import Project
from doppelcode.prompt import PromptTranslator
from doppelcode.trust import which
from doppelcode.workset import SetTranslator

C_SRC = """struct frame { int block; };
static int data[8];
int smooth(int block)
{
    data[0] = block;
    return block * 2;
}
"""
PY_SRC = """def soften(chunk):
    return chunk * 2
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b14dec_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.git = mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value="")
        self.git.start()

    def tearDown(self):
        self.git.stop()
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str], n: int | None = None, config: dict | None = None) -> Project:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        if config is not None:
            (root / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        out = self.tmp / ("set" if n else "twins") / (f"project_{n}" if n else name)
        Project(root, out).export(name_space=n if n else -1)
        return Project(root)


class ProseRule(Base):
    def cases(self, w: dict[str, str]) -> list[tuple[str, str]]:
        b, s = w["block"], w["smooth"]
        return [
            ("the block is wrong", "the block is wrong"),                 # prose: a word
            ("the smooth (x) value", "the smooth (x) value"),             # "(" not directly after it
            ("(smooth) is a word here", "(smooth) is a word here"),
            ("the `block` is wrong", f"the `{b}` is wrong"),              # backticks: a name
            ("the `smooth()` call fails", f"the `{s}()` call fails"),
            ("fix smooth(): it fails", f"fix {s}(): it fails"),           # directly before "(": a name
            ("call smooth(x) twice, the block stays", f"call {s}(x) twice, the block stays"),
        ]

    def test_one_project(self):
        p = self.make("pc", {"m.c": C_SRC})
        pt = PromptTranslator(p)
        for text, want in self.cases(p.vault.words):
            with self.subTest(text=text):
                self.assertEqual(pt.to_twin(text).text, want)

    def test_working_set(self):
        pc = self.make("pc", {"m.c": C_SRC}, 1)
        pp = self.make("pp", {"m.py": PY_SRC}, 2)
        st = SetTranslator([(1, pc), (2, pp)])
        for text, want in self.cases(pc.vault.words):
            with self.subTest(text=text):
                self.assertEqual(st.to_twin(text).text, want)


@unittest.skipUnless(which("git"), "needs git")
class TrackedConfigWarning(Base):
    WARNING = "this file is in git and lists sensitive words"

    def run_git(self, root: Path, *args: str) -> None:
        subprocess.run([which("git"), *args], cwd=root, check=True, capture_output=True)

    def warnings(self, config: dict, track: bool, repo: bool = True) -> list[str]:
        p = self.make("pg", {"m.c": C_SRC}, config=config)
        if repo:
            self.run_git(p.root, "init", "-q")
            if track:
                self.run_git(p.root, "add", ".doppel/config.json")
        return Project(p.root).check(compile_check=False).warnings

    def test_tracked_with_sensitive_terms_warns(self):
        found = [w for w in self.warnings({"sensitive_terms": ["Quillmark"]}, track=True) if self.WARNING in w]
        self.assertEqual(len(found), 1, found)
        self.assertIn("sensitive_terms", found[0])
        self.assertNotIn("Quillmark", found[0], "the warning does not repeat the words")

    def test_tracked_with_secret_values_warns(self):
        found = [w for w in self.warnings({"secret_values": ["0.97"]}, track=True) if self.WARNING in w]
        self.assertEqual(len(found), 1, found)
        self.assertIn("secret_values", found[0])

    def test_not_tracked_does_not_warn(self):
        self.assertFalse([w for w in self.warnings({"sensitive_terms": ["Quillmark"]}, track=False)
                          if self.WARNING in w])

    def test_tracked_without_private_lists_does_not_warn(self):
        self.assertFalse([w for w in self.warnings({"comments": "hide", "sensitive_terms": []}, track=True)
                          if self.WARNING in w])

    def test_no_repository_does_not_warn(self):
        self.assertFalse([w for w in self.warnings({"sensitive_terms": ["Quillmark"]}, track=False, repo=False)
                          if self.WARNING in w])


if __name__ == "__main__":
    unittest.main()
