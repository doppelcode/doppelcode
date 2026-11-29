"""DoppelCode (then cobf) 0.6.4: twins build with the project's own build system (Build_and_Release_Prep_Request, part A)."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import headers  # noqa: E402
from doppelcode.project import Project  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_064_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str | bytes], config: dict) -> tuple[Path, Path]:
        orig, twin = self.tmp / "p", self.tmp / "p_twin"
        for rel, text in files.items():
            (orig / rel).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                (orig / rel).write_bytes(text)
            else:
                (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps(config))
        Project(orig, twin).export()
        return orig, twin

    def twin_text(self, twin: Path, suffix: str) -> str:
        return next(p for p in twin.rglob("*") if p.is_file() and p.name.endswith(suffix)).read_text(encoding="utf-8")


C_SRC = '#include "config.h"\n#define USE_FAST 1\n#define MATCH 3\nint fast_gain(void) { return USE_FAST + MATCH; }\n'


class TemplateFileTests(Base):
    """A1: build templates and packaging files are in the twin, names translated, restored, leak-scanned."""

    def test_templates_and_packaging(self):
        files = {"gain.c": C_SRC,
                 "cmake/config.h.cmake.in": "/* generated */\n#cmakedefine USE_FAST\n#define VERSION \"@V@\"\n",
                 "cmake/GainConfig.cmake.in": "# exported\nset(GAIN_FAST @USE_FAST@)\n",
                 "gain.pc.in": "Name: gain\nCflags: -DUSE_FAST\n",
                 "pyproject.toml": '[project]\nname = "gaintools"\n', "setup.cfg": "[metadata]\nname = gaintools\n",
                 "MANIFEST.in": "include gain.c\n", "requirements-dev.txt": "pytest\n"}
        orig, twin = self.project(files, {"comments": "hide"})
        names = {p.relative_to(twin).as_posix() for p in twin.rglob("*") if p.is_file()}
        for wanted in ("pyproject.toml", "setup.cfg", "MANIFEST.in", "requirements-dev.txt"):
            self.assertIn(wanted, names)
        self.assertTrue(any(n.endswith(".h.cmake.in") for n in names), names)
        self.assertTrue(any(n.endswith("Config.cmake.in") for n in names), names)
        header = self.twin_text(twin, ".h.cmake.in")
        self.assertRegex(header, r"#cmakedefine M_\d{4}")            # a C header template: the macro renamed,
        self.assertNotIn("generated", header)                         # the comment hidden, the directive kept
        self.assertRegex(self.twin_text(twin, ".pc.in"), r"-DM_\d{4}")
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])


class CMakeKeywordTests(Base):
    """A2: CMake's own words are never renamed; -DNAME / -UNAME rename NAME like the code."""

    def test_keywords_and_defines(self):
        cmake = ("cmake_minimum_required(VERSION 3.10)\nproject(gain C)\n"
                 'file(STRINGS "${CMAKE_CURRENT_SOURCE_DIR}/gain.c" _v REGEX "MATCH")\n'
                 'string(REGEX MATCH "[0-9]+" _n "${_v}")\nlist(APPEND GAIN_SRC gain.c)\n'
                 "add_library(gain STATIC ${GAIN_SRC})\ntarget_compile_definitions(gain PRIVATE USE_FAST)\n"
                 "add_definitions(-DUSE_FAST -UMATCH)\nset(GAIN_X ON PARENT_SCOPE)\n")
        orig, twin = self.project({"gain.c": C_SRC, "CMakeLists.txt": cmake}, {})
        text = (twin / "CMakeLists.txt").read_text(encoding="utf-8")
        for word in ("string(REGEX MATCH", "list(APPEND", "STATIC", "PRIVATE", "PARENT_SCOPE", "VERSION 3.10",
                     "CMAKE_CURRENT_SOURCE_DIR"):
            self.assertIn(word, text)
        self.assertRegex(text, r"add_definitions\(-DM_\d{4} -UM_\d{4}\)")   # -D / -U: the code's macros
        self.assertNotIn("-DUSE_FAST", text)
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])


