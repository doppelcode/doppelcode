"""The credential scan must end in time on every text, and find exactly what it found before.

The scan reads every text that goes into the twin. The search for a value assigned to a name such as ``api_token``
got very slow on long names that repeat such a word. It decides which values are found, so the pattern it had before
is kept here and compared: the same names, the same values, at the same places.
"""

from __future__ import annotations

import itertools
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import doppel_home, in_time  # noqa: E402,F401  (the run's temporary per-user folder)

from doppelcode import secretscan  # noqa: E402

BEFORE = re.compile(r"(?i)\b([\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|auth[_-]?key|"
                    r"access[_-]?key|private[_-]?key)[\w.-]*)[\"']?\s*[:=]\s*[\"']([^\s\"']{12,})[\"']")
VALUE = "EXAMPLE_ONLY_NOT_A_KEY_0001"       # invented
SHORT = "EXAMPLE_0001"                      # invented; 12 characters, the shortest that counts


def found(pattern: re.Pattern, text: str) -> list[tuple]:
    """Every match: the place of the name and the place of the value."""
    return [(m.span(1), m.span(2)) for m in pattern.finditer(text)]


class ScanTests(unittest.TestCase):
    def test_long_names_end_in_time(self):
        for name, text in {"500 words": "token-" * 500, "5,000 words": "token-" * 5000, "no word": "a-" * 16000,
                           "words without a break": "password" * 4000, "dashes": "-" * 30000,
                           "spaces": "token" + " " * 30000}.items():
            with self.subTest(name):
                self.assertEqual(in_time.call("secretscan", "scan", text), [[]])

    def test_a_value_after_a_very_long_name_is_found(self):
        name = "token-" * 5000
        got = in_time.call("secretscan", "scan", f'{name} = "{VALUE}"')
        self.assertIsNotNone(got, "the scan did not end")
        start = len(name) + 4
        self.assertEqual([(h["kind"], h["start"], h["end"]) for h in got[0]],
                         [("possible secret", start, start + len(VALUE))])

    def assert_same(self, texts) -> int:
        hits = 0
        for text in texts:
            old = found(BEFORE, text)
            hits += bool(old)
            if found(secretscan._ASSIGN_RE, text) != old:
                self.fail(f"{text!r}: before {old}, now {found(secretscan._ASSIGN_RE, text)}")
        return hits

    def test_same_places_as_before_for_every_short_text(self):
        parts = ["token", "a", "-", ".", "_", " ", '"', "'", "=", ":", SHORT]
        hits = self.assert_same("".join(p) for n in range(6) for p in itertools.product(parts, repeat=n))
        self.assertEqual(hits, 8)                # the word, = or :, and the value in one of two quotes on each side

    def test_longer_samples_give_the_same_as_before(self):
        value, other = f'"{VALUE}"', "'EXAMPLE_ONLY_NOT_A_KEY_0002'"
        samples = [                              # (text, how many values are found)
            (f"my.db-password_old = {value}", 1), (f"cfg.Main-api_key.v2: {other}", 1),
            (f'"my.db-password_old": {value},', 1), (f"'x-auth-key-2' : {other}", 1),
            (f"token_secret-password.pwd = {value}", 1), (f"password.password.password={other}", 1),
            (f"old-token.new-token_token = {value}", 1), (f"apikeytokenpwd = {value}", 1),
            (f"a_token = {value}; b_secret = {other}", 2), (f'{{"pwd": {value}, "my.api-key": {other}}}', 2),
            (f"token={value}token={other}", 2), (f"db.password={value} db.host={other}", 1),
            (f"--client-secret={value}", 1), (f"  ..hidden_token.. = {value}", 1),
            (f"my.db-password_old = {VALUE}", 0), (f"my.db-password_old = {value[:-1]}", 0),
            (f"my.db-password_old {value}", 0), (f"my.db-password old = {value}", 0), (f"my.db-host_old = {value}", 0),
        ]
        for word in ("password", "passwd", "pwd", "secret", "token", "apikey", "api_key", "api-key", "authkey", "auth_key",
                     "auth-key", "accesskey", "access_key", "access-key", "privatekey", "private_key", "private-key"):
            for name in (word, word.upper(), f"my.db-{word}_old", f"{word}.{word}", f"X{word}9"):
                samples += [(f"{name} = {value}", 1), (f'"{name}": {other}', 1), (f"{name} = {VALUE}", 0)]
            for n in (99, 100, 101):
                samples += [(f"{word}{'a' * n} = {value}", 1), (f"{word}{'_b-.' * 26}"[:len(word) + n] + f"={other}", 1),
                            (f"{'a.' * n}{word}{'c' * n}: {value}", 1)]
        for text, count in samples:
            self.assert_same([text])
            now = secretscan.scan(text)
            with mock.patch.object(secretscan, "_ASSIGN_RE", BEFORE):
                self.assertEqual(now, secretscan.scan(text), text)
            self.assertEqual(len([h for h in now if h.kind == "possible secret"]), count, text)

    def test_same_places_as_before_for_names_before_a_value(self):
        parts = ["token", "PWD", "api_key", "-", ".", "_", "a", " ", '"', "\u00e9"]
        names = ["".join(p) for n in range(5) for p in itertools.product(parts, repeat=n)]
        tails = [f'="{SHORT}"', f" : '{SHORT}'", f'"\n=\n"{SHORT}"', f'="{SHORT}', f'={SHORT}"', f'="{SHORT[1:]}"',
                 f'="{SHORT}"token="{SHORT}"']
        hits = self.assert_same(name + tail for name in names for tail in tails)
        self.assertGreater(hits, 1000)

    def test_same_places_as_before_for_names_longer_than_100_characters(self):
        texts = []
        for n in (90, 99, 100, 101, 150, 400):
            for name in ("a" * n + "token", "token" + "a" * n, "a" * n + "token" + "b" * n, "a-" * (n // 2) + "token",
                         "token" + ".a" * (n // 2), "-" * n + "token", "token" + "-" * n, "a" * n, "a-" * (n // 2)):
                texts += [f'{pre}{name}{tail}' for pre in ("", 'x "')
                          for tail in (f'="{VALUE}"', f"' : '{VALUE}'", f'= "{VALUE}', f' "{VALUE}"')]
        self.assertGreater(self.assert_same(texts), 100)

    def test_same_places_as_before_for_known_forms(self):
        names = ["password", "db_password", "DB-PASSWORD", "x.passwd", "pwd2", "client_secret_v2", "apikey", "api-key",
                 "auth_key", "accesskey", "private-key", "--token", "..token", "_token", "a..-token", "my.token.-",
                 "to\u212aen", "\u017fecret", "\u00e9token", "tok-en", "passwor"]
        texts = [f'{pre}{name}{mid}"{VALUE}"' for pre in ("", " ", "(", "$", "\n", '"', "x=")
                 for name in names for mid in ("=", " = ", ": ", '": ', "' :\n ", " == ", "")]
        self.assertGreater(self.assert_same(texts), 500)


if __name__ == "__main__":
    unittest.main()
