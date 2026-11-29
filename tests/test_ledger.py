"""Exposure ledger, report and budgets (spec Secret_Constants_and_Exposure_Ledger_Spec_v1.0, Part B)."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import ledger  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

SAMPLES = ROOT / "samples"


class FunctionTests(unittest.TestCase):
    def test_functions_per_language(self):
        cases = {
            ("aes_project/src/falcon_aes.c", "c"): 13,
            ("aes_project/src/main.c", "c"): 4,
            ("cpp_project/src/falcon_radio.cpp", "cpp"): 6,
            ("java_project/src/FalconRadio.java", "java"): 5,
            ("js_project/falconRadio.js", "javascript"): 5,
            ("python_project/falcon_link/codec.py", "python"): 6,
        }
        for (rel, lang), n in cases.items():
            fs = ledger.functions((SAMPLES / rel).read_text(encoding="utf-8"), lang)
            self.assertEqual(len(fs), n, (rel, [f.symbol for f in fs]))
        cpp = [f.symbol for f in ledger.functions((SAMPLES / "cpp_project/src/falcon_radio.cpp")
                                                  .read_text(encoding="utf-8"), "cpp")]
        self.assertIn("falcon.FalconRadio.sendFrame", cpp)
        self.assertNotIn("falcon.callsign_", cpp)                     # constructor initializer list

    def test_hash_ignores_whitespace(self):
        self.assertEqual(ledger.body_hash("int f() {\n  return 1;\n}"), ledger.body_hash("int f() { return 1; }"))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_ledger_"))
        self.orig = self.tmp / "aes"
        shutil.copytree(SAMPLES / "aes_project", self.orig)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def events(self) -> list[dict]:
        return ledger.read(self.orig / ".doppel")

    def bodies(self) -> list[dict]:
        return [e for e in self.events() if e.get("kind") == "body"]

    def test_export_logs_once_then_changes_and_resends(self):
        twin = self.tmp / "twin"
        rep = Project(self.orig, twin).export()
        self.assertEqual(rep.bodies_logged, 17)
        self.assertEqual(Project(self.orig).export().bodies_logged, 0)          # refresh: no duplicates
        self.assertEqual(len(self.bodies()), 17)
        src = self.orig / "src" / "main.c"
        src.write_text(src.read_text(encoding="utf-8").replace('printf("\\n");', 'printf("\\n\\n");'),
                       encoding="utf-8")
        rep = Project(self.orig).export()
        self.assertEqual(rep.bodies_logged, 1)                                   # only print_hex changed
        last = self.bodies()[-1]
        self.assertEqual((last["symbol"], last.get("repeat")), ("print_hex", None))
        # A new twin folder: unchanged bodies are sent again, flagged as repeats.
        rep = Project(self.orig, self.tmp / "twin2").export(force=True)
        self.assertEqual(rep.bodies_logged, 17)
        self.assertTrue(all(e.get("repeat") for e in self.bodies()[-17:]))
        sessions = {e["session"] for e in self.bodies()}
        self.assertEqual(len(sessions), 3)

    def test_secrets_logged_once(self):
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"secret_symbols": ["k_rcon"],
                                                                     "secret_values": ["0x63"]}))
        Project(self.orig, self.tmp / "twin").export()
        Project(self.orig).export()
        secrets = [e for e in self.events() if e.get("kind") == "secret"]
        self.assertEqual(len(secrets), 3)                # Rcon, 0x63, and Rcon's 0x1b in xtime
        self.assertTrue(all(e["symbol"].startswith("K_") for e in secrets))

    def test_report(self):
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"secret_symbols": ["k_rcon"]}))
        (self.orig / "tools").mkdir()
        (self.orig / "tools" / "gen.c").write_text("int helper(void)\n{\n    return 3;\n}\n", encoding="utf-8")
        Project(self.orig, self.tmp / "twin").export()
        rows = {r["folder"]: r for r in Project(self.orig).exposure_report()}
        self.assertEqual((rows["src/"]["functions"], rows["src/"]["sent"], rows["src/"]["share"]), (17, 17, 1.0))
        self.assertEqual(rows["src/"]["secrets"], 2)              # Rcon, and its 0x1b in xtime
        self.assertEqual(rows["tools/"]["functions"], 1)
        fn = Project(self.orig).exposure_report(by="function")
        self.assertTrue(all(r["sends"] == 1 and r["first"] for r in fn))
        self.assertEqual(Project(self.orig).exposure_report(since="2999-01-01")[0]["sent"], 0)

    def test_budget_stops_export_and_override_is_logged(self):
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"exposure_budget": {"src/": 0.3}}))
        with self.assertRaises(DoppelError) as ctx:
            Project(self.orig, self.tmp / "twin").export()
        self.assertIn("src/", str(ctx.exception))
        self.assertFalse((self.tmp / "twin").exists())                          # nothing written
        self.assertEqual(self.events(), [])
        rep = Project(self.orig, self.tmp / "twin").export(allow_over_budget=True)
        self.assertEqual(len(rep.over_budget), 1)
        self.assertTrue(any(e["event"] == "override" and e["folder"].startswith("src/") for e in self.events()))

    def test_msgobf_message_with_a_whole_body(self):
        Project(self.orig, self.tmp / "twin").export()
        body = (self.orig / "src" / "falcon_aes.c").read_text(encoding="utf-8")
        start = body.index("static uint8_t gf_mul")
        end = body.index("\n}\n", start) + 3
        message = "Why is this slow?\n\n" + body[start:end].replace("    ", "\t")    # whitespace differs
        self.assertEqual(ledger.record_message(self.orig, message, "c"), 1)
        last = self.events()[-1]
        self.assertEqual((last["event"], last["symbol"], last["file"]), ("msgobf", "gf_mul", "src/falcon_aes.c"))
        self.assertEqual(ledger.record_message(self.orig, "no code here", "c"), 0)


if __name__ == "__main__":
    unittest.main()
