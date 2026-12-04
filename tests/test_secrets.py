"""Secret constants (spec Secret_Constants_and_Exposure_Ledger_Spec_v1.0, Part A)."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import secretconst as sc  # noqa: E402
from doppelcode.project import Project  # noqa: E402

# Gender_detector acceptance: set DOPPEL_GENDER_SAMPLE to simple_gender_detector.py (skipped otherwise)
GENDER = Path(os.environ.get("DOPPEL_GENDER_SAMPLE") or "-")

PY = '''import math

GAIN = 0.973  # doppel:secret
TABLE = [
    0.125, -0.25,
    0.375, 0.5,
]


def shape(x, cutoff=145):
    y = x * GAIN
    if x > 3.3:
        return y + 0x91
    return min(y, cutoff) + 1 + TABLE[0]


def report(x):
    # cutoff is 145 Hz
    return f"shape {shape(x):.2f}", "limit 145"
'''


class SecretTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_secret_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str], config: dict) -> tuple[Path, Path]:
        orig, twin = self.tmp / "p", self.tmp / "p_twin"
        for rel, text in files.items():
            (orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        return orig, twin

    @staticmethod
    def twin_py(twin: Path) -> Path:
        return next(p for p in twin.rglob("*.py") if p.name != "doppel_secrets.py")


class MarkingTests(SecretTestBase):
    def test_number_forms(self):
        self.assertEqual(sc.num_value("0x91"), 145)
        self.assertEqual(sc.num_value("1.45e2"), 145)
        self.assertEqual(sc.num_value("1_000"), 1000)
        self.assertEqual(sc.num_value("0x1bU"), 27)
        self.assertEqual(sc.num_value("1.0f"), 1.0)
        self.assertIsNone(sc.num_value("2j"))

    def test_tag_symbol_and_value_list(self):
        orig, twin = self.project({"m.py": PY}, {"secret_symbols": ["TABLE", "cutoff"], "secret_values": ["3.3"]})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        for value in ("0.973", "0.125", "-0.25", "145", "3.3", "0x91"):
            self.assertNotIn(value, text, value)
        self.assertRegex(text, r"= K_\d{4}\n\n\n")                         # the table, as a whole
        self.assertIn("from doppel_secrets import K_", text)
        self.assertIn("+ 1 +", text)                                      # a plain 1 stays
        dummies = (twin / "doppel_secrets.py").read_text(encoding="utf-8")
        self.assertIn("[0] * 4", dummies)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])
        self.assertEqual(rep.python_differ, [])

    def test_common_values_never_by_value_list(self):
        src = "a = 1\nb = 0.5\nc = 1  # doppel:secret\nd = 7\n"
        _, twin = self.project({"m.py": src}, {"secret_values": ["1", "0.5", "7"]})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        self.assertRegex(text, r"\n\w+ = 1\n\w+ = 0\.5\n\w+ = K_\d{4}  # .*\n\w+ = K_\d{4}\n")

    def test_leak_scan_finds_other_forms(self):
        hits = sc.leak_hits('x = 0x91\ny = 1.45e2\nz = "limit 145 Hz"\nw = 145\n', "python", {(145.0, False)}, [])
        self.assertEqual(sorted(h[0] for h in hits), [1, 2, 3, 4])
        orig, twin = self.project({"m.py": "LIMIT = 145\n"}, {"secret_symbols": ["LIMIT"], "strings": "keep"})
        p = self.twin_py(twin)
        p.write_text(p.read_text(encoding="utf-8") + 'NOTE = "0x91"\n', encoding="utf-8")
        self.assertTrue(any("secret value 0x91" in l for l in Project(orig).check(compile_check=False).leaks))

    def test_value_list_matches_number_tokens_by_value_and_form(self):
        # Pilot round 2: "3.0" hid every 3; "0.2f" turned "%.2f" into "%K_0008f".
        src = ('import numpy\n\n\ndef f(x, a):\n    for i in range(3):\n        x[i] *= 3.0\n'
               '    y = a * 3. + 0.2\n    print("%.2f %5.2f {:.2f}" % (y, 0.2, 3), f"{y:.2f}")\n'
               '    return x[3] + 0.2  # cut at 0.2, 3 taps\n')
        orig, twin = self.project({"m.py": src}, {"secret_values": ["3.0", "0.2f"], "strings": "keep",
                                                  "comments": "scrub"})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        self.assertIn("range(3)", text)                                  # the integer 3 is not 3.0
        self.assertIn("x[3]", text)
        self.assertNotIn("3.0", text)
        self.assertNotIn("3.", text.replace("K_", ""))
        self.assertNotIn("0.2", text.replace("%.2f %5.2f {:.2f}", "").replace("{y:.2f}", ""))
        self.assertIn('"%.2f %5.2f {:.2f}"', text)                        # format specs untouched
        self.assertIn('f"{y:.2f}"', text)
        self.assertRegex(text, r"# cut at K_\d{4}, 3 taps")
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.python_differ), ([], [], []))

    def test_c_format_strings_untouched(self):
        src = ('#include <stdio.h>\n\nstatic const float GATE = 0.2f;\n\n'
               'int main(void) {\n    float x = 0.2f * 3;\n'
               '    printf("gate %.2f %-8.2lf %5.2f\\n", GATE, 0.2, x);\n    return 0;\n}\n')
        orig, twin = self.project({"m.c": src}, {"secret_values": ["0.2f"], "strings": "keep"})
        text = next(twin.rglob("*.c")).read_text(encoding="utf-8")
        self.assertIn('"gate %.2f %-8.2lf %5.2f\\n"', text)
        self.assertNotIn("0.2", text)
        self.assertIn("* 3;", text)
        header = (twin / "doppel_secrets.h").read_text(encoding="utf-8")
        for alias in set(re.findall(r"K_\d{4}", text)):
            self.assertIn(f"#define {alias} ", header)                   # every alias in code is defined
        rep = Project(orig).check(compile_check=False)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))

    def test_secret_table_values_hidden_elsewhere(self):
        # Pilot round 2 (R2.1): a test generator hard-coded 4 of the 16 secret tones.
        tones = ('const double tones[] = {150.0, 175.0, 400.0, 3.0};\n'
                 'const int target[] = {10, 5, 3, 1};\n')
        gen = ('#include <math.h>\n\nchar path[400];\n\n'
               'void gen(float *b, int n) {\n'
               '    // Symbol 10: 400Hz, then 175 Hz\n'
               '    for (int i = 0; i < n; i++) b[i] = (float)sin(400.0 * i) + (float)sin(175.0 * i);\n'
               '    b[3] = 3.0f;\n}\n\n'
               'int other(void) { return 10 + 5; }\n')
        orig, twin = self.project({"tones.c": tones, "gen.c": gen},
                                  {"secret_symbols": ["tones", "target"], "strings": "keep"})
        texts = {p.name: p.read_text(encoding="utf-8") for p in twin.rglob("*.c")}
        g = next(v for v in texts.values() if "sin(" in v)
        self.assertNotIn("400.0", g)
        self.assertNotIn("175.0", g)
        self.assertRegex(g, r"\[400\]")                               # an integer 400 is not the tone 400.0
        self.assertNotRegex(g, r"400Hz|175 Hz")                          # comments: any form of a table value
        self.assertIn("return 10 + 5", g)                                 # small integers stay
        self.assertIn("3.0f", g)                                          # 3.0 is a small integer value
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))
        if rep.compiler:
            self.assertEqual((rep.compile_errors, rep.objects_differ), ([], []))
        users = Project(orig).secret_table_users()
        self.assertEqual(users, {("gen.c", "gen"): 2})
        items = {i["symbol"]: i for i in Project(orig).outline()}
        self.assertEqual(items["gen"]["secret_table_values"], 2)
        self.assertEqual(items["other"]["secret_table_values"], 0)

    def test_secret_table_values_hidden_elsewhere_python(self):
        src = ('PITCH = [145.5, 170.25, 212.0]\n\n\ndef demo():\n'
               '    return [170.25, 3, 212, 212.0]  # 145.5 Hz\n')
        orig, twin = self.project({"m.py": src}, {"secret_symbols": ["PITCH"]})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        self.assertNotIn("170.25", text)
        self.assertNotIn("212.0", text)
        self.assertNotIn("145.5", text)
        self.assertIn(", 3, 212, K_", text)                              # the integer 212 keeps its form
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.python_differ), ([], [], []))

REPRO_154 = '''import json

GAIN = 0.97


def f(x):
    cfg = json.loads('{"gain": 0.97, "limit": 145}')
    print(f"{0.97 * x:.2f} {x:>8} {x!r:>6}")
    y = x * 145.0 + 1.45e2 + 0x91
    return cfg, y, "{a: 0.97}", 145
'''


class Regressions154(SecretTestBase):
    """Agent handoff 1.54: format specs too wide, f-string code, integer marks in every form."""

    def check_repro(self, strings: str, comments: str = "scrub"):
        orig, twin = self.project({"m.py": REPRO_154}, {"secret_values": ["0.97", "145"], "strings": strings,
                                                         "comments": comments})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        for value in ("0.97", "145", "1.45e2", "0x91"):
            self.assertNotIn(value, text, (strings, value))
        if strings != "hide":
            self.assertIn(":.2f}", text)                                  # the format specs stay
            self.assertIn(":>8}", text)
            self.assertRegex(text, r'f"\{K_\d{4} \* \w+:\.2f\}')      # the field's code is hidden
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.python_differ), ([], [], []), strings)
        return orig, twin, text

    def test_repro_keep(self):
        self.check_repro("keep", "keep")

    def test_repro_scrub(self):
        self.check_repro("scrub")

    def test_repro_hide(self):
        self.check_repro("hide")

    def test_fstring_alias_is_imported_and_the_twin_runs(self):
        _, twin, text = self.check_repro("keep")
        imported = re.search(r"from doppel_secrets import ([\w, ]+)  # doppel", text).group(1).split(", ")
        for alias in set(re.findall(r"K_\d{4}", text)):
            self.assertIn(alias, imported)
        dummies = (twin / "doppel_secrets.py").read_text(encoding="utf-8")
        ns: dict = {}
        exec(compile(dummies, "doppel_secrets.py", "exec"), ns)
        self.assertTrue(all(a in ns for a in imported))

    def test_import_after_fstring_alias(self):
        orig, twin, _ = self.check_repro("scrub")
        p = self.twin_py(twin)
        p.write_text(p.read_text(encoding="utf-8") + "\n\ndef extra():\n    return 2\n", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertEqual((orig / "m.py").read_text(encoding="utf-8"),
                         REPRO_154 + "\n\ndef extra():\n    return 2\n")

    def test_integer_mark_every_form_float_mark_spares_integers(self):
        keys = sc.value_keys(["145", "3.0"])
        for text in ("145", "145.0", "0x91", "1.45e2", "3.0", "3.", "3.0f"):
            self.assertTrue(sc.key_hit(sc.num_key(text), keys), text)
        self.assertFalse(sc.key_hit(sc.num_key("3"), keys))

    def test_format_spec_grammar(self):
        def protected(s):
            return [s[a:b] for a, b in sc.format_spans(s)]
        self.assertEqual(protected('{"gain": 0.97, "limit": 145}'), [])
        self.assertEqual(protected("{a: 0.97}"), [])
        self.assertEqual(protected("{0.97 * x:.2f}"), [".2f"])
        self.assertEqual(protected("{:>8} {0:.1%} {name!r:>6} {x[0].y:,d}"), [">8", ".1%", ">6", ",d"])
        self.assertEqual(protected("%.2f %-8.3lf %5d %%"), ["%.2f", "%-8.3lf", "%5d", "%%"])

    def test_c_json_string(self):
        src = ('#include <stdio.h>\n\nint main(void) {\n'
               '    const char *cfg = "{\\"gain\\": 0.97, \\"limit\\": 145}";\n'
               '    double y = 0.97 * 145.0;\n'
               '    printf("%s %.2f {:.2f}\\n", cfg, y);\n    return 0;\n}\n')
        for strings in ("keep", "scrub"):
            orig, twin = self.project({"m.c": src}, {"secret_values": ["0.97", "145"], "strings": strings})
            text = next(twin.rglob("*.c")).read_text(encoding="utf-8")
            for value in ("0.97", "145"):
                self.assertNotIn(value, text, (strings, value))
            self.assertIn("%s %.2f {:.2f}", text)
            rep = Project(orig).check(compile_check=True, objects=True)
            self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []), strings)
            if rep.compiler:
                self.assertEqual((rep.compile_errors, rep.objects_differ), ([], []))
            shutil.rmtree(self.tmp)
            self.tmp.mkdir()

    def test_removed_site_leaves_the_dummy_file(self):
        orig, twin = self.project({"m.py": "A = 0.97\nB = 145\n"}, {"secret_values": ["0.97", "145"]})
        (orig / "m.py").write_text("A = 0.97\n", encoding="utf-8")
        Project(orig).export()
        dummies = (twin / "doppel_secrets.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^K_\d{4} =", dummies, re.M)), 1)
        self.assertEqual(len(Project(orig).secret_list()), 1)
        self.assertEqual(Project(orig).import_changes().refused, [])


class MarkingTests2(SecretTestBase):
    def test_values_in_comments_and_strings_are_aliased_in_scrub_mode(self):
        orig, twin = self.project({"m.py": PY}, {"secret_symbols": ["cutoff"], "strings": "scrub",
                                                 "comments": "scrub"})
        text = self.twin_py(twin).read_text(encoding="utf-8")
        self.assertRegex(text, r"# \w+ is K_\d{4} Hz")
        self.assertRegex(text, r'"limit K_\d{4}"')
        rep = Project(orig).check(compile_check=False)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))

    def test_suggest(self):
        cands = {(c.text, c.rule) for c in sc.suggest(PY, "m.py", "python")}
        self.assertIn(("0.973", "name suggests a tuned value"), cands)   # the stronger reason wins (0.6.3)
        self.assertIn(("3.3", "compared with a variable"), cands)
        self.assertIn(("145", "name suggests a tuned value"), cands)


class AiEditTests(SecretTestBase):
    """Spec 3.5: one test per row."""

    def setUp(self):
        super().setUp()
        self.orig, self.twin = self.project({"m.py": PY}, {"secret_symbols": ["cutoff", "GAIN"],
                                                           "secret_values": ["3.3"]})
        self.tp = self.twin_py(self.twin)
        self.text = self.tp.read_text(encoding="utf-8")
        self.k33 = re.search(r"> (K_\d{4}):", self.text).group(1)          # the alias of 3.3

    def edit(self, new: str) -> None:
        self.tp.write_text(new, encoding="utf-8")

    def orig_text(self) -> str:
        return (self.orig / "m.py").read_text(encoding="utf-8")

    def test_uses_alias_in_new_code(self):
        self.edit(self.text + f"\n\ndef extra(v):\n    return v * {self.k33}\n")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertIn("return v * 3.3", self.orig_text())

    def test_changes_a_line_keeping_the_alias(self):
        self.edit(self.text.replace(f"> {self.k33}:", f">= {self.k33}:"))
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertIn("if x >= 3.3:", self.orig_text())

    def test_replaces_alias_by_literal(self):
        self.edit(self.text.replace(f"> {self.k33}:", "> 3.5:"))
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.refused, ["m.py"])
        self.assertTrue(any("secret constant" in f and "3.5" in f for f in rep.alias_open), rep.alias_open)
        # keep the old secret
        Project(self.orig).import_changes(renames={self.k33: "@keep"})
        self.assertIn("if x > 3.3:", self.orig_text())
        self.assertIn(f"> {self.k33}:", self.tp.read_text(encoding="utf-8"))

    def test_replaces_alias_by_literal_take_new_or_new_secret(self):
        self.edit(self.text.replace(f"> {self.k33}:", "> 3.5:"))
        Project(self.orig).import_changes(accept=[self.k33])
        self.assertIn("if x > 3.5:", self.orig_text())
        self.edit(self.tp.read_text(encoding="utf-8"))
        # a second edit: replace the GAIN alias by 0.9 and keep it as a new secret
        text = self.tp.read_text(encoding="utf-8")
        k_gain = re.search(r"= (K_\d{4})  #", text).group(1)
        self.edit(text.replace(f"= {k_gain}  #", "= 0.9  #"))
        Project(self.orig).import_changes(renames={k_gain: "@secret"})
        self.assertIn("GAIN = 0.9  # doppel:secret", self.orig_text())
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertIn("0.9", cfg["secret_values"])
        Project(self.orig).export()
        self.assertNotIn("0.9", self.tp.read_text(encoding="utf-8"))

    def test_edits_the_dummy_file(self):
        dummies = self.twin / "doppel_secrets.py"
        dummies.write_text(dummies.read_text(encoding="utf-8").replace(f"{self.k33} = 1.0", f"{self.k33} = 3.5"),
                           encoding="utf-8")
        rep = Project(self.orig).import_changes()
        self.assertTrue(any(self.k33 in r and "requested" in r for r in rep.secret_requests), rep.secret_requests)
        self.assertIn("if x > 3.3:", self.orig_text())
        self.assertFalse((self.orig / "doppel_secrets.py").exists())

    def test_invents_an_alias(self):
        self.edit(self.text + "\n\ndef extra(v):\n    return v * K_0999\n")
        rep = Project(self.orig).import_changes()
        self.assertEqual(rep.refused, ["m.py"])
        self.assertTrue(any("K_0999" in f and "not in the vault" in f for f in rep.alias_open))


C_SRC = """#include <stdint.h>
#include "filter.h"

