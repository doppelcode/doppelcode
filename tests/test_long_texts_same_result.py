"""Searches that got slow on very long texts: they end in time now, and find exactly what they found before.

Each one needed four times the time for twice the text, so one long line in somebody else's file stalled export, check
or import for minutes. CASES holds, for each place, the search as it was and the search as it is now. Both must give
the same result - the same places, the same groups, the same output of the function - on every short text made of the
characters that matter, and on realistic samples.

ManyConstantsTests is about a loop, not a pattern: a C header with a few thousand named constants kept export busy for
minutes. It counts the work, not the seconds.
"""

from __future__ import annotations

import itertools
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import doppel_home, in_time  # noqa: E402,F401  (the run's temporary per-user folder)

from doppelcode import asmsafety, commentkeep, project, secretconst, strhide, translate, withhold  # noqa: E402

LONG = 200_000          # characters: the old searches needed from a minute to an hour for this

# ------------------------------------------------------------------------------------------ as it was
_ESC = r"\\(?:[0-7]{1,3}|x[0-9A-Fa-f]+|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)"
_FLAGS = r"[-+ #0]*(?:\*|\d+)?(?:\.(?:\*|\d+))?"
_CONV = r"(?:hh|h|ll|l|L|z|j|t|I64|I32|I)?[diouxXeEfgGcspnaA]"
OLD_SPEC = re.compile(_ESC + r"|%%|%(?:\d+\$|\([^()\n]*\))?" + _FLAGS + _CONV + r"|%" + _FLAGS + r"\Z"
                      r"|\{\{|\}\}|\$\{[^{}\n]*\}|\{[^{}\n]*\}", re.S)
OLD_LEGACY_SPEC = re.compile(_ESC + r"|%%|%" + _FLAGS + _CONV + r"|\{\{|\}\}|\{[^{}\n]*\}", re.S)
OLD_PRINTF = re.compile(r"%[-+ #0']*(?:\d+|\*)?(?:\.(?:\d+|\*))?(?:hh|h|ll|l|L|q|j|z|t|I64|I32)?"
                        r"[diouxXeEfFgGaAcspn%]")
OLD_NAMED = re.compile(r"(?<!%)(%\()([A-Za-z_]\w*)(?=\)[-+ #0]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[diouxXeEfFgGcrsa])")
OLD_TABLE = re.compile(r"(\w+)\s*(?:\[[^\]]*\])*\s*=\s*$")
OLD_CHAIN = re.compile(r"\w+(?:[ \t]*##[ \t]*\w+)+")
OLD_DECLARED = re.compile(r"([A-Za-z_]\w*)\s*(\(|\[[^\]]*\]\s*$|$)")
OLD_BLANK = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.DOTALL)
OLD_TRAILING = re.compile(r"[ \t]*(?://[ \t]*cmt_(?:\d{1,3}_)?\d{4,}|/\*[ \t]*cmt_(?:\d{1,3}_)?\d{4,}[ \t]*\*/)[ \t]*$")

# with one way only to match a space, so that it ends here; test_withheld_type_speed compares with the one it was
OLD_QUALIFIER =re.compile(r"(?:\w+\s*(?:<[^<>]*>\s*)?::\s*)+$")
OLD_NOT_TYPE = re.compile(r"\b(?:static|extern|inline|__inline|__inline__|__forceinline|_Noreturn|virtual|explicit|"
                          r"constexpr|consteval|friend|register|__declspec\s*\([^)]*\)|"
                          r"__attribute__\s*\(\(.*?\)\))\s*|\[\[.*?\]\]\s*|template\s*<[^{};]*?>\s*")
OLD_DEFINE = re.compile(r"^[ \t]*#[ \t]*define[ \t]+\w+\(([^)]*)\)((?:[^\n]*\\\r?\n)*[^\n]*)", re.M)
OLD_SUFFIX = re.compile(r"[uUlLfF]+$")
OLD_VERSION = re.compile(r"[vV]?\d+(?:\.\d+)+(?:[-+.~][0-9A-Za-z]+)*")
OLD_PY_DUMMY = re.compile(r"^(K_(?:\d{1,3}_)?\d{4,})\s*=\s*(.+?)\s*$", re.M)
OLD_C_DUMMY = re.compile(r"^#define (K_(?:\d{1,3}_)?\d{4,}) (.+?)\s*$", re.M)


