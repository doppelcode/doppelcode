"""check: is .doppel/config.json in the file list of the repository?

Every case works in a new small folder of its own; at the end only the test's own temporary folder is cleared.
Fixtures are invented.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from doppelcode import cli, config, merge, places  # noqa: E402
from doppelcode.project import Project  # noqa: E402
from doppelcode.prompt import PromptTranslator  # noqa: E402
from doppelcode.trust import which  # noqa: E402

CONFIG = ".doppel/config.json"
NOTE = "could not tell whether git tracks .doppel/config.json"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_list_")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "user").mkdir()
        (self.tmp / "user" / "settings").write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(DOPPELCODE_HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=str(self.tmp / "user" / "settings"))
        changed = mock.patch.dict(os.environ, env, clear=True)
        changed.start()
        self.addCleanup(changed.stop)

    def git(self, folder: Path, *args: str) -> None:
        # one name here has 150 letters: below a deep temporary folder it is too long for git on Windows without this
        subprocess.run([which("git"), "-c", "core.longpaths=true", *args], cwd=folder, check=True, capture_output=True,
                       timeout=60)

    def project(self, rel: str) -> Path:
        root = self.tmp / rel
        (root / ".doppel").mkdir(parents=True)
        (root / CONFIG).write_text(json.dumps({"sensitive_terms": ["Quillmark"]}), encoding="utf-8")
        (root / "m.py").write_text("def soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
        return root

    def repository(self, rel: str, *names: str, init: tuple = ()) -> Path:
        root = self.project(rel)
        self.git(root, "init", "-q", *init)
        if names:
            self.git(root, "add", *names)
        return root

    @staticmethod
    def files(root: Path) -> dict[str, bytes]:
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@unittest.skipUnless(which("git"), "needs git")
class TrackedConfig(Base):
    def test_a_settings_file_that_cannot_be_read_does_not_change_the_answer(self):
        root = self.repository("one", CONFIG)
        with open(root / ".git" / "config", "a", encoding="utf-8") as f:
            f.write("\n[not a setting\n")
        self.assertEqual(config.tracked_private_keys(root), ["sensitive_terms"])

    def test_the_answer_needs_no_other_program(self):
        root, started = self.repository("one", CONFIG), []

        def refuse(*args, **_kwargs):
            started.append(args)
            raise FileNotFoundError("no program is started in this test")

        with mock.patch.object(subprocess, "run", refuse), mock.patch.object(subprocess, "Popen", refuse):
            keys = config.tracked_private_keys(root)
        self.assertEqual((keys, started), (["sensitive_terms"], []))

    def test_only_this_project_s_file_counts(self):
        root = self.repository("one", "m.py")
        self.project("one/other")
        self.git(root, "add", "other/" + CONFIG)
        self.assertEqual(config.tracked_private_keys(root), [])
        self.assertEqual(config.tracked_private_keys(root / "other"), ["sensitive_terms"])

    def test_the_project_keeps_its_files_as_they_are(self):
        root = self.repository("one", CONFIG)
        before = self.files(root)
        config.tracked_private_keys(root)
        self.assertEqual(self.files(root), before)

    def test_check_says_when_it_cannot_tell(self):
        root = self.repository("one", CONFIG)
        Project(root).export()
        for damaged in (False, True):
            if damaged:
                (root / ".git" / "index").write_bytes(b"DIRC and nothing that can be read")
            out = io.StringIO()
            with self.subTest(damaged=damaged), contextlib.redirect_stdout(out):
                code = cli.main(["check", str(root), "--no-compile"])
            self.assertEqual(code, 0, out.getvalue())
            self.assertEqual(NOTE in out.getvalue(), damaged)
            self.assertEqual("this file is in git" in out.getvalue(), not damaged)


class StartFolder(Base):
    """The other calls of git start in a folder that is not the project."""

    def started_in(self, call) -> list:
        folders = []

        def run(*_args, **kwargs):
            folders.append(kwargs.get("cwd"))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(subprocess, "run", run), mock.patch("doppelcode.cli._which", return_value="git"), \
                mock.patch("doppelcode.prompt._which", return_value="git"), \
                mock.patch("doppelcode.merge.git_path", return_value="git"):
            call()
        self.assertEqual(len(folders), 1)
        return folders

    def test_the_user_name_is_asked_for_in_the_home_folder(self):
        root = self.project("one")
        asks = SimpleNamespace(project=SimpleNamespace(root=root))
        for call in (lambda: cli._identity_terms(root), lambda: PromptTranslator._git_user_name(asks)):
            self.assertEqual([str(f) for f in self.started_in(call)], [str(Path.home())])

    def test_a_merge_starts_in_its_own_temporary_folder(self):
        def call():
            with mock.patch.object(merge, "_restyle", lambda out, _ours: out):
                merge.merge3(b"a\n", b"b\n", b"c\n")

        folder = self.started_in(call)[0]
        self.assertIsNotNone(folder)
        self.assertEqual(Path(folder).resolve().parent, Path(tempfile.gettempdir()).resolve())


class Lists(Base):
    """Reading the list itself."""

    def setUp(self):
        super().setUp()
        from doppelcode import tracked
        self.tracked = tracked

    @staticmethod
    def entry(name: bytes, extra: int = 0) -> bytes:
        """An entry of a list in version 2."""
        body = b"\x01" * 60 + (min(len(name), 0xFFF) | extra).to_bytes(2, "big") + name
        return body + b"\0" * (8 - len(body) % 8)

    @staticmethod
    def made(count: int, body: bytes, version: int = 2) -> bytes:
        data = b"DIRC" + version.to_bytes(4, "big") + count.to_bytes(4, "big") + body
        return data + hashlib.sha1(data).digest()

    # -- lists written by git ------------------------------------------------------------------------------------
    def real(self, rel: str, version: int, *init: str) -> tuple[Path, bytes]:
        names = ["a.py", "ab.py", "folder/a.py", "folder/" + "long_" * 30 + "name.py"]
        root = self.repository(rel, init=init)
        (root / "folder").mkdir()
        for n in names:
            (root / n).write_text("x = 1\n", encoding="utf-8")
        self.git(root, "add", CONFIG, *names)
        if version == 3:
            self.git(root, "add", "-N", "m.py")
        if version == 4:
            self.git(root, "update-index", "--index-version", "4")
        data = (root / ".git" / "index").read_bytes()
        self.assertEqual(int.from_bytes(data[4:8], "big"), version)
        return root, data

    def git_says(self, root: Path, name: str) -> bool:
        return subprocess.run([which("git"), "ls-files", "--error-unmatch", "--", name], cwd=root,
                              capture_output=True, timeout=60).returncode == 0

    @unittest.skipUnless(which("git"), "needs git")
    def test_the_answer_is_git_s_own(self):
        cases = [("two", 2, ()), ("three", 3, ()), ("four", 4, ()), ("two_long", 2, ("--object-format=sha256",)),
                 ("four_long", 4, ("--object-format=sha256",))]
        for rel, version, init in cases:
            with self.subTest(case=rel):
                try:
                    root, data = self.real(rel, version, *init)
                except subprocess.CalledProcessError:
                    if not init:
                        raise
                    self.skipTest("this git does not know the long object names")
                last = 32 if init else 20
                for name in (CONFIG, "a.py", "ab.py", "m.py", "folder/a.py", "a.p", "b.py", "none.py",
                             "folder/.doppel/config.json", "folder/" + "long_" * 30 + "name.py"):
                    want = self.git_says(root, name)
                    self.assertIs(self.tracked.listed(data, name.encode()), want, name)
                    no_sum = data[:-last] + bytes(last)
                    self.assertIs(self.tracked.listed(no_sum, name.encode()), want, name)

    @unittest.skipUnless(which("git"), "needs git")
    def test_a_list_in_two_files_gives_no_answer(self):
        root, _ = self.real("one", 2)
        self.git(root, "update-index", "--split-index")
        self.assertIsNone(self.tracked.in_git(root, CONFIG))
        self.assertIsNone(config.tracked_private_keys(root))

    # -- lists that are not in order -------------------------------------------------------------------------------
    def test_a_made_list_is_read(self):
        data = self.made(2, self.entry(CONFIG.encode()) + self.entry(b"m.py"))
        self.assertIs(self.tracked.listed(data, CONFIG.encode()), True)
        self.assertIs(self.tracked.listed(data, b"n.py"), False)

    def test_a_folder_entry_gives_no_answer_for_its_files(self):
        data = self.made(1, self.entry(b"sub/"))
        self.assertIsNone(self.tracked.listed(data, b"sub/" + CONFIG.encode()))
        self.assertIs(self.tracked.listed(data, CONFIG.encode()), False)

    def test_a_name_in_other_letters_gives_no_answer(self):
        """Where the disk takes capital and small letters for the same, git's list can hold the other form."""
        name, other = CONFIG.encode(), b".Doppel/Config.json"
        for data in (self.made(1, self.entry(other)), self.made(1, self.entry(b".DOPPEL/"))):
            self.assertIs(self.tracked.listed(data, name), False)
            self.assertIsNone(self.tracked.listed(data, name, any_case=True))
            self.assertIs(self.tracked.listed(data, b"m.py", any_case=True), False)
        both = self.made(2, self.entry(other) + self.entry(name))
        self.assertIs(self.tracked.listed(both, name, any_case=True), True)

    @unittest.skipUnless(os.name == "nt" or sys.platform == "darwin", "a disk that takes them for the same")
    def test_a_folder_in_other_letters(self):
        root = self.project("one")
        for part in ("objects", "refs"):
            (root / ".git" / part).mkdir(parents=True)
        (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (root / ".git" / "index").write_bytes(self.made(1, self.entry(b".Doppel/config.json")))
        self.assertIsNone(self.tracked.in_git(root, CONFIG))

    def test_a_folder_the_user_cannot_enter_gives_no_answer(self):
        root, real = self.project("one"), os.lstat
        (root / ".git").mkdir()

        def lstat(path, *more, **named):
            if Path(path) == root / ".git" / "HEAD":
                raise PermissionError(13, "no")         # as outside Windows: without a number of its own
            return real(path, *more, **named)
        with mock.patch.object(places.os, "lstat", lstat):
            self.assertIsNone(self.tracked.in_git(root, CONFIG))

    def test_a_part_of_a_list_gives_no_answer(self):
        data = self.made(2, self.entry(CONFIG.encode()) + self.entry(b"m.py"))
        for n in range(len(data)):
            self.assertIsNone(self.tracked.listed(data[:n], CONFIG.encode()), n)

    def test_a_changed_byte(self):
        name = CONFIG.encode()
        four = b"\x01" * 60 + len(name).to_bytes(2, "big") + b"\0" + name + b"\0"
        four += b"\x01" * 60 + (4).to_bytes(2, "big") + bytes([len(name)]) + b"m.py\0"
        lists = [self.made(2, self.entry(name) + self.entry(b"m.py") + b"TREE" + (3).to_bytes(4, "big") + b"abc"),
                 self.made(2, four, version=4)]
        for data in lists:
            self.assertIs(self.tracked.listed(data, name), True)
            for at in range(len(data)):
                for change in (1, 0x80, 0xFF):
                    new = bytearray(data)
                    new[at] ^= change
                    self.assertIsNone(self.tracked.listed(bytes(new), name), at)
                    if at < len(data) - 20:             # with a check sum that fits: any answer, but no error
                        body = bytes(new[:-20])
                        self.assertIn(self.tracked.listed(body + hashlib.sha1(body).digest(), name),
                                      (True, False, None))

    def test_numbers_that_do_not_fit(self):
        one, name = self.entry(CONFIG.encode()), CONFIG.encode()
        grows = b"".join(b"\x01" * 60 + min(200 * n, 0xFFF).to_bytes(2, "big") + b"\0" + b"x" * 200 + b"\0"
                         for n in range(1, 2001))
        cases = {"count": self.made(2, one), "large count": self.made(2 ** 32 - 1, one),
                 "extension": self.made(1, one + b"TREE" + b"\xff" * 4), "unknown extension": self.made(
                     1, one + b"link" + bytes(4)), "version": self.made(1, one, version=5),
                 "names that grow": self.made(2000, grows, version=4),
                 "cut": self.made(1, b"\x01" * 60 + b"\0\1" + b"\xff" * 40 + b"a\0", version=4),
                 "flag": self.made(1, self.entry(name, extra=0x4000)), "nothing": b"", "text": b"x" * 100}
        begin = time.monotonic()
        for label, data in cases.items():
            with self.subTest(case=label):
                self.assertIsNone(self.tracked.listed(data, name))
        self.assertLess(time.monotonic() - begin, 20)

    def test_random_bytes(self):
        r = random.Random(7)
        for n in range(300):
            body = b"DIRC" + r.choice((2, 3, 4)).to_bytes(4, "big") + r.randrange(4).to_bytes(4, "big")
            body += r.randbytes(n)
            self.assertIn(self.tracked.listed(body + hashlib.sha1(body).digest(), b"a"), (True, False, None))

    # -- finding the list ------------------------------------------------------------------------------------------
    def test_no_repository(self):
        if self.tracked.in_git(self.tmp, "none") is not False:
            self.skipTest("the temporary folder is in a repository")
        self.assertIs(self.tracked.in_git(self.project("one"), CONFIG), False)

    @unittest.skipUnless(which("git"), "needs git")
    def test_a_repository_without_a_list(self):
        self.assertIs(self.tracked.in_git(self.repository("one"), CONFIG), False)

    @unittest.skipUnless(which("git"), "needs git")
    def test_a_project_below_the_repository(self):
        top, inner = self.repository("top"), self.project("top/sub/inner")
        self.git(top, "add", "sub/inner/" + CONFIG)
        self.assertIs(self.tracked.in_git(inner, CONFIG), True)
        self.assertIs(self.tracked.in_git(top, CONFIG), False)
        (inner / ".git").mkdir()                        # an empty folder is no repository: the one above counts
        self.assertIs(self.tracked.in_git(inner, CONFIG), True)

    @unittest.skipUnless(which("git"), "needs git")
    def test_the_list_is_in_another_folder(self):
        full = self.repository("full", CONFIG, init=("--separate-git-dir", str(self.tmp / "store")))
        self.assertTrue((full / ".git").is_file())
        self.assertIs(self.tracked.in_git(full, CONFIG), True)
        self.assertIs(self.tracked.in_git(full, "m.py"), False)
        relative = self.project("relative")
        (relative / ".git").write_text("gitdir: ../store\n", encoding="utf-8")
        self.assertIs(self.tracked.in_git(relative, CONFIG), True)

    @unittest.skipUnless(which("git"), "needs git")
    def test_a_second_working_folder_has_its_own_list(self):
        root = self.repository("one", CONFIG)
        self.git(root, "-c", "user.name=Example", "-c", "user.email=example@example.com", "commit", "-q", "-m", "x")
        self.git(root, "worktree", "add", "-q", "--detach", str(self.tmp / "second"))
        self.git(root, "add", "m.py")
        self.assertIs(self.tracked.in_git(self.tmp / "second", CONFIG), True)
        self.assertIs(self.tracked.in_git(self.tmp / "second", "m.py"), False)
        self.assertIs(self.tracked.in_git(root, "m.py"), True)

    def test_a_record_that_leads_nowhere_gives_no_answer(self):
        name = looked_at.checked_name()
        texts = ["gitdir: ../none", "gitdir: ", "something else", "gitdir: " + "x" * 5000, "gitdir: ~/none"]
        texts += [f"gitdir: {place}" for place in looked_at.other_places("store")]
        for n, text in enumerate(texts):
            root = self.project(f"p{n}")
            (root / ".git").write_text(text + "\n", encoding="utf-8")
            with self.subTest(text=text[:40]), looked_at.watch(name) as seen:
                self.assertIsNone(self.tracked.in_git(root, CONFIG))
                self.assertEqual(seen, [])

    @unittest.skipUnless(which("git"), "needs git")
    def test_a_link_gives_no_answer(self):
        root, look = self.repository("one", CONFIG), places.look
        for part in (".git", "index"):
            def says_link(path, part=part):
                return "link" if Path(path).name == part else look(path)

            with self.subTest(part=part), mock.patch.object(places, "look", says_link):
                self.assertIsNone(self.tracked.in_git(root, CONFIG))


if __name__ == "__main__":
    unittest.main()
