"""DoppelCode (then cobf) 0.6.2 review items (task 1.55): small secret-table entries in text, dict keys, the strings: scrub
warning. Acceptance runs on copies of the pilot projects when DOPPEL_AUDIO_SAMPLE (the AudioSequence folder)
and DOPPEL_GENDER_SAMPLE (simple_gender_detector.py) are set; skipped otherwise."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode.project import Project, python_dict_keys, python_library_keys  # noqa: E402

AUDIO = Path(os.environ.get("DOPPEL_AUDIO_SAMPLE") or "-")
GENDER = Path(os.environ.get("DOPPEL_GENDER_SAMPLE") or "-")

C_SRC = r'''#include <stdio.h>

const double frequencies[] = {150.0, 175.0, 225.0, 275.0, 400.0};
const int target_sequence[] = {4, 3, 2, 1};

void play(int i)
{
    printf("%.0f Hz\n", frequencies[target_sequence[i]]);
}

void generate(void)
{
    /* Symbol 4: 400 Hz */
    double f = 400.0;
    printf("Symbol 4 then Symbol 3: %f\n", f);
}

void unrelated(void)
{
    printf("Step 3 of 4\n");
}
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_062_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str] | None, config: dict, copy_from: Path | None = None,
                ignore=None) -> tuple[Path, Path]:
        orig, twin = self.tmp / "p", self.tmp / "p_twin"
        if copy_from is not None:
            if copy_from.is_dir():
                shutil.copytree(copy_from, orig, ignore=ignore)
            else:
                orig.mkdir()
                shutil.copy(copy_from, orig / copy_from.name)
        for rel, text in (files or {}).items():
            (orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        return orig, twin


class SmallTableEntryTests(Base):
    """Item 1: small integers of a secret table are hidden in the text of functions that use the table."""

    def test_hidden_only_where_the_table_is_used(self):
        orig, twin = self.project({"main.c": C_SRC}, {"secret_symbols": ["frequencies", "target_sequence"],
                                                     "strings": "scrub", "comments": "scrub"})
        text = (twin / next(p.name for p in twin.glob("*.c"))).read_text(encoding="utf-8")
        self.assertNotRegex(text, r"Symbol [34]")                         # generate() uses 400.0 of the table
        self.assertIn("Step 3 of 4", text)                                # unrelated(): the COMMON rule stays
        self.assertRegex(text, r'printf\("%\.0f Hz\\n"')                  # format specs untouched
        self.assertNotIn("400", text)                                     # a table value: hidden everywhere
        rep = Project(orig).check(compile_check=False)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))

    def test_keep_mode_leaves_text(self):
        _, twin = self.project({"main.c": C_SRC}, {"secret_symbols": ["frequencies", "target_sequence"],
                                                  "strings": "keep", "comments": "keep"})
        text = (twin / next(p.name for p in twin.glob("*.c"))).read_text(encoding="utf-8")
        self.assertIn("Symbol 4 then Symbol 3", text)

    @unittest.skipUnless(AUDIO.is_dir(), "set DOPPEL_AUDIO_SAMPLE to the AudioSequence folder")
    def test_audiosequence_round2_condition_b(self):
        import shutil as sh
        orig, twin = self.project(None, {
            "comments": "hide", "strings": "scrub",
            "secret_symbols": ["frequencies", "target_sequence"], "secret_values": ["0.2f", "0.05f", "0.0001f"],
            "core_functions": ["main.c::goertzel_detect", "main.c::detect_symbol"]}, copy_from=AUDIO,
            ignore=sh.ignore_patterns("bin", ".settings", ".vscode", "*.exe", ".svn", ".git", ".doppel"))
        text = (twin / next(p.name for p in twin.glob("*.c"))).read_bytes().decode("utf-8", "replace")
        for s in ("Symbol 10", "Symbol 5", "Symbol 3"):
            self.assertNotIn(s, text)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.compile_errors), ([], [], []))


class DictKeyTests(Base):
    """Item 2: every key of the project's dicts gets an alias; a library dict's keys stay as they are."""

    SRC = ('import sounddevice as sd\n\n\ndef feats(x):\n    return {"f1": x, "f2": x, "energy": x, "zcr": x}\n\n\n'
           'def devices():\n    devs = sd.query_devices()\n'
           '    return [i for i, d in enumerate(devs) if d["max_input_channels"] > 0]\n\n\n'
           'def show(f):\n    return f["f1"] + f["f2"] + f.get("energy") + f["zcr"]\n')

    def test_library_values_followed_through_names(self):
        self.assertEqual(python_library_keys(self.SRC, {"sd"}), {"max_input_channels"})
        self.assertEqual(python_dict_keys(self.SRC), {"f1", "f2", "energy", "zcr", "max_input_channels"})

    def test_feature_keys_aliased_library_key_kept(self):
        for strings in ("scrub", "hide"):
            orig, twin = self.project({"m.py": self.SRC}, {"strings": strings})
            text = next(twin.glob("*.py")).read_text(encoding="utf-8")
            for key in ("f1", "f2", "energy", "zcr"):
                self.assertNotIn(f'"{key}"', text, (strings, key))
            self.assertIn('d["max_input_channels"]', text, strings)
            rep = Project(orig).check(compile_check=True)
            self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []), strings)
            shutil.rmtree(self.tmp)
            self.tmp.mkdir()

    @unittest.skipUnless(GENDER.is_file(), "set DOPPEL_GENDER_SAMPLE to simple_gender_detector.py")
    def test_gender_b_twin_has_no_readable_feature_key(self):
        for strings in ("scrub", "hide"):
            orig, twin = self.project(None, {
                "comments": "hide", "strings": strings,
                "secret_symbols": ["male_threshold", "female_threshold", "pre_emphasis", "lpc_order"],
                "core_functions": [f"{GENDER.name}::AccurateRealTimeGenderDetector.extract_multiple_features",
                                   f"{GENDER.name}::AccurateRealTimeGenderDetector.detect_gender_from_features"]},
                copy_from=GENDER)
            text = next(p for p in twin.glob("*.py") if p.name != "doppel_secrets.py").read_text(encoding="utf-8")
            readable = {k for k in python_dict_keys(text) if not re.fullmatch(r"[A-Za-z]+_\d{4}", k)}
            self.assertEqual(readable, {"max_input_channels"}, strings)
            rep = Project(orig).check(compile_check=True)
            self.assertEqual((rep.roundtrip_failures, rep.leaks, rep.python_differ), ([], [], []), strings)
            shutil.rmtree(self.tmp)
            self.tmp.mkdir()


class ScrubWarningTests(Base):
    """Item 3: check warns once when protected code keeps user-facing strings (strings: scrub)."""

    SRC = ('GAIN = 0.97\n\n\ndef banner():\n    print("ACCURATE REAL-TIME GENDER VOICE DETECTOR")\n'
           '    print("ok")\n    return GAIN\n')

    def warnings(self, config: dict) -> list[str]:
        orig, _ = self.project({"m.py": self.SRC}, config)
        out = Project(orig).check(compile_check=False).warnings
        shutil.rmtree(self.tmp)
        self.tmp.mkdir()
        return out

    def test_warning(self):
        w = self.warnings({"secret_symbols": ["GAIN"], "strings": "scrub"})
        self.assertEqual(len(w), 1)
        self.assertIn("ACCURATE REAL-TIME GENDER VOICE DETECTOR", w[0])
        self.assertIn('"strings": "hide"', w[0])
        self.assertEqual(len(self.warnings({"core_functions": ["m.py::banner"], "strings": "scrub"})), 1)
        self.assertEqual(self.warnings({"secret_symbols": ["GAIN"]}), [])          # hide by default
        self.assertEqual(self.warnings({"secret_symbols": ["GAIN"], "strings": "hide"}), [])
        self.assertEqual(self.warnings({"strings": "scrub"}), [])                  # nothing protected


if __name__ == "__main__":
    unittest.main()
