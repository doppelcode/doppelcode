"""DoppelCode 0.7.0b10 (Part A of the b10 request): build_names rename with CMake functions (A1), leak-check
noise (A3), struct fields in import's alias check (A7), the default ignore list (A2). Format specifiers in
hidden strings (A1): test_b10_format.py."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from contextlib import redirect_stdout  # noqa: E402

from doppelcode import cli  # noqa: E402
from doppelcode.prompt import PromptTranslator  # noqa: E402
from doppelcode.project import Project  # noqa: E402

class BuildNamesCMakeTests(unittest.TestCase):
    """build_names "rename" with a CMake function the project defines (found on libopus)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_names_rename_renames_a_cmake_function_at_its_calls(self):
        """libopus with build_names rename: function(opus_supports_cpu_detection ...) was renamed, its call in
        another CMake file was not, and configure failed ("Unknown CMake command")."""
        orig = self.tmp / "p"
        (orig / "cmake").mkdir(parents=True)
        (orig / "src").mkdir()
        (orig / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.10)\nproject(Meter C)\ninclude(cmake/MeterFunctions.cmake)\n"
            "meter_supports_simd(HAVE_SIMD)\nif(HAVE_SIMD)\n  message(STATUS \"simd\")\nendif()\n", encoding="utf-8")
        (orig / "cmake" / "MeterFunctions.cmake").write_text(
            "function(meter_supports_simd OUT)\n  set(${OUT} 1 PARENT_SCOPE)\nendfunction()\n", encoding="utf-8")
        (orig / "src" / "meter_core.c").write_text(
            "int meter_level(int x) { return x; }\nint meter_peak(int x) { return meter_level(x) + 1; }\n",
            encoding="utf-8")
        (orig / ".doppel").mkdir()
        (orig / ".doppel" / "config.json").write_text(json.dumps({"build_names": "rename"}), encoding="utf-8")
        Project(orig, self.tmp / "twin").export()
        p = Project(orig)
        alias = p.vault.words["meter_supports_simd"]
        self.assertTrue(alias.startswith("w_"))
        self.assertIn(f"\n{alias}(HAVE_SIMD)\n", (self.tmp / "twin" / "CMakeLists.txt").read_text(encoding="utf-8"))
        self.assertIn(f"function({alias} OUT)",
                      (self.tmp / "twin" / "cmake" / "MeterFunctions.cmake").read_text(encoding="utf-8"))
        self.assertIn("message(STATUS", (self.tmp / "twin" / "CMakeLists.txt").read_text(encoding="utf-8"))
        self.assertEqual(p.check(compile_check=False).roundtrip_failures, [])


# A3: an AudioSequence-like project with made-up names. Its folder name is made of common words.
TONE_C = """/* ToneSequence - symbol detection for audio frames
 * Author: Jane Example
 * Internal tool of Example Corp
 */
#define SAMPLE_RATE_HZ 8000

static int symbol_count;
static float audio_level;
int frequency_index;
int return_value0;

/* the symbol frequency of each audio frame; ToneSequence keeps one per frame */
static int detect_symbol(const float *audio_frame, int frame_len)
{
    const char *msg = "detected symbols in audio";
    (void)msg;
    symbol_count += frame_len > 0;
    audio_level = audio_frame[0];
    return symbol_count;
}

static int detect_frequency(const float *audio_frame, int frame_len)
{
    frequency_index = frame_len;
    return_value0 = (int)audio_frame[0];
    return frequency_index + return_value0;
}

int run_frames(const float *f, int n)
{
    return detect_symbol(f, n) + detect_frequency(f, n);
}
"""

ATLAS_C = """/* Atlas board driver: atlas sensors */
static int atlas_count;
static int atlas_level;
int atlas_read(int x)
{
    /* read the atlas sensor */
    atlas_count += x;
    atlas_level = x;
    return atlas_count + atlas_level;
}
"""


