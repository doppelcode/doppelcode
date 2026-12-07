"""Withheld functions: the AI sees the signature, the body stays in the vault (core_functions /
core_modules, chosen in the desktop app's outline)."""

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

from doppelcode import ledger, withhold  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

SAMPLES = ROOT / "samples"

PY = '''import math


class Detector:
    """Classifies frames."""

    def __init__(self, limit):
        self.limit = limit

    def classify(self, value):
        """The real know-how."""
        score = math.sqrt(value) * 1.7  # tuned
        return "HIGH" if score > self.limit else "LOW"  # final rule

    def report(self, value):
        return f"{value}: {self.classify(value)}"


def helper(x):
    return Detector(3).report(x)
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_withhold_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str] | Path, config: dict) -> tuple[Path, Path]:
        orig, twin = self.tmp / "p", self.tmp / "p_twin"
        if isinstance(files, Path):
            shutil.copytree(files, orig)
        else:
            for rel, text in files.items():
                (orig / rel).parent.mkdir(parents=True, exist_ok=True)
                (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        return orig, twin


class SelectionTests(unittest.TestCase):
    def test_chosen(self):
        cfg = {"core_functions": ["a.py::Detector", "src/f.c::gf_mul"], "core_modules": ["dsp/"]}
        self.assertTrue(withhold.chosen("a.py", "Detector.classify", cfg))      # a class withholds its methods
        self.assertFalse(withhold.chosen("a.py", "helper", cfg))
        self.assertTrue(withhold.chosen("src/f.c", "gf_mul", cfg))
        self.assertFalse(withhold.chosen("src/f.c", "gf_mul_fast", cfg))
        self.assertTrue(withhold.chosen("dsp/x/filter.c", "anything", cfg))
        self.assertFalse(withhold.chosen("dspx.c", "anything", cfg))


class PythonWithholdTests(Base):
    CONFIG = {"core_functions": ["m.py::Detector.classify"]}

    def twin_file(self, twin: Path) -> Path:
        return next(p for p in twin.glob("*.py"))

    def test_twin_has_signature_only_and_checks(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        text = self.twin_file(twin).read_text(encoding="utf-8")
        for secret in ("sqrt", "1.7", "real know-how", "final rule", "HIGH"):
            self.assertNotIn(secret, text, secret)
        self.assertRegex(text, r'def fn_\d{4}\(self, v_\d{4}\):\n        raise NotImplementedError\('
                               r'"doppel: body withheld \(B_0001\)"\)\n')
        self.assertIn("body withheld", (twin / "AGENTS.md").read_text(encoding="utf-8"))
        # the agent answers in the request's language (the extension adds a line to the request
        # only while the twin's notes lack this sentence)
        for name in ("AGENTS.md", "CLAUDE.md"):
            notes = (twin / name).read_text(encoding="utf-8")
            self.assertIn("Answer in the language of the request", notes)
            # a fixed line for a change inside a withheld function; no remarks on names
            self.assertIn("CHANGE REQUEST B_NNNN: <what to change>", notes)
            self.assertIn("Never comment on identifier names being placeholders, renamed or meaningless", notes)
        rep = Project(orig).check(compile_check=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual(rep.leaks, [])
        self.assertEqual((rep.python_checked, rep.python_differ), (1, []))

    def test_unrelated_ai_edit_merges_with_the_real_body(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        tp = self.twin_file(twin)
        tp.write_text(tp.read_text(encoding="utf-8") + "\n\ndef extra():\n    return 1\n", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, [])
        self.assertEqual((orig / "m.py").read_text(encoding="utf-8"), PY + "\n\ndef extra():\n    return 1\n")

    def test_ai_edit_of_a_withheld_body_is_held_back(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        tp = self.twin_file(twin)
        text = tp.read_text(encoding="utf-8")
        tp.write_text(text.replace('raise NotImplementedError("doppel: body withheld (B_0001)")', "return 'LOW'"),
                      encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.refused, ["m.py"])
        self.assertTrue(any("B_0001" in f and "Detector.classify" in f for f in rep.alias_open), rep.alias_open)
        self.assertEqual((orig / "m.py").read_text(encoding="utf-8"), PY)
        rep = Project(orig).import_changes(accept=["B_0001"])
        self.assertEqual(rep.refused, [])
        self.assertIn("return 'LOW'", (orig / "m.py").read_text(encoding="utf-8"))

    def test_withheld_bodies_logged_as_declarations(self):
        orig, _ = self.project({"m.py": PY}, self.CONFIG)
        events = ledger.read(orig / ".doppel")
        kinds = {(e["symbol"], e["kind"]) for e in events if e.get("file") == "m.py"}
        self.assertIn(("Detector.classify", "declaration"), kinds)
        self.assertNotIn(("Detector.classify", "body"), kinds)
        rows = {r["function"]: r for r in Project(orig).exposure_report(by="function")}
        self.assertEqual(rows["Detector.classify"]["sends"], 0)
        self.assertTrue(rows["Detector.classify"]["withheld"])
        folder = Project(orig).exposure_report()[0]
        self.assertEqual((folder["functions"], folder["sent"], folder["withheld"]), (4, 3, 1))

    def test_release_for_one_session(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        p = Project(orig)
        self.assertEqual([r["id"] for r in p.withheld_list()], ["B_0001"])
        p.release_withheld(["B_0001"], "task 3: widen the range")
        self.assertTrue(Project(orig).withheld_list()[0]["released"])
        with self.assertRaises(DoppelError):
            Project(orig).release_withheld(["B_0099"])
        rep = Project(orig).export()
        self.assertEqual(rep.released, ["m.py::Detector.classify"])
        tp = self.twin_file(twin)
        text = tp.read_text(encoding="utf-8")
        self.assertNotIn("body withheld", text)
        self.assertIn("1.7", text)                                        # the real body, this session
        tp.write_text(text.replace("1.7", "1.9"), encoding="utf-8")        # the AI's core edit
        self.assertEqual(Project(orig).import_changes().refused, [])
        self.assertIn("1.9", (orig / "m.py").read_text(encoding="utf-8"))
        Project(orig).export()                                             # next session: withheld again
        self.assertIn("body withheld (B_0001)", tp.read_text(encoding="utf-8"))
        events = ledger.read(orig / ".doppel")
        rel = [e for e in events if e.get("kind") == "release"]
        self.assertEqual((rel[0]["id"], rel[0]["reason"]), ("B_0001", "task 3: widen the range"))
        sent = [e for e in events if e.get("kind") == "body" and e.get("symbol") == "Detector.classify"]
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0]["released"])
        row = {r["function"]: r for r in Project(orig).exposure_report(by="function")}["Detector.classify"]
        self.assertEqual((row["sends"], row["withheld"]), (1, True))

    def test_purpose_line_in_agent_notes(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        self.assertNotIn("owner's words", (twin / "AGENTS.md").read_text(encoding="utf-8"))   # opt-in
        p = Project(orig)
        self.assertEqual(p.set_withheld_purpose("B_0001", "  returns HIGH or LOW for one Detector value "),
                         "m.py::Detector.classify")
        self.assertEqual(Project(orig).withheld_list()[0]["purpose"], "returns HIGH or LOW for one Detector value")
        with self.assertRaises(DoppelError):
            p.set_withheld_purpose("B_0099", "x")
        Project(orig).export()
        notes = (twin / "AGENTS.md").read_text(encoding="utf-8")
        line = next(l for l in notes.splitlines() if l.startswith("- `B_0001`: "))
        self.assertRegex(line, r"returns HIGH or LOW for one T_\d{4} v_\d{4}$")   # names translated
        Project(orig).set_withheld_purpose("B_0001", "")
        Project(orig).export()
        self.assertNotIn("B_0001`:", (twin / "AGENTS.md").read_text(encoding="utf-8"))

    def test_stub_edit_message(self):
        orig, twin = self.project({"m.py": PY}, self.CONFIG)
        tp = self.twin_file(twin)
        tp.write_text(tp.read_text(encoding="utf-8").replace(
            'raise NotImplementedError("doppel: body withheld (B_0001)")', "return 0"), encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertTrue(any("edit to withheld function B_0001" in f and "apply it on the original" in f
                            for f in rep.alias_open), rep.alias_open)

    def test_outline(self):
        orig, _ = self.project({"m.py": PY}, self.CONFIG)
        items = {i["symbol"]: i for i in Project(orig).outline()}
        self.assertEqual(set(items), {"Detector.__init__", "Detector.classify", "Detector.report", "helper"})
        self.assertTrue(items["Detector.classify"]["withheld"])
        self.assertFalse(items["helper"]["withheld"])


class StubTests(unittest.TestCase):
    def test_return_types(self):
        cases = {
            "float kestrel(const float* s, int n) {": "float",
            "static inline uint8_t xtime(uint8_t v) {": "uint8_t",
            "const char *name_of(int i) {": "const char *",
            "struct point mid(struct point a) {": "struct point",
            "void run(void) {": "void",
            "/* x */ static double gain(void)\n{": "double",
            "#include <x.h>\nint main(void) {": "int",
        }
        for src, want in cases.items():
            name = re.findall(r"(\w+)\s*\(", src)[-1]
            self.assertEqual(withhold.return_type(src, len(src) - 1, name), want, src)
        cpp = "namespace a {\nstd::vector<int> Radio::frames(int n) const {"
        self.assertEqual(withhold.return_type(cpp, len(cpp) - 1, "a.Radio.frames"), "std::vector<int>")
        ctor = "Radio::Radio(int n) : n_(n) {"
        self.assertEqual(withhold.return_type(ctor, len(ctor) - 1, "Radio.Radio"), "")

    def test_stub_forms(self):
        self.assertEqual(withhold.stub("c", "B_0001", "float"), "{ /* doppel: body withheld (B_0001) */ return (float){0}; }")
        self.assertEqual(withhold.stub("c", "B_0001", "void"), "{ /* doppel: body withheld (B_0001) */ }")
        self.assertEqual(withhold.stub("cpp", "B_0001", "int &"), "{ /* doppel: body withheld (B_0001) */ throw 0; }")
        self.assertEqual(withhold.stub("cpp", "B_0001", "std::string"), "{ /* doppel: body withheld (B_0001) */ return {}; }")
        store = {"B_0001": {"body": "{ real(); }"}, "B_0002": {"body": "pass"}}
        for text in (withhold.stub("c", "B_0001", "float"), withhold.stub("cpp", "B_0001", "int &"),
                     "{ /* doppel: body withheld (B_0001) */ }"):
            self.assertEqual(withhold.restore(text, store), "{ real(); }")
        self.assertEqual(withhold.restore(withhold.stub("python", "B_0002"), store), "pass")
        self.assertEqual(withhold.restore("...  # cobf: body withheld (B_0002)", store), "pass")   # 0.5.0 twins

    def test_python_twin_raises_at_the_call(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_withhold_"))
        try:
            orig = tmp / "p"
            orig.mkdir()
            (orig / "m.py").write_text(PY, encoding="utf-8")
            (orig / ".doppel").mkdir()
            (orig / ".doppel" / "config.json").write_text(json.dumps(PythonWithholdTests.CONFIG))
            Project(orig, tmp / "t").export()
            ns: dict = {}
            src = next((tmp / "t").glob("*.py")).read_text(encoding="utf-8")
            exec(compile(src, "twin.py", "exec"), ns)
            helper = next(v for k, v in ns.items() if k.startswith("fn_") and callable(v)
                          and v.__code__.co_argcount == 1)
            with self.assertRaisesRegex(NotImplementedError, r"B_0001"):
                helper(4)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class CWithholdTests(Base):
    CONFIG = {"core_functions": ["src/falcon_aes.c::mix_columns", "src/falcon_aes.c::falcon_expand_key"]}

    def test_c_stub_compiles_and_machine_code_identical(self):
        orig, twin = self.project(SAMPLES / "aes_project", self.CONFIG)
        text = (twin / "src" / "mod_0001.c").read_text(encoding="utf-8")
        self.assertEqual(text.count("{ /* doppel: body withheld (B_"), 2)
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual(rep.roundtrip_failures, [])
        if rep.compiler:
            self.assertEqual(rep.compile_errors, [])
            self.assertEqual(rep.objects_differ, [])                   # names-only twin keeps the bodies
            self.assertEqual(rep.objects_compared, 2)

    def test_non_void_stubs_build_with_werror_return_type(self):
        from doppelcode import headers
        cc = headers.find_compiler(None)
        if not cc:
            self.skipTest("no C compiler")
        src = ('#include <stdint.h>\n\ntypedef struct { float re, im; } cplx;\n\n'
               'float kestrel(const float *s, int n, double f) {\n    float a = 0;\n'
               '    for (int i = 0; i < n; i++) a += s[i] * (float)f;\n    return a;\n}\n\n'
               'static uint8_t xtime(uint8_t v) { return (uint8_t)((v << 1) ^ ((v & 0x80) ? 0x1b : 0)); }\n\n'
               'const char *name_of(int i) { return i ? "one" : "zero"; }\n\n'
               'cplx mul(cplx a, cplx b) { cplx r = {a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re}; '
               'return r; }\n\nvoid run(float *s) { s[0] = kestrel(s, 1, 2.0) + xtime(3) + mul((cplx){1, 2}, '
               '(cplx){3, 4}).re + (name_of(1) != 0); }\n')
        cfg = {"core_functions": [f"dsp.c::{n}" for n in ("kestrel", "xtime", "name_of", "mul", "run")]}
        orig, twin = self.project({"dsp.c": src}, cfg)
        text = next(twin.glob("*.c")).read_text(encoding="utf-8")
        self.assertEqual(text.count("doppel: body withheld"), 5)
        for want in ("return (float){0};", "return (uint8_t){0};", "return (const char *){0};",
                     "{0};", "(B_0005) */ }"):
            self.assertIn(want, text)
        import subprocess
        r = subprocess.run([cc, "-std=c99", "-Wall", "-Werror=return-type", "-c", "-o", str(self.tmp / "t.o"),
                            str(next(twin.glob("*.c")))], capture_output=True, text=True,
                           env=headers.compiler_env(cc))
        self.assertEqual(r.returncode, 0, r.stderr)
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual(rep.roundtrip_failures, [])
        self.assertEqual((rep.compile_errors, rep.objects_differ), ([], []))

    def test_budget_counts_withheld_bodies(self):
        cfg = dict(self.CONFIG, exposure_budget={"src/": 0.9})
        orig, _ = self.project(SAMPLES / "aes_project", cfg)               # 15 of 17 = 88% <= 90%
        self.assertEqual(Project(orig).exposure_report()[0]["sent"], 15)
        cfg2 = dict(self.CONFIG, exposure_budget={"src/": 0.5})
        orig2 = self.tmp / "q"
        shutil.copytree(SAMPLES / "aes_project", orig2)
        (orig2 / ".doppel").mkdir()
        (orig2 / ".doppel" / "config.json").write_text(json.dumps(cfg2))
        with self.assertRaises(DoppelError):
            Project(orig2, self.tmp / "q_twin").export()

    def test_core_module_withholds_the_whole_file(self):
        orig, twin = self.project(SAMPLES / "aes_project", {"core_modules": ["src/falcon_aes.c"]})
        text = (twin / "src" / "mod_0001.c").read_text(encoding="utf-8")
        self.assertEqual(text.count("doppel: body withheld"), 13)
        self.assertEqual(Project(orig).check(compile_check=False).roundtrip_failures, [])


if __name__ == "__main__":
    unittest.main()
