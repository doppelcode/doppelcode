"""Multi-language support: C++, C#, Java, JavaScript, TypeScript, Python."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# export through the CLI keeps a config backup in the per-user folder: a temporary one in tests
os.environ.setdefault("DOPPELCODE_HOME", __import__("tempfile").mkdtemp(prefix="doppel_home_"))

from doppelcode import headers, languages, lexer, toolchains  # noqa: E402
from doppelcode.project import Project  # noqa: E402

SAMPLES = ROOT / "samples"
GPP = headers.find_cxx_compiler(None, headers.find_compiler(None))


def link_blocked() -> str:
    """'' if g++ can build an executable here, else why not (e.g. a security policy blocks the linker)."""
    if not GPP:
        return "no C++ compiler"
    tmp = Path(tempfile.mkdtemp(prefix="doppel_link_"))
    try:
        (tmp / "t.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
        p = subprocess.run([GPP, str(tmp / "t.cpp"), "-o", str(tmp / "t.exe")], capture_output=True, text=True,
                           env=headers.compiler_env(GPP))
        return "" if p.returncode == 0 else "linking is blocked on this PC: " + p.stderr.strip()[:160]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_csharp(tool, out: Path) -> subprocess.CompletedProcess:
    """Run app.exe built by toolchains.csc: directly (.NET Framework) or through dotnet (.NET SDK)."""
    if tool.kind == "dotnet":
        major = Path(tool.cmd[1]).parents[2].name.split(".")[0]
        (out / "app.runtimeconfig.json").write_text(json.dumps({"runtimeOptions": {
            "tfm": f"net{major}.0", "framework": {"name": "Microsoft.NETCore.App", "version": f"{major}.0.0"}}}))
        return subprocess.run([tool.cmd[0], str(out / "app.exe")], capture_output=True, text=True, timeout=60)
    return subprocess.run([str(out / "app.exe")], capture_output=True, text=True, timeout=60)


def code_words(text: str, lang: str) -> set[str]:
    return {t.text for t in lexer.tokenize(text, lang) if t.kind == lexer.IDENT}


class LexerTests(unittest.TestCase):
    CASES = {
        "cpp": 'auto s = R"x(raw "q" )x"; char c = \'a\'; // c\n#include <vector>\n',
        "csharp": 'var p = @"C:\\d\\""x"""; var q = $"Hi {name}!"; var r = """\n raw "t"\n """;\n#region A\n',
        "java": 'String b = """\n  text "block"\n  """; char c = \'x\';\n',
        "javascript": "const t = `hi ${name} \\` x`; const s = 'str'; // c\n",
        "typescript": "let n: number = 5; const s: string = 'a';\n",
        "python": "s = f\"{x} {'y'}\"  # c\nd = '''m\nl'''\nr = rb'\\x00'\n",
    }

    def test_lossless_and_string_forms(self):
        for lang, src in self.CASES.items():
            toks = lexer.tokenize(src, lang)
            self.assertEqual(lexer.untokenize(toks), src, lang)
        strings = [t.text for t in lexer.tokenize(self.CASES["csharp"], "csharp") if t.kind == lexer.STRING]
        self.assertEqual(strings, ['@"C:\\d\\""x"""', '$"Hi {name}!"', '"""\n raw "t"\n """'])
        self.assertIn('R"x(raw "q" )x"', [t.text for t in lexer.tokenize(self.CASES["cpp"], "cpp")])
        self.assertEqual([t.kind for t in lexer.tokenize("# note\nx = 1\n", "python")][0], lexer.COMMENT)

    def test_lossless_on_samples(self):
        for path in SAMPLES.rglob("*"):
            lang = languages.for_path(path.name)
            if path.is_file() and lang:
                src = path.read_text(encoding="utf-8")
                self.assertEqual(lexer.untokenize(lexer.tokenize(src, lang)), src, path)

    def test_detect_language(self):
        self.assertEqual(languages.detect("def f(x):\n    return x\nprint(f(1))\n"), "python")
        self.assertEqual(languages.detect('using System;\nnamespace A {\n  public class B { }\n}\n'), "csharp")
        self.assertEqual(languages.detect("#include <vector>\nstd::vector<int> v;\nauto x = v.size();\n"), "cpp")
        self.assertEqual(languages.detect("const a = 1;\nconsole.log(`x ${a}`);\n"), "javascript")
        self.assertIsNone(languages.detect("Hi team, the radio fails again. Thanks"))


class SampleTwinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_lang_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def twin_of(self, sample: str, config: dict | None = None) -> tuple[Path, Path, Project]:
        orig, twin = self.tmp / sample, self.tmp / (sample + "_twin")
        shutil.copytree(SAMPLES / sample, orig, ignore=shutil.ignore_patterns("__pycache__"))
        if config:
            (orig / ".doppel").mkdir()
            (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        proj = Project(orig)
        self.assertEqual(proj.check(compile_check=False).roundtrip_failures, [])
        return orig, twin, proj

    def all_text(self, twin: Path) -> str:
        return "\n".join(p.read_text(encoding="utf-8") for p in twin.rglob("*") if p.is_file())

    def assert_hidden_and_kept(self, twin: Path, lang: str, hidden: list[str], kept: list[str]):
        words = set()
        for p in twin.rglob("*"):
            if p.is_file() and languages.for_path(p.name) in (lang, "c" if lang == "cpp" else lang):
                words |= code_words(p.read_text(encoding="utf-8"), languages.for_path(p.name))
        for name in hidden:
            self.assertNotIn(name, words, f"{lang}: {name} should be hidden")
        for name in kept:
            self.assertIn(name, words, f"{lang}: library name {name} must stay")

    # -- C++ ------------------------------------------------------------------------------------------
    @unittest.skipUnless(GPP, "the C++ library names (vector) come from a C++ compiler's headers")
    def test_cpp_names_hidden_library_kept(self):
        _, twin, _ = self.twin_of("cpp_project")
        self.assert_hidden_and_kept(twin, "cpp", ["FalconRadio", "FalconRelay", "sendFrame", "falcon", "checksum",
                                                  "sent_per_channel_", "kFalconChannelCount"],
                                    ["std", "vector", "map", "string", "ostringstream", "accumulate", "make_unique",
                                     "empty", "find", "end", "cout", "override"])
        self.assertTrue(any(p.suffix == ".hpp" and p.stem.startswith("mod_") for p in twin.rglob("*.hpp")))

    @unittest.skipUnless(GPP, "no C++ compiler")
    def test_cpp_machine_code_identical(self):
        _, _, proj = self.twin_of("cpp_project")          # default: strings scrubbed
        rep = proj.check(compile_check=True, objects=True)
        self.assertEqual(rep.compile_errors, [])
        self.assertEqual(rep.not_checked, [])
        self.assertEqual(rep.objects_compared, 2)
        self.assertEqual(rep.objects_differ, [])

    def test_cpp_same_output(self):
        why = link_blocked()
        if why:
            self.skipTest(why)
        orig, twin, _ = self.twin_of("cpp_project", {"strings": "keep"})
        outs = []
        for base in (orig, twin):
            exe = base / "app.exe"
            srcs = sorted(str(p) for p in (base / "src").glob("*.cpp"))
            subprocess.run([GPP, "-std=c++17", *srcs, "-I", str(base / "include"), "-o", str(exe)], check=True,
                           env=headers.compiler_env(GPP), capture_output=True)
            outs.append(subprocess.run([str(exe)], capture_output=True, text=True, timeout=30,
                                       env=headers.compiler_env(GPP)))
        self.assertEqual(outs[0].returncode, 0, outs[0].stderr)
        self.assertEqual(outs[1].returncode, 0, outs[1].stderr)
        self.assertEqual(outs[0].stdout, outs[1].stdout)

    # -- Python ---------------------------------------------------------------------------------------
    def run_py(self, folder: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-E", "-s", "main.py"], cwd=folder, capture_output=True,
                              text=True, timeout=60)

    def test_python_same_program(self):
        for strings in ("keep", "scrub", "hide"):
            with self.subTest(strings=strings):
                shutil.rmtree(self.tmp, ignore_errors=True)
                orig, twin, proj = self.twin_of("python_project", {"strings": strings})
                self.assert_hidden_and_kept(twin, "python",
                                            ["FalconCodec", "FalconPacket", "falcon_link", "busiest_channel",
                                             "station_name", "readings"],
                                            ["json", "dumps", "sort_keys", "hashlib", "sha256", "hexdigest",
                                             "Counter", "most_common", "dataclass", "field", "default_factory",
                                             "__str__", "getattr", "os", "path", "basename", "encode"])
                self.assertTrue((twin / "main.py").exists())
                self.assertFalse((twin / "falcon_link").exists())
                rep = proj.check(compile_check=True)
                self.assertEqual(rep.python_checked, 3)
                self.assertEqual(rep.python_differ, [])
                a, b = self.run_py(orig), self.run_py(twin)
                self.assertEqual(a.returncode, 0, a.stderr)
                self.assertEqual(b.returncode, 0, b.stderr)
                if strings == "keep":
                    self.assertEqual(a.stdout, b.stdout)

    def test_python_ai_edit_cycle(self):
        orig, twin, proj = self.twin_of("python_project")
        w = proj.vault.words
        codec_file = twin / w["falcon_link"] / f"{w['codec']}.py"
        text = codec_file.read_text(encoding="utf-8")
        text += (f"\n\ndef total_readings(packets: list) -> float:\n"
                 f"    return sum(sum(p.{w['readings']}) for p in packets)\n")
        codec_file.write_text(text, encoding="utf-8", newline="")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.changed, ["falcon_link/codec.py"])
        restored = (orig / "falcon_link" / "codec.py").read_text(encoding="utf-8")
        self.assertIn("return sum(sum(p.readings) for p in packets)", restored)
        self.assertIn("total_readings", rep.new_identifiers)

    # -- C#, Java, JavaScript / TypeScript: names hidden, library names kept ----------------------------
    def test_csharp(self):
        _, twin, _ = self.twin_of("csharp_project")
        self.assert_hidden_and_kept(twin, "csharp", ["FalconRadio", "IFalconChannel", "Transmit", "TotalBytes",
                                                     "_sentSizes", "FalconLink", "radio"],
                                    ["System", "Console", "WriteLine", "List", "Add", "Length", "Sum", "Clear",
                                     "ToString", "Dispose", "IDisposable", "Enumerable", "Range", "Select",
                                     "ToList", "Main", "args"])
        text = self.all_text(twin)
        self.assertIn(".Count}", text)                     # inside an interpolated string
        self.assertIn("public override string ToString()", text)
        self.assertIn("using var v_", text)

    def test_java(self):
        _, twin, proj = self.twin_of("java_project")
        self.assert_hidden_and_kept(twin, "java", ["FalconRadio", "transmit", "totalBytes", "sentSizes", "callsign"],
                                    ["ArrayList", "List", "add", "length", "stream", "mapToInt", "intValue", "sum",
                                     "compareTo", "toString", "Override", "System", "out", "println", "main"])
        for p in twin.rglob("*.java"):                # javac: a public class lives in <ClassName>.java
            m = re.search(r"public class (\w+)", p.read_text(encoding="utf-8"))
            self.assertEqual(m.group(1), p.stem)

    def test_javascript_typescript(self):
        _, twin, _ = self.twin_of("js_project")
        text = self.all_text(twin)
        self.assertIn('require("crypto")', text)
        self.assertIn("crypto.createHash(\"sha256\").update(", text)
        self.assertRegex(text, r'require\("\./mod_\d{4}"\)')
        self.assert_hidden_and_kept(twin, "javascript", ["FalconRadio", "transmit", "totalBytes", "sentSizes",
                                                         "fingerprint", "runSelfTest"],
                                    ["require", "module", "exports", "push", "reduce", "length", "slice",
                                     "console", "log", "constructor", "toString"])
        self.assert_hidden_and_kept(twin, "typescript", ["FalconFrame", "FalconCodec", "frameChecksum", "payload"],
                                    ["number", "Uint8Array", "push", "interface", "export"])

    # -- real builds: Java (javac), C# (csc), JavaScript / TypeScript (Node) ----------------------------
    def assert_build_line(self, rep, prefix: str):
        self.assertEqual(rep.compile_errors, [])
        self.assertTrue(any(b.startswith(prefix) for b in rep.builds), rep.builds + rep.not_checked)

    def test_java_twin_builds_and_runs_the_same(self):
        tool = toolchains.find_javac()
        if not tool:
            self.skipTest("no JDK")
        orig, twin, proj = self.twin_of("java_project", {"strings": "keep"})
        rep = proj.check(compile_check=True)
        self.assert_build_line(rep, "java:")
        self.assertIn("twin OK", " ".join(rep.builds))
        java = str(Path(tool.cmd[0]).with_name(Path(tool.cmd[0]).name.replace("javac", "java")))
        outs = []
        for base in (orig, twin):
            out = self.tmp / ("cls_" + base.name)
            ok, errs = toolchains.javac(tool, sorted(q for q in base.rglob("*.java") if ".doppel" not in q.parts), out)
            self.assertTrue(ok, errs)
            main = next(p.stem for p in (base / "src").glob("*.java") if "static void main" in p.read_text(encoding="utf-8"))
            outs.append(subprocess.run([java, "-cp", str(out), main], capture_output=True, text=True, timeout=60))
        self.assertEqual(outs[0].returncode, 0, outs[0].stderr)
        self.assertEqual(outs[0].stdout, outs[1].stdout)
        # A broken twin is reported.
        victim = next(twin.rglob("*.java"))
        victim.write_text(victim.read_text(encoding="utf-8").replace(";", "", 1), encoding="utf-8")
        self.assertNotEqual(Project(orig).check(compile_check=True).compile_errors, [])

    CS5 = {
        "Radio.cs": """using System;
using System.Collections.Generic;
using System.Linq;

namespace FalconLink
{
    public class FalconRadio
    {
        private readonly List<int> sentSizes = new List<int>();
        public string Callsign { get; private set; }
        public FalconRadio(string callsign) { Callsign = callsign; }
        public void Transmit(byte[] payload) { sentSizes.Add(payload.Length); }
        public int TotalBytes { get { return sentSizes.Sum(); } }
        public override string ToString() { return string.Format("{0}: {1} bytes", Callsign, TotalBytes); }
    }
}
""",
        "Program.cs": """using System;
using System.Linq;

namespace FalconLink
{
    public static class Program
    {
        public static int Main(string[] args)
        {
            var radio = new FalconRadio("FALCON-7");
            foreach (var size in Enumerable.Range(1, 4)) { radio.Transmit(new byte[size * 2]); }
            Console.WriteLine(radio);
            return 0;
        }
    }
}
""",
    }

    def test_csharp_twin_builds_and_runs_the_same(self):
        tool = toolchains.find_csc()
        if not tool:
            self.skipTest("no C# compiler")
        orig = self.tmp / "cs5"
        orig.mkdir()
        for name, text in self.CS5.items():
            (orig / name).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({"strings": "keep"}))
        twin = self.tmp / "cs5_twin"
        Project(orig, twin).export()
        rep = Project(orig).check(compile_check=True)
        self.assert_build_line(rep, "c#:")
        self.assertNotIn("FalconRadio", self.all_text(twin))
        outs = []
        for base in (orig, twin):
            ok, errs, target = toolchains.csc(tool, sorted(base.glob("*.cs")), self.tmp / ("bin_" + base.name))
            self.assertTrue(ok, errs)
            self.assertEqual(target, "exe")
            outs.append(run_csharp(tool, self.tmp / ("bin_" + base.name)))
        self.assertEqual(outs[0].stdout, "FALCON-7: 20 bytes\n")
        self.assertEqual(outs[0].stdout, outs[1].stdout)

    def test_modern_csharp_twin_builds_and_runs_the_same(self):
        tool = toolchains.find_csc()
        if not tool or tool.kind != "dotnet":
            self.skipTest("needs the .NET SDK")
        orig, twin, proj = self.twin_of("csharp_project", {"strings": "keep"})
        rep = proj.check(compile_check=True)
        self.assert_build_line(rep, "c#:")
        self.assertIn("twin OK", " ".join(rep.builds))
        outs = []
        for base in (orig, twin):
            out = self.tmp / ("bin_" + base.name)
            ok, errs, target = toolchains.csc(tool, sorted(base.glob("*.cs")), out)
            self.assertTrue(ok, errs)
            self.assertEqual(target, "exe")
            outs.append(run_csharp(tool, out))
        self.assertEqual(outs[0].returncode, 0, outs[0].stderr)
        self.assertIn("Falcon radio FALCON-7 on channel 3: 20 bytes", outs[0].stdout)
        self.assertEqual(outs[0].stdout, outs[1].stdout)

    def test_csharp_too_new_for_the_compiler_is_not_checked(self):
        tool = toolchains.find_csc()
        if not tool or tool.kind != "framework":
            self.skipTest("only meaningful with the C# 5 compiler")
        _, _, proj = self.twin_of("csharp_project")
        rep = proj.check(compile_check=True)
        self.assertEqual(rep.compile_errors, [])
        self.assertTrue(rep.not_checked and all("C# 5" in n for n in rep.not_checked), rep.not_checked)

    def test_javascript_twin_compiles_and_runs_the_same(self):
        tool = toolchains.find_node()
        if not tool:
            self.skipTest("no Node.js")
        orig, twin, proj = self.twin_of("js_project", {"strings": "keep"})
        rep = proj.check(compile_check=True)
        self.assert_build_line(rep, "js/ts:")
        self.assertIn("3 file(s)", " ".join(rep.builds))              # .ts files included (types stripped)
        main_twin = next(p.name for p in twin.glob("*.js") if "console.log" in p.read_text(encoding="utf-8")
                         and "require(\"./" in p.read_text(encoding="utf-8"))
        outs = [subprocess.run([*tool.cmd, main], cwd=base, env=tool.env, capture_output=True, text=True, timeout=60)
                for base, main in ((orig, "main.js"), (twin, main_twin))]
        self.assertEqual(outs[0].returncode, 0, outs[0].stderr)
        self.assertEqual(outs[0].stdout, outs[1].stdout, outs[1].stderr)
        ts = next(twin.glob("*.ts"))
        ts.write_text(ts.read_text(encoding="utf-8") + "\nexport class {\n", encoding="utf-8")
        self.assertNotEqual(Project(orig).check(compile_check=True).compile_errors, [])

    # -- import safety per language ---------------------------------------------------------------------
    def test_new_file_of_another_language_is_blocked(self):
        orig, twin, _ = self.twin_of("cpp_project")
        (twin / "tool.py").write_text("import os\nos.system('calc')\n", encoding="utf-8")
        (twin / "src" / "extra.cpp").write_text("int extra() { return 1; }\n", encoding="utf-8")
        rep = Project(orig).import_changes()
        self.assertEqual(rep.new, ["src/extra.cpp"])
        self.assertTrue(any("tool.py" in b for b in rep.blocked))


if __name__ == "__main__":
    unittest.main()