def old_num_value(text: str) -> float | None:
    t = text.replace("_", "").replace("'", "")
    if t.lower().startswith("0x"):
        t = t.rstrip("uUlL")
        try:
            return float(int(t, 16))
        except ValueError:
            return None
    if t[-1:] in "jJ":
        return None
    t = OLD_SUFFIX.sub("", t)
    try:
        if re.fullmatch(r"0[0-7]+", t):
            return float(int(t, 8))
        if re.fullmatch(r"0[bB][01]+", t):
            return float(int(t, 2))
        if re.fullmatch(r"0[oO][0-7]+", t):
            return float(int(t, 8))
        return float(t)
    except ValueError:
        return None


def old_should_hide(body: str) -> bool:
    if re.fullmatch(r"__\w+__", body) or OLD_VERSION.fullmatch(body):
        return False
    return bool(strhide._WORD_RE.search(strhide.SPEC_RE.sub(" ", body)))


def old_spec_tokens(body: str, legacy: bool = False):
    spec_re = strhide._LEGACY_SPEC_RE if legacy else strhide.SPEC_RE
    i, n = 0, len(body)
    while i < n:
        if body.startswith(("{{", "}}"), i):
            yield body[i:i + 2]
            i += 2
            continue
        dollar = not legacy and body.startswith("${", i)
        if body[i] == "{" or dollar:
            k = i + 1 if dollar else i
            depth, j = 0, k
            while j < n:
                if body[j] == "{":
                    depth += 1
                elif body[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j < n:
                yield body[i:j + 1]
                i = j + 1
                continue
            i = k + 1
            continue
        m = spec_re.match(body, i)
        if m and m.end() > i and not m.group(0).startswith(("{", "${")):
            yield m.group(0)
            i = m.end()
            continue
        i += 1


def old_table_name(src: str) -> str | None:
    names = OLD_TABLE.findall(src)
    return names[-1] if names else None


def old_declared_name(stmt: str) -> str | None:
    stmt = stmt.split("=", 1)[0].strip()
    m = OLD_DECLARED.search(stmt)
    return None if not m or "(*" in stmt else m.group(1)


def shown(matches) -> list[tuple]:
    """Every match: its place, its groups and their places."""
    return [(m.span(), m.groups(), [m.span(i) for i in range(1, m.re.groups + 1)]) for m in matches]


def places(rx: re.Pattern, text: str) -> list[tuple]:
    return shown(rx.finditer(text))


# ---------------------------------------------------------------- place: (before, now, characters, samples)
SPECS = ["%05d", "%-08.3f", "%0*d", "%00000d", "%-+ #0012.5lld", "%000", "%0", "a %d b %s", "100%", "100% done",
         "%1$05d and %2$s", "%01$d", "%(rate)05.1f", "%(rate)s", "%%05d", "%\u0663d", "%0\u0663d", "%5 d", "%0.0f", "%.*f",
         "%0-5d", "%'0d", "{x:05d} ${y} {{z}}", "\\x05%05d\\n", "Total: %08", "%I64d %hhu %zu", "%05", "% 0 5d"]
CASES = {
    "strhide.SPEC_RE": (
        lambda t: places(OLD_SPEC, t), lambda t: places(strhide.SPEC_RE, t), "%05 .*-$d", SPECS),
    "strhide._LEGACY_SPEC_RE": (
        lambda t: places(OLD_LEGACY_SPEC, t), lambda t: places(strhide._LEGACY_SPEC_RE, t), "%05 .*-ld", SPECS),
    "secretconst.PRINTF_SPEC_RE": (
        lambda t: places(OLD_PRINTF, t), lambda t: places(secretconst.PRINTF_SPEC_RE, t), "%05 .*'ld", SPECS),
    "translate._NAMED_SPEC_RE": (
        lambda t: places(OLD_NAMED, t), lambda t: places(translate._NAMED_SPEC_RE, t),
        ["%(a)", "%", "(", ")", "a", "0", "5", ".", "*", "d"],
        [*SPECS, "%(a)000d", "%(a)05.2f %(b_2)s", "%%(a)05d", "%(a)", "%(a)\u0663d", "%(a)0*d"]),
    "secretconst.name_before": (
        old_table_name, lambda t: secretconst.name_before(t), "a0[]= \n",
        ["static const int taps[] = ", "TABLE = ", "int t[4][5] =", "t[N[1]] = ", "x = 1;\nint a [ 3 ]\n[2]\t= \n", "a b = ",
         "a[] b[ = ", "x == ", "[3] = ", "m[i] = n[j] = ", "a\u00e9[2]=", "t = {", "= ", "a[b] c[d][e] = ", "a]b[c]=", "a[[1]=",
         "a[1]b[2]=", "a [1] [2]=", "int 9lives[] = ", "a" * 50 + " " * 50 + "= ", "a" * 50 + " " * 50 + "x"]),
    "project._PASTE_CHAIN_RE": (
        lambda t: places(OLD_CHAIN, t), lambda t: places(project._PASTE_CHAIN_RE, t),
        ["a", "0", "_", " ", "\t", "#", "##", "("],
        ["#define J(a, b) a##b", "#define J(a, b) a ## _ ## b", "pre_ ##x\t## 9 + y##z", "a## b##", "## a", "a # b", "a###b",
         "x\u00e9##b", "f(a##1, 2##b)", "a ##\n b"]),
    "asmsafety._declared_name": (
        old_declared_name, lambda t: asmsafety._declared_name(t), ["a", "0", "[", "]", "(", "*", " ", "=", "\u00e9"],
        ["int counter", "int counter[16]", "int grid[4][5]", "extern void start(", "void (*handler)(int)", "int x = 5",
         "unsigned char buf [ 10 ] ", "int a[N], b", "9lives", "3a4b(", "\u00e9tat", "x\u00e9(", "int a[b[2]]", "a] b[1]",
         "int a[", "a[ b[ c]", "0(x", "", "[3]", "int f(int a[3])"]),
    "asmsafety._blank": (
        lambda t: OLD_BLANK.sub(" ", t), lambda t: asmsafety._blank(t), ["/", "*", '"', "'", "\\", "a", "\n"],
        ["int a; /* one */ int b; // two\nint c;", "/* one\ntwo */ x", "/* no end\nint a; // b\n\"c /* d\" 'e'", "a /*/ b */ c",
         "a /*/ b", "/**/", "/***/ x /*", '"/* no comment */" /* a */', "'\"' /* a", "// a /* b\nc */ d", "/* a // b */ c",
         '"a\\"b" "c', "/* a */ /* b", "x /* it's\n'y' */", "/* a \"b\n\" c", "url = \"http://x\"; /*", "*/ /* */ /*"]),
    "commentkeep.TRAILING_RE": (
        lambda t: places(OLD_TRAILING, t), lambda t: places(commentkeep.TRAILING_RE, t),
        [" ", "\t", "//", "/*", "*/", "cmt_0001", "a", "\n"],
        ["int a;  // cmt_0001", "int a;\t/* cmt_0002 */  ", "a \t //cmt_1_0003\t", "a // cmt_0001 b", "a // cmt_0001 // cmt_0002",
         "a /* cmt_0001 */ // cmt_0002 ", "    ", "a    ", "a // cmt_0001\n", "a  \n // cmt_0001", "a //\t cmt_00012", "// cmt_001",
         "a  /* cmt_0001", "x   y   // cmt_0001   "]),
    "withhold.cut_qualifier": (
        lambda t: OLD_QUALIFIER.sub("", t), lambda t: withhold.cut_qualifier(t), "a :<>\n",
        ["int ns::", "int a::b ::", "std::string T<int> ::", "std::vector<int> T <int> :: ", "Radio::", "ns::T",
         "const ns::T &", "a::<b>::", "a:::", "a::::b::", "a<b<c>>::", "a<b::c>::", "x\u00e9::", "9::", "a\t<\nb >\t::\n",
         "a<b>c::", "<b>::", "a b::c<d>::e::", ":: a::", "a::b", "T<a> <b>::"]),
    # one line, as return_type builds it: no new lines in these texts
    "withhold.cut_not_type": (
        lambda t: OLD_NOT_TYPE.sub("", t), lambda t: withhold.cut_not_type(t),
        ["[[", "]", "__attribute__((", ")", "__declspec (", "template<", ">", "static", " ", ";"],
        ["static inline int ", "[[nodiscard]] int ", "[[a]] [[b]]  int", "[[a [[b]] c]] int", "[[[a]]] x", "[[a] ] x", "[a[0]]",
         "__attribute__((noinline)) int", "__attribute__ ((format(printf, 1, 2))) int", "__attribute__((a(b))) x",
         "__attribute__((a) ) x", "__attribute__(a)) x", "__declspec(dllexport) int", "__declspec ( align(16) ) int",
         "__declspec(a", "template <typename T> T", "template<class A, class B = X<int>> A", "template<a;b> c",
         "template<a{b}> template<c> d", "mytemplate<a> b", "template a<b>", "__inline__ int", "__inline int", "staticfoo x",
         "nonstatic int", "a.static b", "extern \"C\" int", "[[a template<b> c", "template<[[a]]> b", "__attribute__((template<a>",
         "__declspec([[a]] b", "virtual~a", "\u00e9static x", "register\tint", "[[ __attribute__((a)) ]] b", "constexpr[[a]]b"]),
    "strhide._spec_tokens": (
        lambda t: [list(old_spec_tokens(t, x)) for x in (False, True)],
        lambda t: [list(strhide._spec_tokens(t, x)) for x in (False, True)], ["{", "}", "$", "a", "%d", "\\", "\n"],
        ["{a {b}", "{a{b}{c", "{{a}", "{{{a}}}", "}{", "{x:{w}} {", "${a{b}} ${c", "{a}}", "{ {{ {b}", "$${a}", "{'}'}",
         "\\{a}", "%{a}d", "{header:{width}} and {name + f'_{n}'}", "{a", "}}{{", "{}", "text {0} %5d {", "{a}{b{c}"]),
    "project._paste_defines": (
        lambda t: places(OLD_DEFINE, t), lambda t: shown(project._paste_defines(t)),
        ["#define f(", "a", ")", "\\\n", "\n", "##", " ", ","],
        ["#define J(a, b) a##b", "#define J(a, \\\n b) a ## _ \\\n ## b\nint x;", " # define K(a, \\\r\n b) a##b \\\r\n c\r\n",
         "#define J(a", "#define J(a\nint f(void);\n#define K(b) b##c\n", "#define J(a) x\n#define K(b", "#define J(a)",
         "#define J() x", "x #define J(a) b", "#define J (a) b", "#define A(x\n#define B(y\n#define C(z) z##1\n#define D(w",
         "#define J(a) \\\\\n b", "#define J(a) b\\"]),
    "secretconst.num_value": (
        old_num_value, lambda t: secretconst.num_value(t), "10fL.x\n'",
        ["1.0f", "145UL", "0x1bU", "017u", "0b101", "0o17l", "1_000", "2j", "1ff", "1fLx", "fff", "10f\n", "10f\n\n", "3e5f",
         "1f f", "\u0663f", "0xfful", "1'000u", ".5F"]),
    # a text shows which way it went only when it holds a word: a version stays, everything else with a word is hidden
    "strhide.should_hide": (
        old_should_hide, lambda t: strhide.should_hide(t), ["1", ".", "-", "ab", "v", "\u0663", "!"],
        ["8.23.1-DEV", "v1.2.3", "1.2.3.beta", "1.2.beta.4", "1.1ab", "1.1.1ab", "1.2-rc1.5", "V10.0~ab+cd", "1.2..3ab", "1.2.3-",
         "1.2.\u0663.4-ab", "1.2-ab.\u0663", "1.2.3 ab", "1.2.34ab.5", "1.2.3ab-4.5.6", "1.ab", "1.2.3-ab\n", "Version 1.2"]),
    "project._dummy_values, python": (
        lambda t: dict(OLD_PY_DUMMY.findall(t)), lambda t: project._dummy_values(t, "python"),
        ["K_0001", "=", " ", "\n", "1", "\t", "x"],
        ["K_0001 = 145\nK_0002 = 0.9  \n\n", "K_0001 =\n\n 5", "K_0001 = ", "K_0001 =", "K_0001 = \n \n", "K_1_0001 = [1, 2]  # x\r\n",
         "K_0001 = 1\x0b2 \x0c\n", "K_0001 == 5", " K_0001 = 5", "K_0001 = 1  2   3 \n", "K_00012=x", "# a\nK_0003 = -1.5e3\n"]),
    "project._dummy_values, c": (
        lambda t: dict(OLD_C_DUMMY.findall(t)), lambda t: project._dummy_values(t, "c"),
        ["#define K_0001", " ", "\n", "1", "\t", "x"],
        ["#define K_0001 145  \n#define K_0002 {1, 2}\r\n", "#define K_0001  ", "#define K_0001 ", "#define K_0001   5 ",
         "#define K_0001 \n 5", "#define K_1_0001 -0.5f\n\n\n#define K_0003 1", "#define  K_0001 5", "#define K_0001 1  2   3 \n"]),
}


def rows(parts, longest: int):
    """Every row of up to ``longest`` of these parts."""
    return ("".join(p) for n in range(longest + 1) for p in itertools.product(parts, repeat=n))


class SameResultTests(unittest.TestCase):
    def test_every_short_text_and_the_samples(self):
        for place, (before, now, parts, samples) in CASES.items():
            with self.subTest(place):
                hits = 0
                for text in itertools.chain(samples, (a + b for a in samples for b in samples), rows(parts, 5)):
                    old = before(text)
                    hits += bool(old)
                    if now(text) != old:
                        self.fail(f"{text!r}: before {old}, now {now(text)}")
                self.assertGreater(hits, 50)            # the comparison saw texts with a result


class LongTextTests(unittest.TestCase):
    def ends(self, want, module: str, function: str, *args) -> None:
        with self.subTest(f"{module}.{function}"):
            self.assertEqual(in_time.call(module, function, *args), [want])

    def test_format_specifiers_with_a_long_row_of_zeros(self):
        zeros = "%" + "0" * LONG + "!"
        self.ends(False, "strhide", "should_hide", zeros)
        self.ends("", "strhide", "skeleton", zeros, False, '"', False, True)
        self.ends([], "secretconst", "format_spans", zeros)
        self.ends([], "translate", "_NAMED_SPEC_RE.findall", "%(a)" + zeros[1:])

    def test_a_table_after_long_text(self):
        table = "static const int taps[] = {17, 29, 43, 61, 83, 101, 131, 163, 197};\n"
        for name, text in {"a long word": f'const char *d = "{"a" * LONG}";\n',
                           "a long word and many spaces": "int " + "a" * 2000 + " " * (LONG // 4) + ";\n",
                           "brackets with one end": "/* " + "a[" * (LONG // 2) + "] x */\n"}.items():
            with self.subTest(name):
                got = in_time.call("secretconst", "suggest", text + table, "a.c", "c")
                self.assertIsNotNone(got, "suggest did not end")
                self.assertIn((2, "table of 9 numbers", "taps"), [(c["line"], c["text"], c["symbol"]) for c in got[0]])

    def test_names_in_c_sources(self):
        self.ends([], "project", "_PASTE_CHAIN_RE.findall", "a" * LONG)
        for text in ("a0" * (LONG // 2) + " !", "a[" * (LONG // 2), "a[" * (LONG // 2) + "] x ]"):
            self.ends(None, "asmsafety", "_declared_name", text)

    def test_braces_without_an_end(self):
        self.ends("", "strhide", "skeleton", "{a" * (LONG // 2))
        self.ends(" {b}", "strhide", "skeleton", "{a" * (LONG // 2) + "{b}")      # one with an end is still found

    def test_macros_without_an_end(self):
        """The macro with an end is found. The rest of the file is one match without a text, which _paste_defines leaves
        out (the comparison above has short texts of both kinds)."""
        one = "#define a(x ## y\n"
        self.ends([["a", " a##b"], [(one * 30_000)[len("#define a("):], ""]],
                  "project", "_PASTE_DEFINE_RE.findall", "#define J(a) a##b\n" + one * 30_000)

    def test_comments_without_an_end(self):
        self.ends([], "asmsafety", "unlinked_names", ["int x;\n" + "/* " * LONG], {})

    def test_a_line_with_many_blanks(self):
        line = "int a;" + " " * LONG + "b;"
        self.ends(line, "commentkeep", "TRAILING_RE.sub", "", line)

    def test_a_long_number_and_a_long_version(self):
        self.ends(None, "secretconst", "num_value", "1" + "f" * LONG + "x")
        self.ends(False, "strhide", "should_hide", "1" + ".1" * (LONG // 2) + "!")

    def test_import_ends_when_a_file_of_dummy_values_has_a_long_row_of_blanks(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_long_")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        orig, twin = tmp / "proj", tmp / "twin"
        (orig / ".doppel").mkdir(parents=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps({"secret_values": ["3.3", "0.9731"]}), encoding="utf-8")
        (orig / "falcon.py").write_text("def falcon_read(x):\n    return x > 3.3\n", encoding="utf-8")
        (orig / "falcon.c").write_text("float falcon_read(void)\n{\n    return 0.9731f;\n}\n", encoding="utf-8")
        self.assertIsNotNone(in_time.command("export", orig, "--out", twin))
        files = {p.suffix: p for p in twin.rglob("doppel_secrets.*")}
        self.assertEqual(sorted(files), [".h", ".py"])
        for kind, start in ((".py", "K_9001 = 1"), (".h", "#define K_9001 1")):
            with self.subTest(kind):
                before = files[kind].read_bytes()
                files[kind].write_bytes(before + f"\n{start}{' ' * LONG}2\n".encode())
                got = in_time.command("import", orig, "--dry-run")
                files[kind].write_bytes(before)
                self.assertIsNotNone(got, "import did not end")
                self.assertIn("requested: K_9001", got[1])

    def test_export_and_check_end(self):
        """Default settings: a C file with a macro on a very long word, a very long name and comments without an end."""
        tmp = Path(tempfile.mkdtemp(prefix="doppel_long_")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        orig, twin = tmp / "proj", tmp / "twin"
        (orig / ".doppel").mkdir(parents=True)
        (orig / ".doppel" / "config.json").write_text(json.dumps({}), encoding="utf-8")
        (orig / "main.c").write_text("#define JOIN(a, b) a##b " + "a" * 60_000 + "\nint falcon_read(void)\n{\n    return 0;\n}\n"
                                     "int " + "b0" * 30_000 + " !;\n" + "/* " * 60_000 + "\n", encoding="utf-8")
        got = in_time.command("export", orig, "--out", twin)
        self.assertIsNotNone(got, "export did not end")
        self.assertTrue(list(twin.rglob("*.c")), got[1])
        self.assertIsNotNone(in_time.command("check", orig, "--no-compile"), "check did not end")


class Source(str):
    """A source text that counts how often it is split into lines."""
    splits = 0

    def splitlines(self, *args):
        self.splits += 1
        return super().splitlines(*args)


class ManyConstantsTests(unittest.TestCase):
    """The search for constants whose name suggests a tuned value; export makes it at its end."""

    def work(self, n: int) -> tuple[int, int]:
        """(how often the file was split into lines, how many searches were made) for a header with n constants."""
        src = Source("".join(f"#define FALCON_GAIN_{i:03} 0.{1000 + i}\n" for i in range(n)))
        search, calls = re.search, []
        with mock.patch.object(re, "search", side_effect=lambda *a, **k: calls.append(1) or search(*a, **k)):
            found = secretconst.suggest(src, "gains.h", "c")
        self.assertEqual({(c.line, c.text): c.symbol for c in found},
                         {(i + 1, f"0.{1000 + i}"): f"FALCON_GAIN_{i:03}" for i in range(n)})
        return src.splits, len(calls)

    def test_twice_the_constants_is_about_twice_the_work(self):
        (few_splits, few), (many_splits, many) = self.work(40), self.work(80)
        self.assertEqual((few_splits, many_splits), (1, 1))
        self.assertLess(many, 3 * few + 10)

    def test_the_first_such_name_of_a_line_is_taken(self):
        """Two such names on one line: before, it was the one or the other, another one in every run."""
        src = "".join(f"#define GAIN_{i:02} (ALPHA_{i:02} * 0.{1000 + i})\n" for i in range(20))
        self.assertEqual([c.symbol for c in secretconst.suggest(src, "gains.h", "c")], [f"GAIN_{i:02}" for i in range(20)])


if __name__ == "__main__":
    unittest.main()