class LeakNoiseTests(unittest.TestCase):
    """A3: technical words and a project name made of common words are hints; real leaks stay leaks."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # The 30 Nov AudioSequence check ran with comments scrub (the 0.7.0b9 default): the noise came from the
    # comments scrub keeps. These tests pin scrub; test_new_defaults_hide_the_comment_noise checks 0.7.0b10's.
    SCRUB = {"comments": "scrub"}

    def project(self, folder: str, files: dict[str, str], config: dict, pin: bool = True) -> Project:
        root = self.tmp / folder
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps({**self.SCRUB, **config} if pin else config),
                                                      encoding="utf-8")
        Project(root, self.tmp / (folder + "_twin")).export()
        return Project(root)

    def kinds(self, rep) -> set[str]:
        return {k for _, _, found in rep.leak_items for k, _ in found}

    def test_new_defaults_hide_the_comment_noise(self):
        """With the 0.7.0b10 defaults (comments hide) the author line and the sensitive term in comments are
        gone from the twin, and the technical words left in strings are hints, not leaks."""
        p = self.project("ToneSequence", {"src/tone.c": TONE_C}, {"sensitive_terms": ["Example Corp"]}, pin=False)
        self.assertEqual(p.cfg["comments"], "hide")
        rep = p.check(compile_check=False)
        self.assertEqual(rep.leaks, [])
        self.assertTrue(rep.ok)
        self.assertEqual(rep.part_hint_words, {"audio": 1})        # "detected symbols in audio", kept by scrub

    def test_default_check_reports_only_the_real_leaks(self):
        p = self.project("ToneSequence", {"src/tone.c": TONE_C}, {"sensitive_terms": ["Example Corp"]})
        self.assertTrue(p.generic_project_name())
        rep = p.check(compile_check=False)
        self.assertEqual(self.kinds(rep), {"sensitive term", "author line"}, rep.leaks)
        for word in ("symbol", "audio", "frequency", "frame"):
            self.assertIn(word, rep.part_hint_words)
        self.assertIn("project name 'ToneSequence'", rep.part_hint_words)
        self.assertEqual(rep.part_leak_words, {})

    def test_codename_project_name_parts_stay_leaks_grouped_by_word(self):
        p = self.project("Atlas_fw", {"src/atlas.c": ATLAS_C}, {})
        self.assertFalse(p.generic_project_name())
        rep = p.check(compile_check=False)
        self.assertEqual(list(rep.part_leak_words), ["atlas"])
        self.assertEqual(rep.part_leak_words["atlas"], 1)          # "atlas sensors": the file name, renamed
        self.assertEqual(rep.part_leak_allow, ["atlas"])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["check", str(p.root), "--no-compile"])
        self.assertIn("name parts by word: 1 line(s) from 1 word(s): atlas (1)", out.getvalue())
        self.assertIn('"leak_allow": ["atlas"]', out.getvalue())

    def test_sensitive_terms_are_never_hints(self):
        p = self.project("ToneSequence", {"src/tone.c": TONE_C}, {"sensitive_terms": ["symbol"]})
        rep = p.check(compile_check=False)
        self.assertIn("symbol", rep.part_leak_words)
        self.assertNotIn("symbol", rep.part_hint_words)
        self.assertIn("sensitive term", self.kinds(rep))

    def test_one_word_project_name_is_a_codename(self):
        p = self.project("Light", {"src/atlas.c": ATLAS_C}, {})
        self.assertFalse(p.generic_project_name())

    def test_translate_technical_words_and_common_phrases_are_information(self):
        p = self.project("ToneSequence", {"src/tone.c": TONE_C}, {})
        pt = PromptTranslator(p)
        pt._git_user_name = lambda: ""
        res = pt.to_twin("List the inputs and outputs of each symbol step, and the return value.")
        self.assertEqual(res.leaks, [], res.warnings)
        self.assertIn(("return value", "info"), [(w.text, w.severity) for w in res.warnings])
        res = pt.to_twin("Does ToneSequence handle it?")
        self.assertEqual([(w.kind, w.severity) for w in res.warnings], [("sensitive_term", "info")])
        atlas = self.project("Atlas_fw", {"src/atlas.c": ATLAS_C}, {})
        pa = PromptTranslator(atlas)
        pa._git_user_name = lambda: ""
        self.assertEqual([(w.text, w.severity) for w in pa.to_twin("The Atlas count is off.").warnings],
                         [("Atlas count", "warning")])


# A7: a detector state struct with made-up names, used through '->' and '.' in a new twin file
DET_H = """#ifndef DETECTOR_H
#define DETECTOR_H
#define MAX_SYMBOLS 8
typedef struct {
    float *audio_data;
    int sample_count;
    int detected_sequence[MAX_SYMBOLS];
    int symbol_total;
} DetectorState;
int detector_step(DetectorState *state);
#endif
"""
DET_C = """#include "detector.h"