class ScrubStringTests(Base):
    """A3: strings "scrub" does not rename a word that only matches a file or folder name."""

    def test_protocol_strings_unchanged(self):
        files = {"server.py": ('import os\n\n\ndef reply():\n    open(os.path.join("HTTP", "verifiedserver.dat"))\n'
                               '    return b"HTTP/1.1 200 Ok", b"verifiedserver", "HTTP/verifiedserver.dat", '
                               '"HTTP/notes.txt"\n'),
                 "HTTP/verifiedserver.dat": "x\n", "HTTP/notes.txt": "y\n"}
        orig, twin = self.project(files, {"strings": "scrub", "data_files": "copy"})
        text = next(twin.rglob("*.py")).read_text(encoding="utf-8")
        self.assertIn('b"HTTP/1.1 200 Ok"', text)
        self.assertIn('b"verifiedserver"', text)
        self.assertNotIn('"HTTP/verifiedserver.dat"', text)              # a data file: renamed with it
        for path in __import__("re").findall(r'"(\w+/\w+\.(?:dat|txt))"', text):
            self.assertTrue((twin / path).is_file(), path)                # every path points at the twin's file
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))


class TokenPastingTests(Base):
    """A4: names built with ## get the pasted aliases, so the twin compiles."""

    SRC = ("#include <stddef.h>\n#define TABLE(stem) { mixer_ ## stem ## _gain, sizeof(mixer_ ## stem ## _data) }\n"
           "#define FAST(name) name ## _fast\nstatic const int mixer_foa_gain = 3;\n"
           "static const short mixer_foa_data[4] = {1, 2, 3, 4};\nstruct entry { int gain; size_t size; };\n"
           "static const struct entry table[1] = { TABLE(foa) };\nint blend(int x) { return x * 2; }\n"
           "int blend_fast(int x) { return x << 1; }\nint run(int x) { return FAST(blend)(x) + table[0].gain; }\n")

    @unittest.skipUnless(headers.find_compiler(None), "no C compiler")
    def test_twin_compiles(self):
        orig, twin = self.project({"mix.c": self.SRC}, {})
        text = next(twin.glob("*.c")).read_text(encoding="utf-8")
        self.assertNotIn("mixer_foa_gain", text)
        rep = Project(orig).check(compile_check=True, objects=True)
        self.assertEqual((rep.compile_errors, rep.objects_differ, rep.roundtrip_failures), ([], [], []))


class ComputedPathTests(Base):
    """A5: check warns about ${VAR}.c in build files; rename_files: false keeps file names."""

    FILES = {"vla.c": "int vla_ok(int n) { int a[n]; return sizeof a; }\n",
             "CMakeLists.txt": "set(FEATURE vla)\ntry_compile(R ${CMAKE_BINARY_DIR} ${CMAKE_CURRENT_LIST_DIR}/${FEATURE}.c)\n"}

    def test_warning(self):
        orig, _ = self.project(self.FILES, {"rename_files": True})       # explicit: the automatic default is off
        self.assertTrue(any("build a file name from a variable" in w and "CMakeLists.txt" in w
                            for w in Project(orig).check(compile_check=False).warnings))

    def test_rename_files_false(self):
        orig, twin = self.project(self.FILES, {"rename_files": False})
        self.assertTrue((twin / "vla.c").is_file())
        self.assertRegex((twin / "vla.c").read_text(encoding="utf-8"), r"int fn_\d{4}\(")
        self.assertFalse([w for w in Project(orig).check(compile_check=False).warnings if "variable" in w])


class PackageResourceTests(Base):
    """A6: non-code files inside Python packages are copied where the package goes (data_files: copy)."""

    def test_resource_copied(self):
        files = {"tones/__init__.py": "", "tones/intervals.py": (
                     "import importlib.resources\n\n\ndef load():\n"
                     '    return importlib.resources.files("tones").joinpath("intervals.msgpack").read_bytes()\n'),
                 "tones/intervals.msgpack": b"\x81\xa1a\x01"}
        orig, twin = self.project(files, {"data_files": "copy"})
        res = [p for p in twin.rglob("*.msgpack")]
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].read_bytes(), b"\x81\xa1a\x01")
        mod = next(p for p in res[0].parent.glob("*.py") if p.name != "__init__.py")
        self.assertIn(f'"{res[0].name}"', mod.read_text(encoding="utf-8"))   # the code names it as it is
        self.assertEqual(Project(orig).pending_twin_changes(), [])


