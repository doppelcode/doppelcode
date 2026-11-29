"""Pilot round 2 findings (pilot/round2/Pilot_Round2_Results_v1.0.md, section 5)."""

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

from doppelcode.config import load_config  # noqa: E402
from doppelcode.project import Project, python_dict_keys, python_library_keys  # noqa: E402

FEATURES = '''def extract(frame):
    """Feature extraction."""
    pitch = frame[0] * 2
    out = {'pitch': pitch, 'f1': frame[1], 'f2_f1_ratio': frame[2] / frame[1],
           'spectral_centroid': sum(frame), 'energy': max(frame)}
    return out


def classify(features):
    if 'energy' in features and features.get('energy') > 3:
        return features['spectral_centroid'] + features['pitch']
    return 0
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_round2_"))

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


class StringsDefaultTests(Base):
    """R2.3: user-facing strings gave the purpose away; hide them when the project is protected."""

    def cfg(self, data: dict) -> dict:
        (self.tmp / ".doppel").mkdir(exist_ok=True)
        (self.tmp / ".doppel" / "config.json").write_text(json.dumps(data))
        return load_config(self.tmp)

    def test_default(self):
        self.assertEqual(self.cfg({})["strings"], "scrub")
        for key, value in (("core_functions", ["m.py::f"]), ("core_modules", ["dsp/"]),
                           ("secret_symbols", ["GAIN"]), ("secret_values", ["0.97"])):
            cfg = self.cfg({key: value})
            self.assertEqual((cfg["strings"], cfg.get("strings_by_default")), ("hide", True), key)
        self.assertEqual(self.cfg({"secret_values": ["0.97"], "strings": "scrub"})["strings"], "scrub")
        self.assertEqual(self.cfg({"secret_values": ["0.97"], "strings": "keep"})["strings"], "keep")

    def test_banner_hidden_in_a_protected_twin(self):
        src = 'GAIN = 0.97\n\n\ndef welcome():\n    print("ACCURATE REAL-TIME GENDER VOICE DETECTOR")\n'
        orig, twin = self.project({"m.py": src}, {"secret_symbols": ["GAIN"]})
        text = next(p for p in twin.glob("*.py") if p.name != "doppel_secrets.py").read_text(encoding="utf-8")
        self.assertNotIn("GENDER", text)
        self.assertRegex(text, r'print\("str_\d{4}"\)')
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))


    def test_library_mode_strings_stay_so_the_twin_runs(self):
        src = ('import warnings\n\nwarnings.filterwarnings("ignore")\nGAIN = 0.97\n\n\n'
               'def label(x):\n    return describe("very secret label text")\n\n\n'
               'def describe(s):\n    return s.encode("utf-8")\n')
        orig, twin = self.project({"m.py": src}, {"secret_symbols": ["GAIN"]})
        text = next(p for p in twin.glob("*.py") if p.name != "doppel_secrets.py").read_text(encoding="utf-8")
        self.assertIn('filterwarnings("ignore")', text)
        self.assertIn('.encode("utf-8")', text)
        self.assertNotIn("secret label", text)                         # argument of a project function
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))


class DictKeyTests(Base):
    """R2.4: dict keys are one class - all aliased or none."""

    def test_keys_found(self):
        self.assertEqual(python_dict_keys(FEATURES),
                         {"pitch", "f1", "f2_f1_ratio", "spectral_centroid", "energy"})
        self.assertEqual(python_dict_keys("x = d['Content-Type'] + d['a b'] + d[0]\n"), set())

    def test_all_keys_aliased_and_restored(self):
        for strings in ("scrub", "hide"):
            orig, twin = self.project({"m.py": FEATURES}, {"strings": strings})
            text = next(twin.glob("*.py")).read_text(encoding="utf-8")
            for key in ("'pitch'", "'f1'", "'f2_f1_ratio'", "'spectral_centroid'", "'energy'"):
                self.assertNotIn(key, text, (strings, key))
            self.assertEqual(len(set(re.findall(r"'(w_\d{4}|v_\d{4})'", text))), 5, text)
            ns: dict = {}
            exec(compile(text, "twin.py", "exec"), ns)                  # the twin still works
            funcs = [v for k, v in ns.items() if k.startswith("fn_")]
            self.assertEqual(len(funcs), 2)
            rep = Project(orig).check(compile_check=True)
            self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []), strings)
            p = next(twin.glob("*.py"))
            p.write_text(p.read_text(encoding="utf-8") + "\n\ndef extra():\n    return 1\n", encoding="utf-8")
            self.assertEqual(Project(orig).import_changes().refused, [])
            self.assertEqual((orig / "m.py").read_text(encoding="utf-8"),
                             FEATURES + "\n\ndef extra():\n    return 1\n")
            shutil.rmtree(self.tmp)
            self.tmp.mkdir()

    def test_library_name_is_no_reason_to_keep_a_key(self):
        """Round 5: 'f2' is a public name in numpy, yet features['f2'] is the project's own dict."""
        src = ('import os\n\n\ndef feats(a, b):\n    d = {}\n    d["f2"] = a\n    d["pitch"] = b\n'
               '    return d\n\n\ndef show(d):\n'
               '    return f"{d[\'f2\']:.0f} {d[\'pitch\']}", os.environ.get("HOME")\n')
        from unittest import mock
        with mock.patch("doppelcode.pyharvest.harvest", return_value=({"f2", "pitch", "environ", "get"}, set())):
            orig, twin = self.project({"m.py": src}, {"strings": "hide"})
        text = next(twin.glob("*.py")).read_text(encoding="utf-8")
        self.assertNotIn("f2", text)
        self.assertNotIn("pitch", text)
        self.assertIn("environ.get(", text)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))

    def test_library_dict_keys(self):
        src = ('import os\nimport requests\n\nx = os.environ["PATH"]\ny = os.environ.get("HOME")\n'
               'requests.post("u", json={"user": 1})\nz = mine["f2"]\n')
        self.assertEqual(python_library_keys(src, {"os", "requests"}), {"PATH", "HOME", "user"})

    def test_keep_mode_keeps_keys(self):
        _, twin = self.project({"m.py": FEATURES}, {"strings": "keep"})
        self.assertIn("'spectral_centroid'", next(twin.glob("*.py")).read_text(encoding="utf-8"))


class LeakScanTests(Base):
    def test_user_name_only_as_path_segment_mail_or_handle(self):
        from unittest import mock
        src = ('def run():\n    """rooted tree; the root of it."""\n    return 1\n\n\n'
               'def where():\n    return "/home/root/x", "root@example.com"\n')
        with mock.patch("doppelcode.project.getpass.getuser", return_value="root"):
            orig, _ = self.project({"m.py": src}, {"strings": "keep", "comments": "keep"})
            leaks = Project(orig).check(compile_check=False).leaks
        self.assertEqual([l.split(":")[1] for l in leaks if "user name" in l], ["7"])

    def test_prose_spelling_a_name_is_a_hint(self):
        src = ('def detect_symbol(x):\n    # we detect symbol edges here\n    return x\n')
        orig, _ = self.project({"m.py": src}, {"comments": "scrub"})
        rep = Project(orig).check(compile_check=False)
        self.assertTrue(any("'detect symbol' spells out the name detect_symbol" in h for h in rep.hints), rep.hints)
        self.assertEqual(rep.leaks, [])
        self.assertTrue(rep.ok)                                         # a hint is not a failure


class ImportReportTests(Base):
    SRC = ('def extract(samples):\n    features = [s * 2 for s in samples]\n    return features\n')

    def test_new_function_reusing_an_alias_warns_and_keywords_are_not_new_names(self):
        orig, twin = self.project({"m.py": self.SRC}, {})
        p = next(twin.glob("*.py"))
        text = p.read_text(encoding="utf-8")
        vault = json.loads((orig / ".doppel" / "vault.json").read_text(encoding="utf-8"))
        feat = vault["words"]["features"]
        p.write_text(text + f"\n\ndef analyze_file(chunk):\n    {feat} = len(chunk)\n"
                            f"    for c in chunk:\n        if c is None:\n            continue\n"
                            f"    return getattr(chunk, 'x', {feat})\n", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertTrue(any(f"analyze_file uses {feat}" in w and "'features'" in w for w in rep.alias_warnings),
                        rep.alias_warnings)
        self.assertEqual(rep.new_identifiers, {"analyze_file", "chunk", "c"})


class CommentKeepTests(Base):
    """Pilot round 3: DeepSeek returned whole functions without their // cmt_ placeholders."""

    def test_unit(self):
        from doppelcode import commentkeep
        old = ("int f(int a)\n{\n    // cmt_0001\n    int b = a + 1;\n    b++; // cmt_0002\n"
               "    // cmt_0003\n    free(p);\n    return b;\n}\n")
        new = "int f(int a)\n{\n  int b = a + 1;\n  b++;\n  return b;\n}\n"      # re-indented, comments dropped
        out, n = commentkeep.keep(old, new)
        self.assertEqual(n, 2)
        self.assertIn("    // cmt_0001\n  int b = a + 1;", out)
        self.assertIn("  b++; // cmt_0002", out)
        self.assertNotIn("cmt_0003", out)                       # it went with the deleted free(p)
        self.assertEqual(commentkeep.keep(old, old), (old, 0))
        moved = old.replace("    // cmt_0001\n", "").replace("return b;", "return b; // cmt_0001")
        self.assertEqual(commentkeep.keep(old, moved)[0].count("cmt_0001"), 1)   # never doubled

    def test_import_keeps_the_original_comments(self):
        src = ('#include <stdio.h>\n\n// Sum of the block\nint total(const int *v, int n)\n{\n'
               '    // start at zero\n    int s = 0;\n    for (int i = 0; i < n; i++) s += v[i]; // accumulate\n'
               '    return s;\n}\n')
        orig, twin = self.project({"m.c": src}, {"comments": "hide"})
        p = next(twin.glob("*.c"))
        text = p.read_text(encoding="utf-8")
        body = re.sub(r"[ \t]*//[ \t]*cmt_\d{4}[ \t]*", "", text.split("{", 1)[1])
        p.write_text(text.split("{", 1)[0] + "{" + body.replace("return", "if (n < 0) return -1;\n    return"),
                     encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertTrue(rep.comments_kept, rep.comments_kept)
        out = (orig / "m.c").read_text(encoding="utf-8")
        for c in ("// start at zero", "// accumulate", "if (n < 0) return -1;", "// Sum of the block"):
            self.assertIn(c, out)


class Round4LeakTests(Base):
    """Pilot round 4: secrets used only inside withheld bodies were still listed in doppel_secrets.*, and short
    labels such as "F1" stayed in hidden strings."""

    SRC = ('GAIN = 0.97\nLIMIT = 145\n\n\ndef core(x):\n    return x * 3.3 + 0.015\n\n\n'
           'def shown(x):\n    print(f", F1: {x:.0f}Hz")\n    return x * GAIN\n')

    def test_dummy_file_lists_only_aliases_the_twin_uses(self):
        orig, twin = self.project({"m.py": self.SRC}, {"secret_symbols": ["GAIN", "LIMIT"],
                                                        "secret_values": ["3.3", "0.015"],
                                                        "core_functions": ["m.py::core"]})
        text = next(p for p in twin.glob("*.py") if p.name != "doppel_secrets.py").read_text(encoding="utf-8")
        dummies = (twin / "doppel_secrets.py").read_text(encoding="utf-8")
        in_code = set(re.findall(r"K_\d{4}", text.split("# doppel\n", 1)[1]))
        self.assertEqual(set(re.findall(r"^(K_\d{4}) =", dummies, re.M)), in_code)
        self.assertEqual(len(in_code), 2)                               # GAIN and LIMIT; 3.3 / 0.015 are in core()
        self.assertNotIn("F1", text)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.python_differ), ([], [], []))
        p = next(p for p in twin.glob("*.py") if p.name != "doppel_secrets.py")
        p.write_text(p.read_text(encoding="utf-8") + "\n\ndef extra():\n    return 1\n", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual((rep.refused, rep.secret_requests), ([], []))   # the shorter dummy file is not an AI edit
        self.assertEqual((orig / "m.py").read_text(encoding="utf-8"), self.SRC + "\n\ndef extra():\n    return 1\n")


class SuggestTests(Base):
    def test_hex_small_tables_functions_and_noise(self):
        from doppelcode import secretconst as sc
        src = ('static const int seq[] = {10, 5, 3, 1};\nstatic const int idx[] = {0, 1, 2, 3};\n'
               'static const unsigned char rc[] = {0x01, 0x1b, 0x36, 0x6c, 0xd8, 0xab, 0x4d, 0x9a};\n'
               'int f(int v) {\n    for (int i = 0; i < 16; i++) v ^= 0x1b;\n'
               '    return (v & 0xFF) | 0x80 | (v > 300);\n}\n')
        cands = {(c.text, c.rule) for c in sc.suggest(src, "m.c", "c")}
        self.assertIn(("table of 4 numbers", "small table"), cands)           # {10, 5, 3, 1}
        self.assertNotIn(("table of 4 numbers", "small table") , {(c.text, c.rule) for c in sc.suggest(
            "static const int idx[] = {0, 1, 2, 3};\n", "m.c", "c")})
        self.assertIn(("0x1b", "hex constant"), cands)
        self.assertNotIn(("0xFF", "hex constant"), cands)
        self.assertNotIn(("0x80", "hex constant"), cands)
        self.assertNotIn(("16", "compared with a variable"), cands)
        self.assertIn(("300", "compared with a variable"), cands)
        self.assertFalse(any(c.rule == "hex constant" and c.line == 3 for c in sc.suggest(src, "m.c", "c")))
        orig, _ = self.project({"m.c": src}, {})
        by_text = {c.text: c.function for c, _ in Project(orig).secret_candidates()}
        self.assertEqual((by_text["0x1b"], by_text["300"]), ("f", "f"))


if __name__ == "__main__":
    unittest.main()