int detector_step(DetectorState *state)
{
    state->symbol_total += state->sample_count;
    return state->symbol_total;
}
"""
DET_PY = """class Meter:
    def __init__(self):
        self.peak_level = 0.0
        self.frame_total = 0


def reset_meter(meter):
    meter.peak_level = 0.0
    meter.frame_total = 0
"""


class StructFieldImportTests(unittest.TestCase):
    """A7: member access to a known field is a use, not a new declaration, in new and in changed files."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()
        self.orig = self.tmp / "p"
        for rel, text in {"src/detector.h": DET_H, "src/detector.c": DET_C, "tools/meter.py": DET_PY}.items():
            (self.orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.orig / rel).write_text(text, encoding="utf-8")
        Project(self.orig, self.tmp / "twin").export()
        self.p = Project(self.orig)
        self.w = self.p.vault.words
        self.twin = self.tmp / "twin"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def twin_of(self, rel: str) -> Path:
        return self.twin / self.p.vault.baseline[rel]["twin"]

    def new_test_file(self, extra: str = "") -> str:
        w = self.w
        header = self.p.vault.baseline["src/detector.h"]["twin"].split("/")[-1]
        return (f'#include "{header}"\n\n'
                f"static void reset_state({w['DetectorState']} *state, float *samples, int n)\n{{\n"
                f"    state->{w['audio_data']} = samples;\n"
                f"    state->{w['sample_count']} = n;\n"
                f"    state->{w['symbol_total']} = 0;\n"
                f"    for (int i = 0; i < {w['MAX_SYMBOLS']}; i++) {{\n"
                f"        state->{w['detected_sequence']}[i] = -1;\n"
                f"    }}\n{extra}}}\n\n"
                f"int run_reset(void)\n{{\n    {w['DetectorState']} s;\n    float x[4] = {{0}};\n"
                f"    reset_state(&s, x, 4);\n    s.{w['symbol_total']} = 1;\n"
                f"    return {w['detector_step']}(&s);\n}}\n")

    def test_new_file_using_fields_imports_with_real_names(self):
        (self.twin / "src" / "test_main.c").write_text(self.new_test_file(), encoding="utf-8")
        rep = self.p.import_changes()
        self.assertEqual((rep.refused, rep.alias_open), ([], []))
        got = (self.orig / "src" / "test_main.c").read_text(encoding="utf-8")
        for real in ("state->audio_data = samples;", "state->detected_sequence[i] = -1;", "s.symbol_total = 1;",
                     "i < MAX_SYMBOLS", "detector_step(&s)", '#include "detector.h"'):
            self.assertIn(real, got)

    def test_changed_file_using_fields_imports(self):
        f = self.twin_of("src/detector.c")
        w = self.w
        f.write_text(f.read_text(encoding="utf-8").replace(
            "{\n", f"{{\n    state->{w['sample_count']} = 0;\n    (*state).{w['symbol_total']} = 1;\n", 1),
            encoding="utf-8")
        rep = self.p.import_changes()
        self.assertEqual(rep.refused, [])
        got = (self.orig / "src" / "detector.c").read_text(encoding="utf-8")
        self.assertIn("state->sample_count = 0;", got)
        self.assertIn("(*state).symbol_total = 1;", got)

    def test_python_attributes_import(self):
        f = self.twin_of("tools/meter.py")
        w = self.w
        f.write_text(f.read_text(encoding="utf-8") + f"\n\ndef clear_meter(m):\n    m.{w['peak_level']} = 1.0\n"
                     f"    m.{w['frame_total']} += 1\n", encoding="utf-8")
        rep = self.p.import_changes()
        self.assertEqual(rep.refused, [])
        self.assertIn("m.peak_level = 1.0", (self.orig / "tools" / "meter.py").read_text(encoding="utf-8"))

    def test_python_self_known_field_in_a_new_method(self):
        """self.<a known attribute> = ... in a new method is a use; self.<an alias never used as an attribute>
        is still a new field in the alias style (test_alias_import.test_python_declarations)."""
        f = self.twin_of("tools/meter.py")
        w = self.w
        text = f.read_text(encoding="utf-8")
        f.write_text(text.replace("        self.frame_total = 0\n".replace("frame_total", w["frame_total"]),
                                  "        self.{0} = 0\n\n    def clear(self):\n        self.{1} = 0.0\n"
                                  .format(w["frame_total"], w["peak_level"]), 1), encoding="utf-8")
        rep = self.p.import_changes()
        self.assertEqual(rep.refused, [], rep.alias_open)
        self.assertIn("    def clear(self):\n        self.peak_level = 0.0",
                      (self.orig / "tools" / "meter.py").read_text(encoding="utf-8"))

    def test_a_real_new_local_in_alias_style_is_still_caught(self):
        w = self.w
        (self.twin / "src" / "test_main.c").write_text(
            self.new_test_file(f"    int {w['sample_count']} = 3;\n    (void){w['sample_count']};\n"),
            encoding="utf-8")
        rep = self.p.import_changes()
        self.assertEqual(rep.refused, ["src/test_main.c"])
        self.assertEqual(len(rep.alias_open), 1, rep.alias_open)
        self.assertIn(f"{w['sample_count']} is declared here as something new", rep.alias_open[0])
        self.assertIn(f"(line: int {w['sample_count']} = 3;)", rep.alias_open[0])
        self.assertEqual(rep.alias_tokens, [w["sample_count"]])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["import", str(self.orig)])
        self.assertIn(f'doppel import "{self.orig}" --accept {w["sample_count"]}', out.getvalue())
        self.assertIn(f"--accept {w['sample_count']}",
                      (self.orig / ".doppel" / "import_review.txt").read_text(encoding="utf-8"))

