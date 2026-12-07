"""Secret patterns in check, with file and line.

b12 added the first formats (provider key prefixes, PEM private keys, JWTs, scheme://user:password@host). This adds
the forms that were still missed: key=value connection strings (Password=...;), storage account keys, bearer tokens
in a header line, private key blocks whose header ends in "KEY BLOCK", and more key prefixes. Every value is built
from parts at run time and is obviously fake, so no credential-shaped literal is in this file.

Levels: the looser forms (key=value password, account
key, bearer token) are warnings: check names file and line and does not fail, export goes on and says it. A new key
prefix or a KEY BLOCK header is as exact as the b12 prefixes and stays a leak like them.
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

from doppelcode import cli, secretscan


def fake(*parts: str) -> str:
    return "".join(parts)


FILL = "EXAMPLEONLYNOTAKEY"


def found(text: str) -> list[secretscan.SecretHit]:
    return [h for h in secretscan.scan(text) if not h.hint]


class NewFormats(unittest.TestCase):
    def test_key_value_connection_string_password(self):
        hits = found(fake("Server=db01;Database=orders;User Id=app;", "Password=", "Fk7", "Qm2", "Lp9x;"))
        self.assertEqual([h.kind for h in hits], ["connection string password"])
        self.assertEqual(hits[0].shown, "Fk7Q****")
        self.assertTrue(hits[0].warn, "a looser form is a warning")

    def test_key_value_pwd_in_quotes(self):
        hits = found(fake('conn = "Host=h;Uid=app;', 'Pwd=', 'Zx81', 'Wq07', ';"'))
        self.assertEqual([(h.kind, h.warn) for h in hits], [("connection string password", True)])

    def test_storage_account_key(self):
        hits = found(fake("DefaultEndpointsProtocol=https;AccountName=acct;", "AccountKey=", FILL * 4, "AAAA==;"))
        self.assertEqual([(h.kind, h.warn) for h in hits], [("account key", True)])

    def test_bearer_token_in_a_header_line(self):
        hits = found(fake("Authorization: Bearer ", FILL, "0123456789abcdef"))
        self.assertEqual([(h.kind, h.warn) for h in hits], [("bearer token", True)])

    def test_private_key_block_header(self):
        hits = found(fake("-----BEGIN ", "PGP PRIVATE KEY BLOCK", "-----"))
        self.assertEqual([(h.kind, h.warn) for h in hits], [("PEM private key", False)])

    def test_more_key_prefixes(self):
        for value in (fake("AIza", FILL, "0" * 17), fake("glpat-", FILL, "00"), fake("hf_", FILL, "0" * 16),
                      fake("npm_", FILL, "0" * 18), fake("rk_live_", FILL)):
            with self.subTest(value=value[:6]):
                hits = found(f"key = '{value}'")
                self.assertEqual(len(hits), 1, value[:6])
                self.assertFalse(hits[0].warn, "an exact key prefix is a leak, as in b12")

    def test_the_b12_formats_are_still_leaks(self):
        hits = found(fake("url = 'postgres://app:", "Zx81Wq07", "@db01/orders'"))
        self.assertEqual([(h.kind, h.warn) for h in hits], [("connection string password", False)])

    def test_placeholders_and_empty_values_are_not_found(self):
        for text in ("Server=db;Password=;", "Server=db;Password=${DB_PASS};", "Server=db;Password=<password>;",
                     "Server=db;Password=***;", "Authorization: Bearer <token>", "Authorization: Bearer ${TOKEN}",
                     "AccountKey=<key>;", "the Password= field is required"):
            with self.subTest(text=text):
                self.assertEqual(found(text), [], text)


class CheckReportsFileAndLine(unittest.TestCase):
    """A credential that reaches the twin through a text file the export copies: export already stops (b13), so the
    twin is edited afterwards, as an agent or a person would; check names the file and the line, value masked."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_1137_")).resolve()
        self.home = mock.patch.dict(os.environ, {"DOPPELCODE_HOME": str(self.tmp / "home")})
        self.home.start()
        self.root = self.tmp / "pr"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "main.c").write_text("int gauge_read(int x)\n{\n    return x;\n}\n", encoding="utf-8")
        (self.root / "notes.txt").write_text("first line\nsecond line\n", encoding="utf-8")
        (self.root / ".doppel").mkdir()
        self.twin = self.tmp / "twin"

    def tearDown(self):
        self.home.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_check_warns_with_file_and_line_and_masks_the_value(self):
        code, text = self.run_cli("export", str(self.root), "--out", str(self.twin))
        self.assertEqual(code, 0, text)
        notes = next(self.twin.rglob("notes.txt"))
        secret = fake("Zx81", "Wq07", "Lm3")
        notes.write_text(fake("first line\n", "Server=db01;User Id=app;Password=", secret, ";\n"), encoding="utf-8")
        code, text = self.run_cli("check", str(self.root), "--no-compile", "--leaks-all")
        self.assertEqual(code, 0, f"a warning does not fail check\n{text}")
        rel = notes.relative_to(self.twin).as_posix()
        self.assertIn("warning:", text)
        self.assertRegex(text, rf"{rel}:2: connection string password Zx81\*\*\*\*", text)
        self.assertNotIn(secret, text, "the value is never printed whole")
        leaks_json = (self.root / ".doppel" / "leaks.json")
        if leaks_json.exists():
            self.assertNotIn(secret, leaks_json.read_text(encoding="utf-8"))

    def test_an_exact_key_prefix_still_fails_check(self):
        code, text = self.run_cli("export", str(self.root), "--out", str(self.twin))
        self.assertEqual(code, 0, text)
        notes = next(self.twin.rglob("notes.txt"))
        notes.write_text(fake("first line\n", "token = glpat-", FILL, "00\n"), encoding="utf-8")
        code, text = self.run_cli("check", str(self.root), "--no-compile", "--leaks-all")
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"access token glpa\*\*\*\*", text)

    def test_export_warns_and_goes_on_for_a_looser_form(self):
        secret = fake("Zx81", "Wq07", "Lm3")
        (self.root / "notes.txt").write_text(fake("first line\n", "Host=h;Uid=app;Pwd=", secret, ";\n"),
                                             encoding="utf-8")
        code, text = self.run_cli("export", str(self.root), "--out", str(self.twin))
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"warning:.*possible credential.*\n  notes\.txt:2: connection string password Zx81",
                         text)
        self.assertNotIn(secret, text)

    def test_export_still_stops_on_an_exact_key_prefix(self):
        (self.root / "notes.txt").write_text(fake("first line\n", "token = hf_", FILL, "0" * 16, "\n"),
                                             encoding="utf-8")
        code, text = self.run_cli("export", str(self.root), "--out", str(self.twin))
        self.assertEqual(code, 2, text)
        self.assertIn("export stopped", text)


if __name__ == "__main__":
    unittest.main()
