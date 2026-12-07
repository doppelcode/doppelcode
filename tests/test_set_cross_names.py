"""In a working set, a line about one project must not keep another project's
real name.

Names: a line or block about project 1 was translated with project 1's vault only, and a name only project 2's vault
knows (quoted, so not evidence of which project the line is about) was kept as it is and marked resolved, so no
warning appeared. Now such a name is translated with the vault that knows it; a name two other vaults know is an
ambiguous_name with the choices.

Twin words: the "the other twin already shows this word" rule read every file under the twin folder, where the agent
writes. Now only files the last export wrote, unchanged since, count.

Fixtures are invented: three small C projects in folders pa, pb and pc (short folder names, so a folder name is
not a sensitive term inside the function names).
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

MOTOR_C = """int motor_ramp_start(int level)
{
    return level + 1;
}
"""
BOOT_C = """int boot_image_verify(int image)
{
    return image * 2;
}

int crc_window_load(int seed)
{
    return seed ^ 3;
}
"""
FLASH_C = """int crc_window_load(int seed)
{
    return seed ^ 5;
}

int flash_sector_wipe(int sector)
{
    return sector - 1;
}
"""


class SetCrossNames(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_cross_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.motor = self.make("pa", {"src/motor.c": MOTOR_C}, 1)
        self.boot = self.make("pb", {"src/image_check.c": BOOT_C}, 2)
        self.set_file = self.write_set([(1, self.motor), (2, self.boot)])

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str], n: int) -> Project:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        Project(root, self.tmp / "set" / f"project_{n}").export(name_space=n)
        return Project(root)

    def write_set(self, members) -> Path:
        f = self.tmp / f"set_{len(members)}.json"
        f.write_text(json.dumps({"members": [{"n": n, "root": str(p.root)} for n, p in members]}), encoding="utf-8")
        return f

    def translate(self, text: str, set_file: Path | None = None) -> tuple[int, dict]:
        raw, err = io.BytesIO(), io.StringIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", new=out), contextlib.redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            code = cli.main(["translate", "--set", str(set_file or self.set_file), "--to-twin", "--json",
                             "--text", text])
        out.flush()
        self.assertIn(code, (0, 3), err.getvalue())
        return code, json.loads(raw.getvalue().decode("utf-8"))

    # -- the fixture -------------------------------------------------------------------------------------------
    def test_fixture_each_project_renames_its_own_names(self):
        self.assertEqual(self.motor.vault.words["motor_ramp_start"], "fn_1_0001")
        self.assertRegex(self.boot.vault.words["boot_image_verify"], r"^fn_2_")
        self.assertNotIn("boot_image_verify", self.motor.vault.words)

    # -- names ---------------------------------------------------------------------------------------------------
    def test_report_repro_quoted_name_of_project_2_in_a_line_about_project_1(self):
        """The case: the real name stayed and the warning list was empty."""
        code, data = self.translate('In src/motor.c log "boot_image_verify failed" when motor_ramp_start returns 0')
        self.assertNotIn("boot_image_verify", data["text"], data)
        self.assertIn(f'"{self.boot.vault.words["boot_image_verify"]} failed"', data["text"])
        self.assertIn(self.motor.vault.words["motor_ramp_start"], data["text"])
        self.assertIn("project_1/src/", data["text"])

    def test_unquoted_name_of_project_2_in_a_code_block_about_project_1(self):
        code, data = self.translate("```\nint r = motor_ramp_start(1);\nif (!boot_image_verify(r)) return;\n```")
        self.assertNotIn("boot_image_verify", data["text"], data)
        self.assertIn(self.boot.vault.words["boot_image_verify"], data["text"])

    def test_quoted_file_path_of_project_2_in_a_line_about_project_1(self):
        """The path branch had the same hole: a path only project 2 has, quoted in a line about project 1."""
        self.assertIn("src/image_check.c", self.boot.vault.baseline)
        twin_rel = self.boot.vault.baseline["src/image_check.c"]["twin"]
        self.assertNotIn("image_check", twin_rel, "fixture: the file name is renamed in project 2's twin")
        code, data = self.translate('motor_ramp_start fails when "src/image_check.c" is missing')
        self.assertNotIn("image_check", data["text"], data)
        self.assertIn(f"project_2/{twin_rel}", data["text"])

    def test_three_members_a_name_two_other_vaults_know_is_asked_never_kept(self):
        flash = self.make("pc", {"src/flash.c": FLASH_C}, 3)
        set3 = self.write_set([(1, self.motor), (2, self.boot), (3, flash)])
        code, data = self.translate('motor_ramp_start must log "crc_window_load failed"', set3)
        # an ambiguous name is never guessed: it stays in the text and its warning stops the send until the user
        # answers "Which project?" (before the fix the warning list was empty)
        amb =[w for w in data["warnings"] if w["kind"] == "ambiguous_name"]
        self.assertEqual([w["text"] for w in amb], ["crc_window_load"], data["warnings"])
        self.assertEqual({c["project"] for c in amb[0]["choices"]}, {2, 3})
        self.assertEqual(code, 3, "an unresolved name stops the send")

    def test_three_members_choose_answers_the_question(self):
        flash = self.make("pc", {"src/flash.c": FLASH_C}, 3)
        set3 = self.write_set([(1, self.motor), (2, self.boot), (3, flash)])
        raw, err = io.BytesIO(), io.StringIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", new=out), contextlib.redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            cli.main(["translate", "--set", str(set3), "--to-twin", "--json", "--choose", "crc_window_load=3",
                      "--text", 'motor_ramp_start must log "crc_window_load failed"'])
        out.flush()
        data = json.loads(raw.getvalue().decode("utf-8"))
        self.assertIn(flash.vault.words["crc_window_load"], data["text"])
        self.assertFalse([w for w in data["warnings"] if w["kind"] == "ambiguous_name"])

    def test_own_name_of_the_line_still_uses_its_vault(self):
        code, data = self.translate("Why does motor_ramp_start return level + 1?")
        self.assertIn(self.motor.vault.words["motor_ramp_start"], data["text"])
        self.assertEqual(code, 0, data["warnings"])

    # -- twin words ---------------------------------------------------------------------------------------------------
    def test_a_word_written_into_another_twin_does_not_unlock_a_quoted_name(self):
        """The agent writes project 1's real name into a new file of project 2's twin: the quoted name must still be
        renamed in a line about no project."""
        (self.tmp / "set" / "project_2" / "notes.txt").write_text("motor_ramp_start\n", encoding="utf-8")
        code, data = self.translate('Why is "motor_ramp_start" slow?')
        self.assertNotIn("motor_ramp_start", data["text"], data)

    def test_a_word_edited_into_an_exported_twin_file_does_not_count(self):
        twin_file = self.tmp / "set" / "project_2" / self.boot.vault.baseline["src/image_check.c"]["twin"]
        twin_file.write_text(twin_file.read_text(encoding="utf-8") + "/* motor_ramp_start */\n", encoding="utf-8")
        code, data = self.translate('Why is "motor_ramp_start" slow?')
        self.assertNotIn("motor_ramp_start", data["text"], data)


if __name__ == "__main__":
    unittest.main()