class DefaultIgnoreTests(unittest.TestCase):
    """A2: Eclipse-based IDE project files and source backups are ignored by default; a project whose own
    "ignore" list misses them gets a hint from check."""

    LEFTOVERS = {".project": "<projectDescription><name>Example</name></projectDescription>\n",
                 ".cproject": "<cproject><path>C:\\work\\example</path></cproject>\n",
                 ".xxproject": "<xx>toolchain</xx>\n",
                 "src/main.c_": "int old_main(void) { return 0; }\n",
                 "src/main.h_": "#define OLD 1\n",
                 "src/filter.c.bak": "int old_filter(void) { return 0; }\n",
                 "src/filter.c.orig": "int older_filter(void) { return 0; }\n",
                 "src/filter.c~": "int oldest_filter(void) { return 0; }\n"}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()
        self.orig = self.tmp / "p"
        (self.orig / "src").mkdir(parents=True)
        (self.orig / "src" / "filter.c").write_text("int filter_level(int x) { return x; }\n", encoding="utf-8")
        for rel, text in self.LEFTOVERS.items():
            (self.orig / rel).write_text(text, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_init_writes_the_new_patterns_and_they_are_ignored(self):
        from doppelcode.config import IGNORE_B10, write_default_config
        cfg = json.loads(write_default_config(self.orig).read_text(encoding="utf-8"))
        for pat in IGNORE_B10:
            self.assertIn(pat, cfg["ignore"])
        files, skipped = Project(self.orig).scan()
        self.assertEqual([f.rel for f in files] + skipped, ["src/filter.c"])
        Project(self.orig, self.tmp / "twin").export()
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual(rep.ignore_hint, [])

    def test_an_existing_config_keeps_its_list_and_check_hints(self):
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"ignore": [".git", "build", "*.bak"]}),
                                                          encoding="utf-8")
        p = Project(self.orig, self.tmp / "twin")
        self.assertEqual(p.cfg["ignore"], [".git", "build", "*.bak"])
        p.export()
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual(rep.ignore_hint, [".cproject", ".project", ".xxproject", "src/filter.c.orig",
                                           "src/filter.c~", "src/main.c_", "src/main.h_"])
        self.assertEqual(rep.ignore_hint_patterns, [".project", ".cproject", ".xxproject", "*.c_", "*.h_",
                                                    "*.orig", "*~"])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["check", str(self.orig), "--no-compile"])
        self.assertIn("7 IDE project or backup file(s) are not ignored", out.getvalue())

