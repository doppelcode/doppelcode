"""Started with ``python -m doppelcode``, Python puts the folder the user stands in first on its search list. The package
takes that entry off, so what the package itself imports does not come from there. What Python loads before the first
line of the package still does: ``test_known_limit_what_python_loads_first``. Only ``-P`` closes that. Somebody else's
program that imports the package keeps its own list.

Each start is a process of its own. The files with library names only leave a note next to them. Fixtures are invented.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # the tests package, also when run from tests/
from tests import doppel_home  # noqa: E402,F401  (the run's temporary per-user folder)
from doppelcode import __version__  # noqa: E402

NOTE = "open(__file__ + '.ran', 'w').close()\n"


class StartFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_start_")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def start(self, folder: Path, *argv: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
        env.update(PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, *argv], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def folder(self, name: str, *modules: str) -> Path:
        folder = self.tmp / name
        folder.mkdir()
        for module in modules:
            (folder / f"{module}.py").write_text(NOTE, encoding="utf-8")
        return folder

    def not_used(self, folder: Path, *argv: str, codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
        r = self.start(folder, *argv)
        self.assertEqual(sorted(p.name for p in folder.glob("*.ran")), [], "a file of the folder was used")
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(r.returncode, codes, r.stdout + r.stderr)
        return r

    def test_a_file_with_the_name_of_a_library_module(self):
        for module in ("argparse", "json", "hashlib"):
            with self.subTest(module=module):
                r = self.not_used(self.folder(module, module), "-m", "doppelcode", "--version")
                self.assertIn(__version__, r.stdout)

    def test_every_form_of_the_start(self):
        for n, form in enumerate((("-mdoppelcode",), ("-Bm", "doppelcode"), ("-X", "utf8", "-m", "doppelcode"),
                                  ("-m", "doppelcode.cli"), ("-P", "-m", "doppelcode"))):
            with self.subTest(form=form):
                r = self.not_used(self.folder(f"form{n}", "argparse", "json"), *form, "--version")
                self.assertIn(__version__, r.stdout)

    def test_a_command_inside_a_project(self):
        root = self.folder("project", "difflib", "hashlib")
        (root / "m.py").write_text("def soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
        self.not_used(root, "-m", "doppelcode", "export", ".")
        self.not_used(root, "-m", "doppelcode", "check", ".", "--no-compile", codes=(0, 1))   # 1: it named something

    def test_known_limit_what_python_loads_first(self):
        """No pass of the fix: this states what is still open today. Without ``-P`` a file with the name of a module
        that Python loads on its way to the package runs. Python itself is asked which modules those are, because it
        differs by version; ``-S`` leaves out what an installation adds to the start."""
        ask = ("import sys; before = set(sys.modules); import runpy; print(*sorted(n for n in set(sys.modules) - before "
               "if '.' not in n and str(getattr(sys.modules[n].__spec__, 'origin', '')).endswith('.py')))")
        names = self.start(self.folder("ask"), "-S", "-P", "-c", ask).stdout.split()
        if not names:
            self.skipTest("this Python loads no file of its library before the package")
        for name in names:
            with self.subTest(module=name):
                open_ = self.folder(f"open_{name}", name)
                self.start(open_, "-S", "-m", "doppelcode", "--version")
                self.assertEqual([p.name for p in open_.glob("*.ran")], [f"{name}.py.ran"], "the limit is gone")
                r = self.not_used(self.folder(f"closed_{name}", name), "-S", "-P", "-m", "doppelcode", "--version")
                self.assertIn(__version__, r.stdout)

    def test_another_program_keeps_its_list(self):
        folder = self.folder("own")
        (folder / "other").mkdir()
        (folder / "other" / "__init__.py").write_text("import doppelcode\n", encoding="utf-8")
        (folder / "other" / "__main__.py").write_text("import helper\n", encoding="utf-8")
        (folder / "helper.py").write_text("print('found')\n", encoding="utf-8")
        (folder / "script.py").write_text("import doppelcode\nimport helper\n", encoding="utf-8")
        for form in (("-m", "other"), ("-m", "other", "-m", "doppelcode"), ("script.py", "-m", "doppelcode"),
                     ("-c", "import doppelcode, helper", "-m", "doppelcode")):
            with self.subTest(form=form):
                r = self.start(folder, *form)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "found"), r.stderr)


if __name__ == "__main__":
    unittest.main()