class BuildFileShapeTests(Base):
    """Found while building the libopus / curl / librosa twins with their own build systems."""

    def test_build_files_keep_their_tool_words(self):
        cmake = ('add_subdirectory(cmdline-opts)\nset(_c "\n  #include <stdio.h>\n  int main(void) { return 0; }")\n'
                 'add_compile_options(-Wwrite-strings -fno-strings)\nconfigure_file(strings.pc.in strings.pc)\n'
                 'string(REGEX REPLACE "\\\\$\\\\(([a-z]*)\\\\)" "${\\\\1}" _t "${_t}")\n'
                 'check_type_size("long" SIZEOF_LONG)\n')
        files = {"strings.c": "#include <stdio.h>\nint strings(void) { return SIZEOF_LONG; }\n",
                 "strings.pc.in": "Name: strings\n", "cmdline-opts/a.c": "int opts_a(void) { return 1; }\n",
                 "cfg.h.cmake": "#cmakedefine SIZEOF_LONG ${SIZEOF_LONG}\n${SIZEOF_LONG_CODE}\n",
                 "CMakeLists.txt": cmake,
                 "pyproject.toml": '[build-system]\nrequires = ["setuptools"]\n[project]\nname = "strings"\n'}
        orig, twin = self.project(files, {"rename_files": False})
        cm = (twin / "CMakeLists.txt").read_text(encoding="utf-8")
        for kept in ("add_subdirectory(cmdline-opts)", "#include <stdio.h>", "-Wwrite-strings -fno-strings",
                     "configure_file(strings.pc.in strings.pc)", '"\\\\$\\\\(([a-z]*)\\\\)"'):
            self.assertIn(kept, cm)
        self.assertNotIn("_PATH_00", cm)                                   # a CMake regex is not a UNC path
        size = __import__("re").search(r'check_type_size\("long" (\w+_\d{4})\)', cm).group(1)
        tmpl = (twin / "cfg.h.cmake").read_text(encoding="utf-8")
        self.assertIn(f"#cmakedefine {size} ${{{size}}}", tmpl)            # a C header template, not CMake
        self.assertIn(f"${{{size}_CODE}}", tmpl)                           # SIZEOF_X_CODE follows SIZEOF_X
        py = (twin / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("[build-system]", py)
        self.assertIn("[project]", py)
        rep = Project(orig).check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])


class HiddenStringExceptionTests(Base):
    """strings: hide keeps what tools read back: version strings (curl CMake reads LIBCURL_VERSION from the
    header) and lists of names (pytest.mark.parametrize("A4,tuning", ...), namedtuple fields)."""

    def test_versions_and_name_lists(self):
        files = {"v.h": '#define TOOL_VERSION "8.23.1-DEV"\n#define TOOL_BANNER "Fast transfer tool"\n',
                 "t.py": ('import collections\nPair = collections.namedtuple("Pair", "low, high")\n\n\n'
                          'def scale(low, high):\n    return Pair(low, high), "A4,low,high", "Some prose here"\n')}
        orig, twin = self.project(files, {"strings": "hide"})
        h = next(twin.glob("*.h")).read_text(encoding="utf-8")
        self.assertIn('"8.23.1-DEV"', h)
        self.assertNotIn("Fast transfer", h)
        py = next(twin.glob("*.py")).read_text(encoding="utf-8")
        self.assertNotIn("Some prose", py)
        self.assertRegex(py, r'"A4,\w+,\w+"')
        self.assertNotRegex(py, r'"str_\d{4}", "str_\d{4}"\)')                 # the field list is not hidden
        rep = Project(orig).check(compile_check=True)
        self.assertEqual((rep.roundtrip_failures, rep.python_differ), ([], []))


class FormatPathTests(Base):
    """A7: "%s://" is not an absolute path."""

    def test_no_false_path(self):
        orig, _ = self.project({"u.c": '#include <stdio.h>\nvoid url(const char *s) { printf("%s://host\\n", s); }\n'},
                               {"strings": "keep"})
        self.assertFalse([l for l in Project(orig).check(compile_check=False).leaks if "absolute path" in l])


if __name__ == "__main__":
    unittest.main()