class KeptFileNameTests(unittest.TestCase):
    """A CMake project keeps its file names (rename_files off): one grouped finding, not a leak line each; check
    fails until "accept_file_names" is true, then one hint line (libopus: 957 of 1,424 leak lines)."""

    CMAKE = ("cmake_minimum_required(VERSION 3.10)\nproject(Example C)\n"
             "add_library(meter src/meter_core.c src/meter_filter.c)\n"
             "target_include_directories(meter PRIVATE src)\n")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()
        self.orig = self.tmp / "p"
        (self.orig / "src").mkdir(parents=True)
        (self.orig / "CMakeLists.txt").write_text(self.CMAKE, encoding="utf-8")
        (self.orig / "src" / "meter_core.c").write_text(
            "int meter_level(int x) { return x; }\nint meter_peak(int x) { return meter_level(x) + 1; }\n",
            encoding="utf-8")
        (self.orig / "src" / "meter_filter.c").write_text(
            "int meter_smooth(int x) { return x / 2; }\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, **config):
        (self.orig / ".doppel").mkdir(exist_ok=True)
        (self.orig / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        Project(self.orig, self.tmp / "twin").export()
        p = Project(self.orig)
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["check", str(self.orig), "--no-compile"])
        rep = p.check(compile_check=False)
        self.assertFalse(p.cfg["rename_files"])                 # a CMake build: file names stay
        return rep, code, out.getvalue()

    def test_grouped_and_failing_until_accepted(self):
        rep, code, out = self.check()
        self.assertEqual(rep.leaks, [])
        # the source file names, and the CMake target 'meter' (its output keeps its name with the files)
        self.assertEqual(rep.kept_name_lines, 2)
        self.assertEqual(rep.kept_name_words, {"meter": 2, "meter_core": 1, "meter_filter": 1})
        self.assertFalse(rep.ok)
        self.assertEqual(code, 1)
        self.assertIn("file names:  File names kept for the CMake build: 3 files and folders - the AI sees your "
                      "file names (rename_files is off: CMake build found; 2 line(s): meter (2), meter_core (1), "
                      "meter_filter (1))", out)
        self.assertIn('Add "accept_file_names": true', out)
        self.assertIn("src/meter_core.c", (self.tmp / "twin" / "CMakeLists.txt").read_text(encoding="utf-8"))
        self.assertIn("CMakeLists.txt:3: meter, meter_core, meter_filter",
                      (self.orig / ".doppel" / "leaks.txt").read_text(encoding="utf-8"))

    def test_accepted_is_one_hint_line(self):
        rep, code, out = self.check(accept_file_names=True)
        self.assertTrue(rep.ok)
        self.assertEqual(code, 0)
        lines = [l for l in out.splitlines() if "file and folder names stay in the twin" in l]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("accepted): 3 name(s), 2 line(s) - meter (2), meter_core (1), meter_filter (1)", lines[0])
        self.assertNotIn("file names:", out)

    def test_other_leaks_on_the_line_stay_leaks(self):
        (self.orig / "CMakeLists.txt").write_text(
            self.CMAKE + "set(EXAMPLECORP_NOTE meter_core)\n", encoding="utf-8")
        rep, _, _ = self.check(accept_file_names=True, sensitive_terms=["examplecorp"])
        self.assertEqual([k for _, _, found in rep.leak_items for k, _ in found], ["sensitive term"])
        self.assertFalse(rep.ok)

    def test_build_names_rename_keeps_cmake_modules_and_keyword_values(self):
        """curl with build_names rename: include(CheckSymbolExists) became include(w_0642) and
        COMPATIBILITY SameMajorVersion became w_0836 when their words were also name parts of the project."""
        (self.orig / "CMakeLists.txt").write_text(
            self.CMAKE + "include(CheckSymbolExists)\ninclude(CMakePackageConfigHelpers)\n"
            "check_symbol_exists(meter_symbol \"meter.h\" HAVE_METER_SYMBOL)\n"
            "write_basic_package_version_file(MeterVersion.cmake VERSION 1.0 COMPATIBILITY SameMajorVersion)\n",
            encoding="utf-8")
        (self.orig / "src" / "meter_symbol.c").write_text(
            "int meter_symbol_count(void) { return 1; }\nint meter_symbol_check(void) { return 2; }\n"
            "int symbol_major(void) { return 3; }\nint symbol_same(void) { return 4; }\n", encoding="utf-8")
        rep, _, _ = self.check(build_names="rename", accept_file_names=True)
        twin = (self.tmp / "twin" / "CMakeLists.txt").read_text(encoding="utf-8")
        for kept in ("include(CheckSymbolExists)", "include(CMakePackageConfigHelpers)", "check_symbol_exists(",
                     "write_basic_package_version_file(", "COMPATIBILITY SameMajorVersion)"):
            self.assertIn(kept, twin)
        self.assertEqual(rep.roundtrip_failures, [])

    def test_cmake_variables_and_format_archetypes_stay(self):
        """curl with build_names rename: CMAKE_EXTRA_INCLUDE_FILES (read by check_type_size) became w_0506, so
        the size of curl_off_t was not found; gnu_printf in __attribute__((format(...))) became v_2406."""
        (self.orig / "CMakeLists.txt").write_text(
            self.CMAKE + "include(CheckTypeSize)\nlist(APPEND CMAKE_EXTRA_INCLUDE_FILES \"src/extra.h\")\n"
            "check_type_size(\"long\" EXTRA_SIZE)\n", encoding="utf-8")
        (self.orig / "src" / "extra.h").write_text(
            "#define EXTRA_PRINTF(a, b) __attribute__((__format__(gnu_printf, a, b)))\n"
            "int extra_include_files(const char *f, ...) EXTRA_PRINTF(1, 2);\n"
            "int extra_level(void);\n", encoding="utf-8")
        rep, _, _ = self.check(build_names="rename", accept_file_names=True)
        self.assertIn("list(APPEND CMAKE_EXTRA_INCLUDE_FILES",
                      (self.tmp / "twin" / "CMakeLists.txt").read_text(encoding="utf-8"))
        self.assertIn("__format__(gnu_printf, ", (self.tmp / "twin" / "src" / "extra.h").read_text(encoding="utf-8"))
        self.assertEqual(rep.roundtrip_failures, [])

    def test_a_string_naming_a_kept_file_round_trips(self):
        """curl docs/examples/multi-formadd.c names itself in a string: with file names kept and 'multi' /
        'formadd' also code names, "multi-formadd.c" became "v_0028-fn_1653.c" and did not come back."""
        (self.orig / "src" / "multi-formadd.c").write_text(
            'static int multi;\nint formadd(void) { return multi; }\n'
            'const char *meter_file(void) { return "multi-formadd.c"; }\n', encoding="utf-8")
        (self.orig / "src" / "use.c").write_text(
            "extern int formadd(void);\nint multi_use(void) { return formadd(); }\n", encoding="utf-8")
        rep, _, _ = self.check(strings="hide", accept_file_names=True)
        self.assertEqual(rep.roundtrip_failures, [])
        twin = (self.tmp / "twin" / "src" / "multi-formadd.c").read_text(encoding="utf-8")
        self.assertIn('"multi-formadd.c"', twin)


class NewDefaultsTests(unittest.TestCase):
    """A1 (Eli's decision 2b): comments hide and build_names rename by default; strings stay scrub."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b10_")).resolve()
        self.orig = self.tmp / "p"
        shutil.copytree(ROOT / "samples" / "aes_project", self.orig,
                        ignore=shutil.ignore_patterns(".doppel", ".cobf", "build"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_init_writes_the_new_defaults_and_says_how_to_switch(self):
        from unittest import mock
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("doppelcode.cli._identity_terms", return_value=([], [])):
            self.assertEqual(cli.main(["init", str(self.orig)]), 0)
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((cfg["comments"], cfg["strings"], cfg["build_names"]), ("hide", "scrub", "rename"))
        line = [l for l in out.getvalue().splitlines() if l.startswith("defaults:")]
        self.assertEqual(len(line), 1, out.getvalue())
        self.assertIn('"comments": "scrub"', line[0])
        self.assertIn('"strings": "hide"', line[0])
        self.assertIn("behave differently at runtime", line[0])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["init", str(self.orig)])                  # already there: not changed, no defaults line
        self.assertNotIn("defaults:", out.getvalue())

    def test_an_existing_config_keeps_its_values(self):
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(
            json.dumps({"comments": "scrub", "build_names": "keep"}), encoding="utf-8")
        p = Project(self.orig, self.tmp / "twin")
        self.assertEqual((p.cfg["comments"], p.cfg["build_names"]), ("scrub", "keep"))
        p.export()
        self.assertIn("falcon_selftest", (self.tmp / "twin" / "Makefile").read_text(encoding="utf-8"))

    def test_falcon_with_the_new_defaults(self):
        """The README walkthrough: the default twin hides the comments and renames the Makefile target; the
        strings scrub keeps still say Falcon, so check fails; strings hide (or leak_allow) is the fix."""
        Project(self.orig, self.tmp / "twin").export()
        make = (self.tmp / "twin" / "Makefile").read_text(encoding="utf-8")
        self.assertNotIn("falcon", make.lower())
        rep = Project(self.orig).check(compile_check=False)
        self.assertFalse(rep.ok)
        self.assertEqual({k for _, _, found in rep.leak_items for k, _ in found}, {"name part"})
        self.assertEqual({rel for rel, _, _ in rep.leak_items}, {"src/main.c"})
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"strings": "hide"}), encoding="utf-8")
        Project(self.orig).export()
        rep = Project(self.orig).check(compile_check=False)
        self.assertEqual((rep.leaks, rep.roundtrip_failures), ([], []))
        self.assertTrue(rep.ok)

    def test_check_says_how_to_switch_back_when_the_renamed_twin_fails(self):
        from unittest import mock
        from doppelcode.project import CheckReport
        Project(self.orig, self.tmp / "twin").export()
        fake = CheckReport()
        fake.c_files, fake.compiled, fake.compiler = 2, 2, "gcc"
        fake.compile_errors = ["src/main.c: error: 'w_0002' undeclared"]
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("doppelcode.project.Project.check", return_value=fake):
            cli.main(["check", str(self.orig)])
        self.assertIn('switch back with "build_names": "keep"', out.getvalue())

if __name__ == "__main__":
    unittest.main()
