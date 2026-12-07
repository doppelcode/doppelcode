"""A twin folder that the extension took from the project's config.

The extension places a working-set member's twin in a set folder it reads from the project config (twin_root) and
runs export with --out. The CLI took every --out as the user's own choice, so the b13 trust step for a twin folder
named by the config was skipped. Now ``export --out DIR --out-from-config`` says where DIR came from: DIR must be an
absolute local path, and it is written only when it is this project's own twin or the user confirmed it once with
``doppel trust PROJECT --twin DIR``. A plain --out is unchanged. Fixtures are invented (a one-file project).
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doppelcode import cli

SRC = "int pump_cycle_count(int n)\n{\n    return n + 2;\n}\n"


class SetFolderTrust(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_e7_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.root = self.tmp / "pq"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "pump.c").write_text(SRC, encoding="utf-8")
        (self.root / ".doppel").mkdir()
        self.out = self.tmp / "shared" / "set_ab12" / "project_2"

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_out_from_config_stops_before_an_unconfirmed_folder(self):
        code, out, err = self.run_cli("export", str(self.root), "--out", str(self.out), "--out-from-config")
        self.assertEqual(code, 2, out + err)
        self.assertIn("doppel trust", err)
        self.assertIn("--twin", err)
        self.assertFalse(self.out.exists(), "nothing is written before the confirmation")

    def test_trust_twin_confirms_the_folder_and_export_goes_on(self):
        code, out, err = self.run_cli("trust", str(self.root), "--twin", str(self.out))
        self.assertEqual(code, 0, out + err)
        self.assertIn(str(self.out), out)
        code, out, err = self.run_cli("export", str(self.root), "--out", str(self.out), "--out-from-config")
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.out / "src").is_dir())
        # the next export into its own twin needs no new confirmation
        code, out, err = self.run_cli("export", str(self.root), "--out", str(self.out), "--out-from-config")
        self.assertEqual(code, 0, out + err)

    def test_a_relative_folder_from_the_config_is_refused(self):
        code, out, err = self.run_cli("export", str(self.root), "--out", os.path.join("..", "shared"),
                                      "--out-from-config")
        self.assertEqual(code, 2, out + err)
        self.assertIn("absolute", err)

    def test_a_network_folder_from_the_config_is_refused(self):
        code, out, err = self.run_cli("export", str(self.root), "--out", r"\\filer\share\set_ab12\project_2",
                                      "--out-from-config")
        self.assertEqual(code, 2, out + err)
        self.assertIn("absolute", err)

    def test_trust_twin_refuses_a_relative_folder(self):
        code, out, err = self.run_cli("trust", str(self.root), "--twin", "shared")
        self.assertEqual(code, 2, out + err)

    def test_a_plain_out_is_the_users_own_choice_as_before(self):
        code, out, err = self.run_cli("export", str(self.root), "--out", str(self.out))
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.out / "src").is_dir())

    def test_out_from_config_needs_out(self):
        code, out, err = self.run_cli("export", str(self.root), "--out-from-config")
        self.assertEqual(code, 2, out + err)


if __name__ == "__main__":
    unittest.main()