#define FILTER_GAIN 0.9731f
static const int16_t k_taps[8] = {
    12, -40, 157, 512,
    512, 157, -40, 12,
};
static const int32_t k_shift = 14;  /* doppel:secret */

int32_t filter_step(const int16_t *x)
{
    int32_t acc = 0;
    for (int i = 0; i < 8; ++i) {
        acc += (int32_t)k_taps[i] * x[i];
    }
    if (acc > 30000) {      /* clip at 30000 */
        acc = 30000;
    }
    return (int32_t)((acc >> k_shift) * FILTER_GAIN);
}
"""
C_HDR = """#ifndef FILTER_H
#define FILTER_H
#include <stdint.h>
int32_t filter_step(const int16_t *x);
#endif
"""


class CSecretTests(SecretTestBase):
    CONFIG = {"secret_symbols": ["FILTER_GAIN", "k_taps"], "secret_values": ["30000"], "comments": "scrub"}

    def test_c_marking_dummy_header_and_machine_code(self):
        orig, twin = self.project({"src/filter.c": C_SRC, "src/filter.h": C_HDR}, self.CONFIG)
        tw = next(p for p in (twin / "src").glob("*.c")).read_text(encoding="utf-8")
        for v in ("0.9731f", "157", "512", "30000", "14"):
            self.assertNotRegex(tw, r"(?<![\w.])%s(?![\w.])" % re.escape(v), v)
        self.assertIn('#include "../doppel_secrets.h" /* doppel */', tw)
        self.assertRegex(tw, r"\[8\] = K_\d{4};")                                    # table as a whole
        self.assertRegex(tw, r"/\* clip at K_\d{4} \*/")                              # comment, scrub mode
        header = (twin / "doppel_secrets.h").read_text(encoding="utf-8")
        self.assertIn("{0, 0, 0, 0, 0, 0, 0, 0}", header)
        self.assertRegex(header, r"#define K_\d{4} \(1\.0f\)")
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])
        if rep.compiler:
            self.assertEqual(rep.compile_errors, [])                                  # the dummy twin builds
            self.assertEqual(rep.unsafe_includes, [])
            self.assertEqual(rep.objects_differ, [])                                  # real values: identical
            self.assertEqual(rep.objects_compared, 1)

    def test_c_alias_replaced_by_literal_and_include_restored(self):
        orig, twin = self.project({"src/filter.c": C_SRC, "src/filter.h": C_HDR}, self.CONFIG)
        tp = next((twin / "src").glob("*.c"))
        text = tp.read_text(encoding="utf-8")
        k = re.search(r"if \(\w+ > (K_\d{4})\)", text).group(1)
        tp.write_text(text.replace(f"> {k})", f"> {k} - 1)"), encoding="utf-8")         # keeps the alias
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        back = (orig / "src" / "filter.c").read_text(encoding="utf-8")
        self.assertIn("if (acc > 30000 - 1) {", back)
        self.assertNotIn("doppel_secrets", back)
        self.assertEqual(back.replace(" - 1)", ")", 1), C_SRC)


AES = ROOT / "samples" / "aes_project"


@unittest.skipUnless((AES / "src" / "main.c").is_file(), "AES sample missing")
class AesAcceptance(SecretTestBase):
    CONFIG = {"strings": "hide", "comments": "hide", "build_names": "rename",
              "secret_symbols": ["k_rcon", "fips_key", "fips_plain", "fips_expected"],
              "secret_values": ["0x63", "0x1b"]}

    def test_aes_secrets_hidden_dummy_builds_real_code_identical(self):
        orig, twin = self.tmp / "aes", self.tmp / "aes_twin"
        shutil.copytree(AES, orig)
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps(self.CONFIG))
        Project(orig, twin).export()
        text = "\n".join(p.read_text(encoding="utf-8") for p in twin.rglob("*.c"))
        for v in ("0x63", "0x1b", "0x36", "0x69, 0xc4", "0x2b, 0x7e"):
            self.assertNotIn(v, text.lower())
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])
        if not rep.compiler:
            self.skipTest("no C compiler")
        self.assertEqual(rep.compile_errors, [])
        self.assertEqual(rep.objects_differ, [])
        self.assertEqual(rep.objects_compared, 2)


PILOT = ROOT / "pilot"


@unittest.skipUnless((PILOT / "answers" / "T1_slice.txt").is_file(), "pilot material missing")
class PilotT1WithSecrets(SecretTestBase):
    """Spec 7.2: the pilot's T1 fix, applied to a full twin with secrets on, imports cleanly and passes
    the T1 checks (self-test, CBC round trips and ciphertext identical to the `cryptography` library).
    pilot/tests/test_c.py itself needs make and a POSIX shell; the same checks are run here with gcc."""

    def test_t1_fix_imports_and_passes(self):
        try:
            from cryptography.hazmat.primitives import padding
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        except ImportError:
            self.skipTest("cryptography not installed")
        from doppelcode import headers
        gcc = headers.find_compiler(None)
        if not gcc:
            self.skipTest("no C compiler")
        import subprocess
        orig, twin = self.tmp / "aes_t1", self.tmp / "aes_t1_twin"
        shutil.copytree(PILOT / "orig" / "aes_t1", orig)
        (orig / ".cobf" / "config.json").write_text(json.dumps(AesAcceptance.CONFIG))   # a pilot vault made by cobf
        # b13: the pilot vault was made on another computer: its twin folder is this test's
        vf = orig / ".cobf" / "vault.json"
        v = json.loads(vf.read_text(encoding="utf-8"))
        v["twin"] = str(twin)
        vf.write_text(json.dumps(v), encoding="utf-8")
        Project(orig, twin).export()
        # Replace the twin's CBC decrypt with DeepSeek's answer (same aliases as the pilot vault).
        answer = (PILOT / "answers" / "T1_slice.txt").read_text(encoding="utf-8").strip() + "\n"
        name = re.match(r"\w+ (fn_\d{4})\(", answer).group(1)
        tp = twin / "src" / "mod_0001.c"
        src = tp.read_text(encoding="utf-8")
        m = re.search(r"^\w+ %s\([^;{]*\)\s*\{" % name, src, re.M)
        depth, end = 0, None
        for j in range(src.index("{", m.start()), len(src)):
            depth += src[j] == "{"
            depth -= src[j] == "}"
            if depth == 0:
                end = j + 1
                break
        tp.write_text(src[:m.start()] + answer.rstrip("\n") + src[end:], encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual((rep.refused, rep.conflicts), ([], []), rep.alias_open)
        self.assertIn("0x1b", (orig / "src" / "falcon_aes.c").read_text(encoding="utf-8"))   # real values back
        env = headers.compiler_env(gcc)
        build = self.tmp / "build"
        build.mkdir()

        def compile_run(main: Path, *args: str) -> subprocess.CompletedProcess:
            exe = build / (main.stem + ".exe")
            r = subprocess.run([gcc, "-std=c99", "-O1", "-I", str(orig / "include"), str(orig / "src" / "falcon_aes.c"),
                                str(main), "-o", str(exe)], capture_output=True, text=True, env=env)
            if r.returncode:
                self.skipTest("cannot build here: " + r.stderr[-300:])
            return subprocess.run([str(exe), *args], capture_output=True, text=True, env=env, timeout=60)

        selftest = compile_run(orig / "src" / "main.c")
        self.assertIn("ALL PASS", selftest.stdout)
        harness = build / "t.c"
        harness.write_text(r'''#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "falcon_aes.h"
int main(int c,char**v){FalconAesContext x;uint8_t k[16],iv[16],p[200],o[216],r[216];size_t n=atoi(v[1]),cl,rl;
for(int i=0;i<16;i++){k[i]=i;iv[i]=16+i;}for(size_t i=0;i<n;i++)p[i]=(uint8_t)(i*7+3);
falcon_aes_init(&x,k,iv);if(falcon_cbc_encrypt(&x,p,n,o,sizeof o,&cl))return 3;
for(size_t i=0;i<cl;i++)printf("%02x",o[i]);printf("\n");
if(falcon_cbc_decrypt(&x,o,cl,r,&rl))return 4;if(rl!=n||memcmp(r,p,n))return 5;return 0;}''')
        key, iv = bytes(range(16)), bytes(range(16, 32))
        for n in (0, 1, 15, 16, 17, 31, 32, 33, 100, 199):
            p = bytes((i * 7 + 3) & 255 for i in range(n))
            pad = padding.PKCS7(128).padder()
            enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
            want = enc.update(pad.update(p) + pad.finalize()) + enc.finalize()
            r = compile_run(harness, str(n)) if n == 0 else subprocess.run(
                [str(build / "t.exe"), str(n)], capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(r.returncode, 0, f"length {n}: exit {r.returncode}")
            self.assertEqual(r.stdout.strip(), want.hex(), f"length {n}")


@unittest.skipUnless(GENDER.is_file(), "Gender_detector not on this PC")
class GenderDetectorAcceptance(SecretTestBase):
    SYMBOLS = ["male_threshold", "female_threshold", "pre_emphasis", "lpc_order"]
    VALUES = ["140", "165", "3.0", "4.0", "3.3", "3.7", "0.015", "0.4", "0.04", "40", "0.6", "50", "0.75", "0.7",
              "1.5", "0.8", "0.97", "12"]
    MUST_SUGGEST = ["145", "170", "140", "165", "150", "180", "120", "155", "3.0", "4.0", "3.3", "3.7", "0.015",
                    "0.4", "0.04"]

    def setUp(self):
        super().setUp()
        self.src = GENDER.read_text(encoding="utf-8")          # read only - the original is never modified

    def test_suggest_finds_pitch_formant_and_gates(self):
        found = {c.text for c in sc.suggest(self.src, GENDER.name, "python")}
        for v in self.MUST_SUGGEST:
            self.assertIn(v, found, v)

    def test_twin_hides_values_parses_imports_and_checks(self):
        orig, twin = self.project({GENDER.name: self.src}, {"comments": "hide", "secret_symbols": self.SYMBOLS,
                                                             "secret_values": self.VALUES})
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])                                     # no marked value in the twin
        self.assertEqual((rep.python_checked, rep.python_differ), (1, []))   # identical after restore
        tp = self.twin_py(twin)
        text = tp.read_text(encoding="utf-8")
        for v in ("145", "170", "0.97", "0.015", "3.7"):
            self.assertNotRegex(text, r"(?<![\w.])%s(?![\d.])" % re.escape(v))
        # import the twin with its dummy values (stubbing what is not installed here)
        stubs = {}
        for name in ("sounddevice", "scipy", "scipy.signal", "scipy.linalg"):
            try:
                if name == "sounddevice":                 # always stubbed: no audio device, no PortAudio
                    raise ImportError(name)
                importlib.import_module(name)
            except (ImportError, OSError):                # sounddevice raises OSError without PortAudio
                mod = types.ModuleType(name)
                mod.__path__ = []

                def attr(name, _m=mod):
                    if name.startswith("__"):
                        raise AttributeError(name)
                    return lambda *a, **k: None
                mod.__getattr__ = attr
                stubs[name] = sys.modules[name] = mod
        sys.path.insert(0, str(twin))
        try:
            spec = importlib.util.spec_from_file_location("gd_twin", tp)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertTrue(any(isinstance(v, type) for v in vars(module).values()))
        finally:
            sys.path.remove(str(twin))
            sys.modules.pop("doppel_secrets", None)
            for name in stubs:
                sys.modules.pop(name, None)

        # A hand edit: a log line inside detect_gender_from_features, using K_ aliases.
        vault = json.loads((orig / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        fn = vault["words"]["detect_gender_from_features"]
        lines = text.splitlines(keepends=True)
        start = next(i for i, l in enumerate(lines) if f"def {fn}(" in l)
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("    def "))
        body = "".join(lines[start:end])
        ks = list(dict.fromkeys(re.findall(r"K_\d{4}", body)))[:2]
        insert = start + 2                                                    # after the def and docstring
        lines.insert(insert, f'        print("gate", {ks[0]}, {ks[1]})\n')
        tp.write_text("".join(lines), encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [], rep.alias_open)
        back = (orig / GENDER.name).read_text(encoding="utf-8")
        want = f'        print("gate", {vault["secrets"][ks[0]]["literal"]}, {vault["secrets"][ks[1]]["literal"]})'
        self.assertIn(want, back)
        self.assertNotIn("K_", back)
        self.assertNotIn("doppel_secrets", back)
        self.assertEqual(back.replace(want + "\n", ""), self.src)


if __name__ == "__main__":
    unittest.main()
