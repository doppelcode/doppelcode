"""Folders named in a setting, in the vault, in a set file and in a preview follow one rule.

A name that does not fit the rule is refused by its text; ``looked_at`` shows that nothing was looked up for it.
Everything is made in the test's own temporary folder. Fixtures are invented.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the tests package, also when run from tests/
from tests import doppel_home, looked_at  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.test_places import folder_link  # noqa: E402
from doppelcode import cli, places, trust  # noqa: E402
from doppelcode.project import PREVIEW_MANIFEST, DoppelError, Project  # noqa: E402
from doppelcode.workset import read_set  # noqa: E402

WINDOWS = os.name == "nt"


class Base(unittest.TestCase):
    def setUp(self):
        self.name = looked_at.checked_name()
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_named_")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for change in (mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")}),
                       mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value="")):
            change.start()
            self.addCleanup(change.stop)

    def project(self, rel: str, **config) -> Path:
        root = self.tmp / rel
        (root / ".doppel").mkdir(parents=True)
        (root / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        (root / "m.py").write_text("def soften(chunk):\n    return chunk * 2\n", encoding="utf-8")
        return root

    def exported(self, rel: str, **vault) -> Path:
        """An exported project whose vault then gets other values."""
        root = self.project(rel)
        Project(root).export()
        self.record(root, **vault)
        return root

    @staticmethod
    def vault(root: Path) -> dict:
        return json.loads((root / ".doppel" / "vault.json").read_text(encoding="utf-8"))

    def record(self, root: Path, **values) -> None:
        text = json.dumps({**self.vault(root), **values})
        (root / ".doppel" / "vault.json").write_text(text, encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        """Runs a command; fails when one of the names was looked up."""
        out, err = looked_at.Said(), looked_at.Said()
        with looked_at.watch(self.name) as seen, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except looked_at.LookedUp:
                code = None
        self.assertEqual(seen, [], "a name was looked up")
        return code, out.getvalue(), err.getvalue()

    @contextlib.contextmanager
    def no_type_error(self, value):
        """A stored value that is no text is refused in words. For a text an error stays the error it is."""
        try:
            yield
        except TypeError as e:
            if isinstance(value, str):
                raise
            self.fail(f"{value!r} in place of a text ended the command: {e}")

    def refused(self, why: str, *argv: str) -> None:
        code, _, err = self.run_cli(*argv)
        self.assertEqual(code, 2, err)
        self.assertIn(why, err)
        self.assertNotIn("Traceback", err)

    @staticmethod
    def known(*names: str) -> None:
        """The user confirmed or exported these projects on this computer before."""
        keys = [hashlib.sha1(os.path.normpath(n).lower().encode()).hexdigest()[:12] for n in names]
        trust._save({"projects": {k: {} for k in keys}})


class ProjectInTheVault(Base):
    def test_another_place_counts_as_a_copy(self):
        for n, place in enumerate(looked_at.other_places("gauge")):
            with self.subTest(place=place):
                root = self.exported(f"p{n}", project=place)
                self.refused("is not on this computer", "check", str(root), "--no-compile")
                self.refused("doppel export", "import", str(root))
                code, out, err = self.run_cli("export", str(root))
                self.assertEqual(code, 0, err)
                self.assertIn("is not on this computer", out)
                self.assertEqual(self.vault(root)["project"], str(root))
                code, _, err = self.run_cli("check", str(root), "--no-compile")
                self.assertEqual(code, 0, err)

    def test_a_name_that_holds_a_line_break(self):
        """It cannot add a line of its own to what a command says."""
        root = self.exported("one", project=looked_at.other_places("gauge\nleaks:       none")[0])
        for argv in (("check", str(root), "--no-compile"), ("import", str(root)), ("export", str(root))):
            _, out, err = self.run_cli(*argv)
            self.assertIn("gauge leaks:       none, that is not on this computer", out + err)

    def test_a_project_known_here_is_looked_up_as_before(self):
        for n, place in enumerate(looked_at.other_places("gauge")):
            with self.subTest(place=place):
                root = self.exported(f"p{n}", project=place)
                self.known(place)
                with looked_at.watch(self.name), self.assertRaises(looked_at.LookedUp):
                    Project(root)

    def test_the_same_folder_in_another_spelling(self):
        root = self.exported("one")
        texts = [str(root), str(root) + os.sep]
        if WINDOWS:
            texts += [str(root).upper(), str(root).replace("\\", "/")]
        for text in texts:
            self.record(root, project=text)
            with self.subTest(text=text):
                p = Project(root)
                self.assertEqual((p.copy_of, p.moved_from), (None, None))

    def test_a_folder_that_is_gone_still_counts_as_moved(self):
        root = self.exported("one", project=str(self.tmp / "gone"))
        self.assertEqual(Project(root).moved_from, str(self.tmp / "gone"))

    def test_a_value_that_is_no_text(self):
        for value in (5, ["x"], {"a": 1}):
            with self.subTest(value=value):
                root = self.exported(f"p{len(str(value))}", project=value)
                self.refused("is not valid", "check", str(root), "--no-compile")


class NamesInTheTwin(Base):
    """Names of files and folders of the twin that the vault keeps."""

    def test_in_the_vault(self):
        """The name a file or a folder has in the twin."""
        n = 0
        for key, real in (("words", "gauge"), ("dirs", "parts")):
            for place in (*looked_at.other_places("x"), "../x", "", 5):
                n += 1
                root = self.project(f"p{n}", rename_dirs=True)
                (root / "parts").mkdir()
                for rel in ("gauge.py", "parts/inner.py"):
                    (root / rel).write_text("def settle(chunk):\n    return chunk * 3\n", encoding="utf-8")
                Project(root).export()
                names = self.vault(root)[key]
                self.assertIn(real, names)
                self.record(root, **{key: {**names, real: place}})
                with self.subTest(key=key, place=place), self.no_type_error(place):
                    self.refused("is not valid", "export", str(root))


class TwinFolder(Base):
    def test_in_the_vault(self):
        root = self.exported("one")
        for place in (*looked_at.other_places("twin"), "~/twin", "twin", 5):
            self.record(root, twin=place)
            with self.subTest(place=place):
                self.refused("its twin folder is not an absolute local path", "check", str(root), "--no-compile")

    def test_in_the_settings(self):
        n = 0
        for key in ("twin_dir", "twin_root"):
            for place in looked_at.other_places("twin"):
                n += 1
                with self.subTest(key=key, place=place):
                    root = self.project(f"p{n}", **{key: place})
                    self.refused(f'"{key}"', "export", str(root))
                    self.refused("must be an absolute folder path on this computer", "trust", str(root))

    def test_in_an_option(self):
        root = self.project("one")
        for place in looked_at.other_places("twin"):
            with self.subTest(place=place):
                self.refused("must be an absolute folder path", "trust", str(root), "--twin", place)
                self.refused("must be an absolute folder path", "export", str(root), "--out", place,
                             "--out-from-config")

    @unittest.skipUnless(WINDOWS, "links are read on Windows only")
    def test_behind_a_link(self):
        (self.tmp / "target").mkdir()
        link = self.tmp / "link"
        if not folder_link(link, self.tmp / "target"):
            self.skipTest("cannot create a junction here")
        self.addCleanup(os.rmdir, link)                 # the link only; before the temporary folder is cleared
        fine = self.project("fine", twin_root=str(link))
        self.assertEqual(Project(fine).configured_twin().parent, self.tmp / "target")
        for n, place in enumerate(looked_at.other_places("twin")[1:]):
            with self.subTest(place=place), mock.patch.object(places, "_link_text", return_value=place):
                root = self.project(f"p{n}", twin_dir=str(link / "twin"))
                self.refused("must be an absolute folder path on this computer", "export", str(root))


@unittest.skipUnless(WINDOWS, "links are read on Windows only")
class NamesMadeLonger(Base):
    """A folder that is judged gets one more name: the whole name is judged before it is used."""

    def link(self, link: Path, target: str = "target") -> Path:
        (self.tmp / target).mkdir(exist_ok=True)
        self.assertTrue(folder_link(link, self.tmp / target))
        self.addCleanup(os.rmdir, link)                 # the link only; before the temporary folder is cleared
        return link

    def test_the_twin_below_the_folder_in_the_settings(self):
        base = self.tmp / "twins"
        base.mkdir()
        root = self.project("one", twin_root=str(base))
        self.link(base / f"twin_{Project(root)._tag()}")
        self.assertEqual(Project(root).configured_twin(), self.tmp / "target")
        for place in looked_at.other_places("twin"):
            with self.subTest(place=place), mock.patch.object(places, "_link_text", return_value=place):
                self.refused('"twin_root"', "export", str(root))
                self.refused("must be an absolute folder path on this computer", "trust", str(root))

    def test_the_twin_next_to_the_project(self):
        n = 0
        for name in ("twin", "obf"):                            # today's name, and the one before it
            for place in looked_at.other_places("twin"):
                n += 1                                          # each with a project and an empty folder of its own
                root = self.project(f"p{n}")
                link = self.link(self.tmp / f"{name}_{Project(root)._tag()}", f"target{n}")
                with self.subTest(name=name, place=place), \
                        mock.patch.object(places, "_link_text", return_value=place):
                    self.refused(f"{link} is a link to a place that is not on this computer", "export", str(root))

    def test_the_vault_of_the_project_in_the_vault(self):
        other = self.tmp / "other"
        other.mkdir()
        root = self.exported("one", project=str(other))
        self.link(other / ".doppel")
        (self.tmp / "target" / "vault.json").write_text("{}", encoding="utf-8")
        self.assertEqual(Project(root).copy_of, str(other))
        self.assertFalse(getattr(Project(root), "copy_unseen", False))      # not there in an older version
        for place in looked_at.other_places("x"):
            with self.subTest(place=place), mock.patch.object(places, "_link_text", return_value=place), \
                    looked_at.watch(str(other / ".doppel" / "vault.json")) as seen:
                try:
                    p = Project(root)
                    got = p.copy_of, p.copy_unseen
                except looked_at.LookedUp:
                    got = None
                self.assertEqual(seen, [])
                self.assertEqual(got, (str(other), True))


class Tools(Base):
    def test_a_tool_in_another_place(self):
        n = 0
        for key in trust.PATH_KEYS:
            for place in looked_at.other_places("cc.exe"):
                n += 1
                with self.subTest(key=key, place=place):
                    root = self.project(f"p{n}", **{key: place})
                    self.refused("must be an absolute path on this computer", "trust", str(root))

    def test_an_include_folder_in_another_place(self):
        """Never looked up before the user confirmed it, also not by the confirmation itself; then it is used."""
        no_compiler = mock.patch("doppelcode.headers.find_compiler", return_value=None)
        no_compiler.start()
        self.addCleanup(no_compiler.stop)
        for n, place in enumerate(looked_at.other_places("inc")):
            with self.subTest(place=place):
                root = self.project(f"p{n}")
                (root / "m.c").write_text("#include <widget.h>\nint soften(void) { return 1; }\n", encoding="utf-8")
                Project(root).export()
                (root / ".doppel" / "config.json").write_text(json.dumps({"include_dirs": [place]}), encoding="utf-8")
                self.refused("doppel trust", "export", str(root))
                self.refused("doppel trust", "check", str(root), "--no-compile")
                for argv in (("import", str(root)),
                             ("translate", str(root), "--to-twin", "--text", "soften in m.c")):
                    self.run_cli(*argv)                 # done or not: run_cli fails when the folder is looked up
                code, out, err = self.run_cli("trust", str(root))
                self.assertEqual(code, 0, err)
                self.assertIn("include_dirs", out)
                with looked_at.watch(self.name), self.assertRaises(looked_at.LookedUp):
                    Project(root).export()


class SetFile(Base):
    def set_file(self, root: str) -> Path:
        f = self.tmp / "set.json"
        f.write_text(json.dumps({"members": [{"n": 1, "root": root}]}), encoding="utf-8")
        return f

    def test_a_project_in_another_place(self):
        for place in looked_at.other_places("gauge"):
            with self.subTest(place=place):
                f = self.set_file(place)
                self.refused("doppel trust", "translate", "--set", str(f), "--to-twin", "--text", "x")
                self.refused("project_1", "translate", "--set", str(f), "--to-twin", "--text", "x")

    def test_a_project_known_here_is_looked_up_as_before(self):
        for place in looked_at.other_places("gauge"):
            self.known(place)
            f = self.set_file(place)
            with self.subTest(place=place), looked_at.watch(self.name), self.assertRaises(looked_at.LookedUp):
                read_set(f)

    def test_a_relative_folder(self):
        self.project("gauge")
        before = os.getcwd()
        os.chdir(self.tmp)
        try:
            self.assertEqual([(n, Path(r).resolve()) for n, r in read_set(self.set_file("gauge"))],
                             [(1, self.tmp / "gauge")])
        finally:
            os.chdir(before)


class Preview(Base):
    def apply(self, root: Path, **manifest) -> str:
        return self.apply_any(root, manifest)

    def apply_any(self, root: Path, manifest) -> str:
        folder = self.tmp / "preview"
        folder.mkdir(exist_ok=True)
        (folder / PREVIEW_MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        with looked_at.watch(self.name), self.assertRaises(DoppelError) as caught:
            Project(root).apply_preview(folder)
        return str(caught.exception)

    def row(self, root: Path) -> dict:
        """What a preview keeps for a file that did not change since: a command goes on to the next step with it."""
        kept = self.vault(root)["baseline"]["m.py"]
        return {"file": "m.py", **{k: kept[k] for k in ("twin", "twin_sha", "orig_sha")}}

    def test_the_project_in_the_preview(self):
        root = self.exported("one")
        for place in (*looked_at.other_places("gauge"), str(self.tmp), 5):
            with self.subTest(place=place), self.no_type_error(place):
                self.assertIn("for another project", self.apply(root, project=place))

    def test_a_file_outside_the_project(self):
        root = self.exported("one")
        for place in (*looked_at.other_places("m.py"), "../m.py"):
            for key in ("file", "twin"):
                entry = {**self.row(root), key: place}
                with self.subTest(entry=entry), looked_at.watch("/../m.py"):    # "../m.py" is not looked up either
                    self.assertIn("is not valid", self.apply(root, project=str(root), files=[entry]))

    def test_a_damaged_preview(self):
        root = self.exported("one")
        whole = self.row(root)
        lists = [5, "m.py", {"m.py": whole}, ["m.py"], [None], [{}], [{**whole, "file": ["m.py"]}]]
        lists += [[{k: v for k, v in whole.items() if k != gone}] for gone in whole]
        cases = [{"files": files} for files in lists]
        cases += [{"files": [whole], "renames": "x"}, {"files": [whole], "renames": {"x": 1}},
                  {"files": [whole], "accept": 5}, {"files": [whole], "accept": [["x"]]}]
        for case in cases:
            with self.subTest(case=case):
                self.assertIn("is not valid", self.apply(root, project=str(root), **case))
        for manifest in ([], 5, "x", None):
            with self.subTest(manifest=manifest):
                self.assertIn("is not valid", self.apply_any(root, manifest))


if __name__ == "__main__":
    unittest.main()
