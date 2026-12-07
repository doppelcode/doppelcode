"""DoppelCode 0.7.0b14: doppel translate --set - one request across a working set of projects (each with its own
vault), and the answer back. Every test goes through the
command line, as the editor extension runs it."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOPPELCODE_HOME", str(Path(tempfile.mkdtemp(prefix="doppel_home_")).resolve()))

from doppelcode import cli  # noqa: E402
from doppelcode.project import Project  # noqa: E402

# Two small projects with one function name in common (init_uart) and other names before it, so the two vaults give
# it different twin names
MOTOR_C = """static int scale_speed(int v)
{
    return v * 2;
}

int init_uart(int baud)
{
    return scale_speed(baud);
}

int motor_start(void)
{
    return init_uart(9600);
}
"""
BOOT_C = """static int boot_check(int x)
{
    return x + 1;
}

static int flash_erase(int page)
{
    return page;
}

int init_uart(int baud)
{
    return boot_check(baud) + flash_erase(0);
}
"""


class SetBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_set_")).resolve()
        self.motor = self.make("motor_control", {"src/motor.c": MOTOR_C})
        self.boot = self.make("bootloader", {"src/boot.c": BOOT_C})
        self.set_file = self.tmp / "set.json"
        self.set_file.write_text(json.dumps({"id": "4f2a00", "folder": str(self.tmp / "set_4f2a"), "members": [
            {"n": 1, "root": str(self.motor.root)}, {"n": 2, "root": str(self.boot.root)}]}), encoding="utf-8")
        self.mw, self.bw = self.motor.vault.words, self.boot.vault.words

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str]) -> Project:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        Project(root, self.tmp / "set_4f2a" / f"project_{1 if name == 'motor_control' else 2}").export()
        return Project(root)

    def run_cli(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.BytesIO(), io.StringIO()
        fake_in = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        fake_out = io.TextIOWrapper(out, encoding="utf-8")
        with mock.patch("sys.stdin", new=fake_in), mock.patch("sys.stdout", new=fake_out), redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            code = cli.main(list(args))
        fake_out.flush()
        return code, out.getvalue().decode("utf-8"), err.getvalue()

    def to_twin(self, text: str, *extra: str) -> tuple[int, dict]:
        code, out, err = self.run_cli("translate", "--set", str(self.set_file), "--to-twin", "--json", *extra,
                                      "--text", text)
        self.assertIn(code, (0, 3), err)
        return code, json.loads(out)

    def to_original(self, text: str) -> str:
        code, out, err = self.run_cli("translate", "--set", str(self.set_file), "--to-original", "--text", text)
        self.assertEqual(code, 0, err)
        return out


class FixtureTests(SetBase):
    def test_the_shared_name_differs_between_the_vaults(self):
        """Without this, every ambiguity test below would pass vacuously."""
        self.assertIn("init_uart", self.mw)
        self.assertIn("init_uart", self.bw)
        self.assertNotEqual(self.mw["init_uart"], self.bw["init_uart"])


class RequestTests(SetBase):
    def marked(self, n: int, twin: str) -> str:
        """A name meant in one project whose twin name the other vault also has carries its project."""
        other = self.bw if n == 1 else self.mw
        return f"{twin} (project_{n})" if twin in other.values() else twin

    def test_a_name_one_project_has(self):
        code, data = self.to_twin("Why does motor_start fail? And boot_check?")
        self.assertEqual(code, 0, data["warnings"])
        self.assertEqual(data["text"], f"Why does {self.marked(1, self.mw['motor_start'])} fail? And "
                                       f"{self.marked(2, self.bw['boot_check'])}?")

    def test_a_file_path_gets_its_subfolder(self):
        code, data = self.to_twin("Read src/boot.c and src/motor.c.")
        self.assertEqual(code, 0, data["warnings"])
        self.assertEqual(data["text"], f"Read project_2/src/{self.bw['boot']}.c and project_1/src/{self.mw['motor']}.c.")

    def test_a_name_in_two_projects_is_never_guessed(self):
        code, data = self.to_twin("Make `init_uart` faster.")
        self.assertEqual(code, 3)
        amb = [w for w in data["warnings"] if w["kind"] == "ambiguous_name"]
        self.assertEqual(len(amb), 1, data["warnings"])
        self.assertEqual(amb[0]["text"], "init_uart")
        self.assertEqual(amb[0]["severity"], "warning")
        self.assertEqual(amb[0]["choices"], [{"project": 1, "twin": self.mw["init_uart"]},
                                             {"project": 2, "twin": self.bw["init_uart"]}])
        self.assertNotIn(self.mw["init_uart"], data["text"])
        self.assertNotIn(self.bw["init_uart"], data["text"])

    def test_choose_and_prefer_resolve_it(self):
        code, data = self.to_twin("Make `init_uart` faster.", "--choose", "init_uart=2")
        self.assertEqual((code, data["text"]), (0, f"Make `{self.marked(2, self.bw['init_uart'])}` faster."))
        code, data = self.to_twin("Make `init_uart` faster.", "--prefer", "1")
        self.assertEqual((code, data["text"]), (0, f"Make `{self.marked(1, self.mw['init_uart'])}` faster."))
        # the choice wins over the preference
        code, data = self.to_twin("Make `init_uart` faster.", "--prefer", "1", "--choose", "init_uart=2")
        self.assertEqual(data["text"], f"Make `{self.marked(2, self.bw['init_uart'])}` faster.")

    def test_a_chosen_name_carries_its_project_when_its_twin_name_is_in_both(self):
        """The agent sees fn_0003 in both project folders; the mark says which one is meant."""
        twin = self.bw["init_uart"]
        self.assertIn(twin, self.mw.values(), "the fixture: the bootloader's twin name is also a motor_control name")
        code, data = self.to_twin("Fix init_uart please", "--choose", "init_uart=2")
        self.assertEqual((code, data["text"]), (0, f"Fix {twin} (project_2) please"))

    def test_a_name_whose_twin_is_in_one_vault_only_has_no_mark(self):
        # the bootloader's vault gets one more name than motor_control's has (each vault numbers its own names)
        (self.boot.root / "src" / "extra.c").write_text("int erase_all_pages(int count)\n{\n    return count;\n}\n",
                                                         encoding="utf-8")
        Project(self.boot.root, self.tmp / "set_4f2a" / "project_2").export()
        twin = Project(self.boot.root).vault.words["erase_all_pages"]
        self.assertNotIn(twin, self.mw.values())
        code, data = self.to_twin("Fix erase_all_pages please")
        self.assertEqual((code, data["text"]), (0, f"Fix {twin} please"))

    def test_a_name_both_vaults_map_alike_is_not_ambiguous(self):
        # "baud" is a parameter in both files: both vaults may give it a name; when they agree it is not asked
        same = {k for k in self.mw if k in self.bw and self.mw[k] == self.bw[k]}
        for name in same:
            code, data = self.to_twin(f"Check `{name}`.")
            self.assertFalse([w for w in data["warnings"] if w["kind"] == "ambiguous_name"], name)

    def test_a_name_of_the_other_project_is_not_unknown(self):
        code, data = self.to_twin("Compare flash_erase and scale_speed.")
        self.assertEqual(code, 0, data["warnings"])
        self.assertFalse([w for w in data["warnings"] if w["kind"] == "unknown_identifier"])

    def test_a_real_unknown_name_is_still_a_warning(self):
        code, data = self.to_twin("Rename uart_secret_table please.")
        self.assertEqual(code, 3)
        self.assertIn("unknown_identifier", [w["kind"] for w in data["warnings"]])

    def test_a_project_folder_name_is_a_warning(self):
        code, data = self.to_twin("In the bootloader project, what does main do?")
        self.assertEqual(code, 3)
        self.assertIn("sensitive_term", [w["kind"] for w in data["warnings"]])

    def test_plain_text_mode_prints_the_ambiguity_on_stderr(self):
        code, out, err = self.run_cli("translate", "--set", str(self.set_file), "--to-twin", "--text",
                                      "Fix init_uart()")
        self.assertEqual(code, 3)
        self.assertIn("ambiguous name", err)
        self.assertIn("which project?", err)


class AnswerTests(SetBase):
    def test_a_path_decides_the_vault(self):
        b_init, m_init = self.bw["init_uart"], self.mw["init_uart"]
        line = f"In project_2/src/{self.bw['boot']}.c:11 {b_init} calls {self.bw['boot_check']}.\n"
        self.assertEqual(self.to_original(line), "In project_2/src/boot.c:11 init_uart calls boot_check.\n")
        line = f"In project_1/src/{self.mw['motor']}.c, {m_init} is called by {self.mw['motor_start']}.\n"
        self.assertEqual(self.to_original(line), "In project_1/src/motor.c, init_uart is called by motor_start.\n")

    def test_a_twin_name_two_vaults_read_differently_is_shown_both_ways(self):
        # a twin name both vaults use, for different real names (each vault numbers its own names)
        back_m = {v: k for k, v in self.mw.items()}
        back_b = {v: k for k, v in self.bw.items()}
        both = sorted(t for t in back_m if t in back_b and back_m[t] != back_b[t])
        self.assertTrue(both, "the fixture has a twin name in both vaults")
        t = both[0]
        self.assertEqual(self.to_original(f"Look at {t} first.\n"),
                         f"Look at {t} (project_1: {back_m[t]} / project_2: {back_b[t]}) first.\n")

    def test_a_marked_name_is_read_with_its_project(self):
        """The answer's "fn_0003 (project_2)" is the bootloader's name, not shown both ways."""
        twin = self.bw["init_uart"]
        self.assertEqual(self.to_original(f"I changed {twin} (project_2) to return early." + chr(10)),
                         "I changed init_uart (project_2) to return early." + chr(10))

    def only_in_boot(self) -> tuple[str, str]:
        """A twin name only the bootloader's vault has, and its real name."""
        mine = set(self.mw.values())
        return next((t, r) for r, t in sorted(self.bw.items()) if t not in mine)

    def test_a_name_only_one_vault_has_needs_no_subfolder(self):
        twin, real = self.only_in_boot()
        self.assertEqual(self.to_original(f"{twin} is slow.\n"), f"{real} is slow.\n")

    def test_a_code_block_follows_the_file_named_before_it(self):
        t = self.bw["init_uart"]
        text = (f"project_2/src/{self.bw['boot']}.c:\n```c\nint {t}(int {self.bw['baud']})\n```\n"
                f"Then {t} again.\n")
        out = self.to_original(text)
        self.assertIn("```c\nint init_uart(int baud)\n```\n", out)

    def test_stream_is_line_by_line_with_the_same_rules(self):
        t1 = self.mw["motor_start"]
        t2, real = self.only_in_boot()
        text = f"\x1e\x01project_1/src/{self.mw['motor']}.c: {t1}\n\x1e\x01{t2} too\n"
        code, out, err = self.run_cli("translate", "--set", str(self.set_file), "--to-original", "--stream",
                                      stdin=text)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"\x1e\x01project_1/src/motor.c: motor_start\n\x1e\x01{real} too\n")

    def test_a_fence_after_a_tagged_line_keeps_its_project(self):
        t = self.bw["init_uart"]
        text = f"\x1e\x01See project_2/src/{self.bw['boot']}.c\n\x1e\x01```\n\x1e\x01{t}();\n\x1e\x01```\n"
        code, out, _ = self.run_cli("translate", "--set", str(self.set_file), "--to-original", "--stream", stdin=text)
        self.assertEqual(out.split("\n")[2], "\x1e\x01init_uart();")


