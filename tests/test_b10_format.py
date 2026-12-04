"""DoppelCode 0.7.0b10 (Part A, A1): format specifiers in hidden strings (strings: hide) stay visible."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import headers, strhide  # noqa: E402
from doppelcode.project import Project  # noqa: E402

STR_ID = re.compile(r"str_\d{4,}")


def hide(token: str) -> tuple[str, dict[str, str]]:
    store: dict[str, str] = {}
    ids: dict[str, str] = {}
    n = [0]

    def alloc() -> str:
        n[0] += 1
        return f"str_{n[0]:04d}"
    return strhide.hide_literal(token, store, ids, alloc), store


class FormatSpecifierTests(unittest.TestCase):
    """The AI must still see every format specifier of a hidden string; the words go."""

    CASES = [
        # (literal, the twin's literal)
        (r'"Sample rate: %d Hz, gain %.1f dB\n"', r'"str_0001 %d %.1f\n"'),
        (r'"Level %*d of %.*f\n"', r'"str_0001 %*d %.*f\n"'),
        ('"Total: %"', '"str_0001 %"'),                                   # C: "Total: %" PRIu64
        ('"Width: %-08"', '"str_0001 %-08"'),
        ('L"Meter error %ls at %d"', 'L"str_0001 %ls %d"'),
        ('"Rate %d Hz (%s)"', '"str_0001 %d %s"'),
        ('"Rate %(rate)d Hz in %(name)s"', '"str_0001 %(rate)d %(name)s"'),  # Python mapping / logging
        ('"%(asctime)s %(levelname)s meter: %(message)s"', '"str_0001 %(asctime)s %(levelname)s %(message)s"'),
        ('"Rate {} Hz, {:.2f} dB"', '"str_0001 {} {:.2f}"'),
        ('"Rate {0} Hz, {1:>8.3f}"', '"str_0001 {0} {1:>8.3f}"'),
        ('"Rate {rate} Hz, {gain:+.1f}"', '"str_0001 {rate} {gain:+.1f}"'),
        ('f"Rate {rate} Hz, {gain:.1f} dB"', 'f"str_0001 {rate} {gain:.1f}"'),
        ('"Rate {0} Hz, {1,10:F2} dB"', '"str_0001 {0} {1,10:F2}"'),       # C# composite
        ('$"Rate {rate} Hz, {gain:F1}"', '$"str_0001 {rate} {gain:F1}"'),  # C# interpolated
        ('"Rate %d Hz, %.2f dB%n"', '"str_0001 %d %.2f %n"'),             # Java
        ('"Rate %1$d Hz, %2$.2f dB, again %1$d"', '"str_0001 %1$d %2$.2f %1$d"'),   # Java / C positional
        ('"Rate {0,number,#.##} Hz"', '"str_0001 {0,number,#.##}"'),       # Java MessageFormat
        ('`Rate ${rate} Hz, ${gain.toFixed(1)} dB`', '`str_0001 ${rate} ${gain.toFixed(1)}`'),   # JS template
        ('`Nested ${a ? `x${b}` : "y"} end`', '`str_0001 ${a ? `x${b}` : "y"}`'),
    ]

    def test_specifiers_stay_words_go(self):
        for lit, want in self.CASES:
            with self.subTest(lit=lit):
                got, store = hide(lit)
                self.assertEqual(got, want)
                self.assertEqual(store, {"str_0001": lit})

    def test_round_trip(self):
        for lit, _ in self.CASES:
            with self.subTest(lit=lit):
                got, store = hide(lit)
                self.assertEqual(strhide.restore_literal(got, store, STR_ID), lit)

    def test_ai_edit_around_the_id_keeps_the_new_specifiers(self):
        got, store = hide('"Rate %1$d Hz, %2$.2f dB"')
        self.assertEqual(strhide.restore_literal('"str_0001 %1$d %2$.3f"', store, STR_ID),
                         '"Rate %1$d Hz, %2$.3f dB"')
        got, store = hide('`Rate ${rate} Hz`')
        self.assertEqual(strhide.restore_literal('`str_0001 ${rate_hz}`', store, STR_ID), '`Rate ${rate_hz} Hz`')

    def test_a_twin_from_b9_still_restores_unchanged(self):
        """0.7.0b9 hid these specifiers with the words: its placeholders must still read as untouched."""
        for lit, old in [('"Total: %"', '"str_0001"'), ('"Rate %(rate)d Hz"', '"str_0001"'),
                         ('"Rate %1$d Hz"', '"str_0001"'), ('`Rate ${rate} Hz`', '`str_0001 {rate}`')]:
            with self.subTest(lit=lit):
                self.assertEqual(strhide.restore_literal(old, {"str_0001": lit}, STR_ID), lit)

    def test_plain_text_and_percent_signs(self):
        self.assertEqual(hide('"Done: 100%"')[0], '"str_0001 %"')
        self.assertEqual(hide('"Cost: $5 (approx)"')[0], '"str_0001"')
        self.assertEqual(hide('"%02x"')[0], '"%02x"')                      # no words: left alone


class FormatSpecifierExportTests(unittest.TestCase):
    """Through a real export: C with <inttypes.h>, and a JavaScript template; check compiles the C twin."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless(headers.find_compiler(None), "the names of the system headers (PRIu64) come from a C compiler")
    def test_export_and_import_keep_the_specifiers(self):
        orig = self.tmp / "p"
        (orig / "src").mkdir(parents=True)
        c = ('#include <stdio.h>\n#include <inttypes.h>\n'
             'void meter_report(uint64_t frames, int rate_hz)\n{\n'
             '    printf("Total: %" PRIu64 " frames at %d Hz\\n", frames, rate_hz);\n}\n')
        js = 'function meterLine(rateHz) {\n  return `Rate ${rateHz} Hz`;\n}\n'
        (orig / "src" / "meter.c").write_text(c, encoding="utf-8")
        (orig / "src" / "meter.js").write_text(js, encoding="utf-8")
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({"strings": "hide"}), encoding="utf-8")
        Project(orig, self.tmp / "twin").export()
        p = Project(orig)
        twin_c = (self.tmp / "twin" / p.vault.baseline["src/meter.c"]["twin"]).read_text(encoding="utf-8")
        twin_js = (self.tmp / "twin" / p.vault.baseline["src/meter.js"]["twin"]).read_text(encoding="utf-8")
        self.assertRegex(twin_c, r'printf\("str_\d+ %" PRIu64 "str_\d+ %d\\n"')
        self.assertRegex(twin_js, r"`str_\d+ \$\{\w+\}`")
        self.assertNotIn("frames", twin_c)
        self.assertNotIn("Rate", twin_js)
        # the AI edits another line; the hidden strings come back as they were
        twin_file = self.tmp / "twin" / p.vault.baseline["src/meter.c"]["twin"]
        twin_file.write_text(twin_c.replace("{\n", "{\n    /* checked */\n", 1), encoding="utf-8")
        p.import_changes()
        self.assertIn('printf("Total: %" PRIu64 " frames at %d Hz\\n", frames, rate_hz);',
                      (orig / "src" / "meter.c").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