class SetFileTests(SetBase):
    def test_project_and_set_are_exclusive_and_one_is_needed(self):
        code, _, err = self.run_cli("translate", str(self.motor.root), "--set", str(self.set_file), "--to-twin",
                                    "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("--set", err)
        code, _, err = self.run_cli("translate", "--to-twin", "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("a project folder or --set", err)

    def test_bad_set_files_are_one_line(self):
        bad = self.tmp / "bad.json"
        for content, why in (("{", "not JSON"), ('{"members": []}', "names no members"),
                             ('{"members": [{"n": 1}]}', "needs a number n"),
                             (json.dumps({"members": [{"n": 1, "root": str(self.tmp / "gone")}]}),
                              "project_1: project folder not found")):
            bad.write_text(content, encoding="utf-8")
            code, _, err = self.run_cli("translate", "--set", str(bad), "--to-twin", "--text", "x")
            self.assertEqual(code, 2, content)
            self.assertIn(why, err)
            self.assertNotIn("Traceback", err)

    def test_a_member_without_a_twin_is_named(self):
        root = self.tmp / "fresh"
        (root / "src").mkdir(parents=True)
        (root / "src" / "a.c").write_text("int a(void) { return 1; }\n", encoding="utf-8")
        self.set_file.write_text(json.dumps({"members": [{"n": 1, "root": str(self.motor.root)},
                                                         {"n": 3, "root": str(root)}]}), encoding="utf-8")
        code, _, err = self.run_cli("translate", "--set", str(self.set_file), "--to-twin", "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("project_3: no twin yet", err)

    def test_choose_needs_name_equals_number(self):
        code, _, err = self.run_cli("translate", "--set", str(self.set_file), "--to-twin", "--choose", "init_uart",
                                    "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("--choose", err)

    def test_choose_and_prefer_need_set(self):
        code, _, err = self.run_cli("translate", str(self.motor.root), "--to-twin", "--prefer", "1", "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("--set", err)


if __name__ == "__main__":
    unittest.main()
