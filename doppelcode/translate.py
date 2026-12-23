"""Forward (obfuscate) and reverse (restore) translation of file contents and paths."""

from __future__ import annotations

import re

from . import lexer, strhide
from .lexer import CHAR, COMMENT, HEADER, IDENT, PUNCT, STRING, TEXT_DIRECTIVES

WORD_RE = re.compile(r"\w+")
# A generated name (fn_0005, mod_0001, ...) used as part of a longer word the AI coined:
# fn_0005_checked, test_v_0014. Generated names end in 4 digits and never occur in the
# original, so a non-digit right after them is always a boundary.
_NAME_LIST_RE = re.compile(r"\s*[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)+\s*")
_DOTTED_RE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
# 0.7.0b12: a Python named %-specifier ("%(rate)d"); its key names a dict key, a keyword argument or a local
# (the flags take every leading 0, so a width never starts with one: a long row of zeros was split in every way)
_NAMED_SPEC_RE = re.compile(r"(?<!%)(%\()([A-Za-z_]\w*)"
                            r"(?=\)[-+ #0]*(?:\*|(?!0)\d+)?(?:\.(?:\*|\d+))?[diouxXeEfFgGcrsa])")
COINED_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]+_(?:\d{1,3}_)?\d{4,})(?!\d)")
# Hidden comments: the twin holds "// cmt_0007" or "/* cmt_0007 */"; the vault holds the text.
_FIELD_IDENT_RE = re.compile(r"(?<![\w$])[A-Za-z_]\w*")


def interpolated(token: str, lang: str) -> bool:
    """f"{x}" (Python), $"{x}" (C#), `${x}` (JS / TS): the braces contain code."""
    if lang == "python":
        pre = re.match(r"[A-Za-z]*", token).group(0)
        return "f" in pre.lower()
    if lang == "csharp":
        return token.startswith(("$", "@$"))
    if lang in ("javascript", "typescript"):
        return token.startswith("`") and "${" in token
    return False


def _split_field(field: str) -> int:
    """Where the code of an f-string field ends: the first top-level '!' conversion or ':' format spec
    (not '!=' / ':='), outside nested brackets and quotes."""
    depth, quote, i = 0, "", 0
    while i < len(field):
        c = field[i]
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth == 0 and c in "!:" and field[i + 1:i + 2] != "=":
            return i
        i += 1
    return len(field)


def map_fields(token: str, lang: str, fn, num_fn=None) -> str:
    """Apply ``fn`` to every identifier inside the code fields of an interpolated literal; ``num_fn``
    (Python: secret constants) to the numbers in the code part of a field, never in its format spec."""
    js = lang in ("javascript", "typescript")
    out, i, n = [], 0, len(token)
    while i < n:
        c = token[i]
        if not js and token.startswith(("{{", "}}"), i):          # escaped brace
            out.append(token[i:i + 2])
            i += 2
            continue
        start = token.startswith("${", i) if js else c == "{"
        if not start:
            out.append(c)
            i += 1
            continue
        j = i + (2 if js else 1)
        depth = 1
        while j < n and depth:
            if token[j] in "{[(":
                depth += 1
            elif token[j] in "}])":
                depth -= 1
            j += 1
        head = 2 if js else 1
        field = token[i + head:j - 1] if depth == 0 else token[i + head:j]
        tail = ""
        if num_fn is not None:
            cut = _split_field(field)
            field, tail = num_fn(field[:cut]), field[cut:]
        out.append(token[i:i + head] + _FIELD_IDENT_RE.sub(lambda m: fn(m.group(0)), field) + tail
                   + ("}" if depth == 0 else ""))
        i = j
    return "".join(out)


# Calls that look code up by a name given as a string: that string must be renamed with the code.
_BY_NAME_SECOND = {"getattr", "hasattr", "setattr", "delattr", "dlsym", "GetProcAddress"}     # f(obj, "name")
_BY_NAME_FIRST = {"attrgetter", "methodcaller", "GetMethod", "GetProperty", "GetField", "GetMember",
                  "GetEvent", "GetNestedType", "getMethod", "getField", "getDeclaredMethod",
                  "getDeclaredField", "getConstructor"}                                          # f("name")


COMMENT_PREFIX = "cmt_"
STRING_PREFIX = "str_"
STRING_ID_RE = re.compile(r"(?<![A-Za-z0-9_])str_(?:\d{1,3}_)?\d{4,}(?!\d)")
COMMENT_ID_RE = re.compile(r"(?<![A-Za-z0-9_])cmt_(?:\d{1,3}_)?\d{4,}(?!\d)")
PLACEHOLDER_RE = re.compile(r"//\s*(cmt_(?:\d{1,3}_)?\d{4,})\s*|/\*\s*(cmt_(?:\d{1,3}_)?\d{4,})\s*\*/|#\s*(cmt_(?:\d{1,3}_)?\d{4,})\s*")


def comment_placeholder(cid: str, original: str) -> str:
    """Placeholder in the file's own comment syntax, with the same number of lines as the original
    (keeps __LINE__ and diffs aligned)."""
    newlines = original.count("\n")
    if original.startswith("<#"):                 # a PowerShell block comment (0.7.0b11)
        return f"<# {cid}" + "\n" * newlines + " #>"
    if original.startswith("<!--"):               # a Markdown (HTML) comment (0.7.0b12)
        return f"<!-- {cid}" + "\n" * newlines + " -->"
    if original.startswith("#"):                  # Python, Makefile, CMake, scripts: line comments only
        return f"# {cid}"
    if original[:3].lower() == "rem":             # batch (0.7.0b11): REM keeps its spelling
        return f"{original[:3]} {cid}"
    if original.startswith("::"):
        return f":: {cid}"
    if original.startswith("dnl"):               # m4 (configure.ac, 0.7.0b12)
        return f"dnl {cid}"
    if original.startswith("//") and not newlines:
        return f"// {cid}"
    return f"/* {cid}" + "\n" * newlines + " */"


OUTPUT_C = frozenset({"printf", "fprintf", "puts", "fputs", "perror"})
OUTPUT_PY_LOG = frozenset({"debug", "info", "warning", "warn", "error", "critical", "exception", "log"})
_BUILD_PLACEHOLDER_RE = re.compile(r"(#|::|(?<!\w)(?i:rem)|(?<!\w)dnl)[ \t]*(cmt_(?:\d{1,3}_)?\d{4,})(?!\d)")
_BLOCK_PLACEHOLDER_RE = re.compile(r"<#[ \t]*(cmt_(?:\d{1,3}_)?\d{4,})(?!\d)[ \t]*(?:\r?\n[ \t]*)*#>")
_HTML_PLACEHOLDER_RE = re.compile(r"<!--[ \t]*(cmt_(?:\d{1,3}_)?\d{4,})(?!\d)[ \t]*(?:\r?\n[ \t]*)*-->")
_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
# Parts too common in code to say anything about a project.
_COMMON_PARTS = {
    "data", "size", "buffer", "count", "index", "length", "init", "read", "write", "test", "main", "file",
    "name", "value", "values", "error", "status", "result", "input", "output", "start", "stop", "open",
    "close", "list", "table", "type", "flag", "flags", "mode", "temp", "next", "last", "first", "info",
    "config", "state", "context", "param", "params", "check", "build", "clean", "target", "source",
    "include", "debug", "release", "make", "path", "string", "number", "char", "byte", "bytes", "bits",
    "uint", "float", "double", "long", "short", "self", "print", "format", "line", "item", "items", "default",
    "handle", "update", "reset", "get", "set", "with", "from", "into", "self", "none", "true", "false",
    # build and command-line words (CMakeLists.txt, CI files, configure options): every project has them
    "cmake", "version", "versions", "option", "options", "enable", "enabled", "disable", "disabled", "feature",
    "features", "tests", "testing", "install", "library", "libs", "static", "shared", "define", "defines",
    "platform", "compiler", "linker", "project", "package", "support", "example", "examples", "command",
    "script", "workflow", "verbose", "required", "optional", "found", "files", "dirs", "directory", "version",
    "sources", "headers", "private", "public", "interface", "have", "fixed", "supported", "current", "group",
    "system", "generic", "common", "utils", "util", "tools", "host", "arch", "native",
}


# Build files (CMakeLists.txt, *.cmake, Makefile, *.mk): the build language's own words are never renamed,
# even when a project identifier has the same spelling (an audio codec: a Python variable 'endif' turned every CMake
# 'endif()' into 'v_0056()'). Commands are the words written as 'name(' at the start of a statement.
BUILD_KEYWORDS = {
    "if", "else", "elseif", "endif", "foreach", "endforeach", "while", "endwhile", "function", "endfunction",
    "macro", "endmacro", "block", "endblock", "return", "break", "continue", "set", "unset", "option",
    "include", "ifeq", "ifneq", "ifdef", "ifndef", "define", "endef", "export", "unexport", "override",
    "vpath", "sinclude", "private", "undefine",
}
# a command starts a statement: 'if(', 'string(' at the start of a line (or after ';'); a 'NAME(' inside a
# quoted regex is not one (a large C project: "#define LIB_VERSION( |_NUM )")
_BUILD_CMD_RE = re.compile(r"(?:^|;)[ \t]*([A-Za-z_]\w*)(?=[ \t]*\()", re.M)


# -DNAME / -UNAME in build files (compiler flags): NAME is the code's macro, renamed with it
# A file name in a build file (configure.ac, codec.pc.in, include/lib/libver.h): translated as a path, like
# the file is named in the twin - not word by word (an audio codec: configure.ac became file_0165.ac)
_DFLAG_RE = re.compile(r"(?<![\w-])-[DU](?P<d>[A-Za-z_]\w*)|\w+")
_BUILD_EXTS = ("c|cc|cpp|cxx|h|hh|hpp|hxx|in|am|ac|mk|cmake|txt|py|pc|def|rc|s|S|asm|json|ld|map|inc|m4|sh|bat|"
               "ps1|toml|cfg|ini|yml|yaml")
BUILD_WORD_RE = re.compile(r"(?<![\w.\-$])(?P<p>[A-Za-z0-9_][\w\-./]*\.(?:%s)(?:\.(?:%s))*)(?![\w\-])"
                           r"|(?<![\w-])-[DU](?P<d>[A-Za-z_]\w*)"
                           # a compiler / tool option ('-Wwrite-strings', '-fno-common', '--enable-x'): the tool's
                           r"|(?P<o>(?<![\w-])--?[A-Za-z][\w\-+=.,:]*)"
                           r"|(?<![\w\-])(?P<h>[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+)(?![\w\-])"
                           r"|\w+" % (_BUILD_EXTS, _BUILD_EXTS))


TEXT_WORD_RE = re.compile(r"(?<![\w.\-$])(?P<p>[A-Za-z0-9_][\w\-./]*\.(?:%s)(?:\.(?:%s))*)(?![\w\-])"
                          r"|(?<![\w-])-[DU](?P<d>[A-Za-z_]\w*)|\w+" % (_BUILD_EXTS, _BUILD_EXTS))


def build_language_words(s: str, cmake: bool = False) -> set[int]:
    """Start offsets of the words in a build-file text that belong to the build language. CMake files: every
    CMake command, keyword, built-in variable and property (cmake_words), e.g. string(REGEX MATCH ...)."""
    cmds = {m.start(1) for m in _BUILD_CMD_RE.finditer(s)}
    if cmake:
        from .cmake_words import COMMANDS, WORDS
        return cmds | {m.start() for m in WORD_RE.finditer(s)
                       if m.group(0) in WORDS or m.group(0).lower() in COMMANDS or m.group(0).lower() in BUILD_KEYWORDS
                       or m.group(0).startswith("CMAKE_")}
    return cmds | {m.start() for m in WORD_RE.finditer(s) if m.group(0).lower() in BUILD_KEYWORDS}


def word_parts(word: str) -> set[str]:
    """'falcon_selftest' -> {'falcon', 'selftest'}; 'FalconAesContext' -> {'falcon', 'aes', 'context'}."""
    return {p.lower() for chunk in word.split("_") for p in _PART_RE.findall(chunk)}


def name_parts(names) -> set[str]:
    """Distinctive parts of the project's renamed names: 4+ letters, not common code words, and used in
    at least two different names (so 'falcon' from falcon_encrypt_block and FalconAesContext)."""
    seen: dict[str, int] = {}
    for n in names:
        for p in word_parts(n):
            if len(p) >= 4 and p not in _COMMON_PARTS:
                seen[p] = seen.get(p, 0) + 1
    return {p for p, c in seen.items() if c >= 2}


def build_comment_start(line: str) -> int:
    """Index of the '#' comment in a Makefile / CMake line, or -1 (skips '\\#' and '#' inside quotes)."""
    return build_comment_scan(line)[0]


def build_comment_scan(line: str, quote: str = "", quotes: str = "\"'") -> tuple[int, str]:
    """(index of the '#' comment or -1, the quote still open at the end of the line). ``quote``: a string
    opened on an earlier line - CMake strings span lines, and '#include <x.h>' inside one is not a comment
    (a large C project's CMake/OtherTests.cmake). CMake quotes only with '"'."""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote and (i == 0 or line[i - 1] != "\\"):
                quote = ""
        elif ch in quotes:
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] != "\\"):
            return i, ""
    return -1, quote


def comment_body(original: str) -> str:
    if original.startswith("/*"):
        body = original[2:-2]
    else:
        body = original[1:] if original.startswith("#") else original[2:]
    return body.strip()


class Translator:
    """One direction of the mapping.

    words: word -> word (identifiers, file stems, extra words), applied to code and text.
    stems: subset of ``words`` keys that are file stems, used for paths and #include.
    dirs:  directory name -> directory name.
    """

    def __init__(self, words: dict[str, str], stems: set[str], dirs: dict[str, str],
                 scrub_comments: bool = True, scrub_strings: bool = True, protect_text_directives: bool = True,
                 hide_comments: bool = False, comment_store: dict[str, str] | None = None, comment_alloc=None,
                 hide_strings: bool = False, string_store: dict[str, str] | None = None, string_alloc=None):
        self.words = words
        self.stems = stems
        self.dirs = dirs
        self.scrub_comments = scrub_comments
        # hide_comments (forward): replace every comment by a placeholder; comment_store maps
        # placeholder id -> original comment and is shared with the vault; comment_alloc() -> new id.
        self.hide_comments = hide_comments
        self.comment_store = comment_store if comment_store is not None else {}
        self.comment_alloc = comment_alloc
        self._comment_ids: dict[str, str] | None = None
        # hide_strings (forward): "Sample rate: %d Hz\n" -> "str_0002 %d\n" (see strhide.py)
        self.hide_strings = hide_strings
        self.string_store = string_store if string_store is not None else {}
        self.string_alloc = string_alloc
        self._string_ids: dict[str, str] | None = None
        self.scrub_strings = scrub_strings
        self.protect_text_directives = protect_text_directives

    def names_only(self) -> "Translator":
        """Same renaming, but strings and comments untouched: the twin as the compiler would see it if
        only names had changed - used to prove that renaming changes no machine code."""
        return Translator(self.words, self.stems, self.dirs, scrub_comments=False, scrub_strings=False,
                          protect_text_directives=self.protect_text_directives)

    def reversed(self) -> "Translator":
        """Inverse translator. Reverse always restores everything (policies only limit the forward pass)."""
        inv_words = {g: o for o, g in self.words.items()}
        inv_stems = {self.words[s] for s in self.stems if s in self.words}
        inv_dirs = {g: o for o, g in self.dirs.items()}
        tr = Translator(inv_words, inv_stems, inv_dirs, True, True, False, comment_store=self.comment_store,
                        string_store=self.string_store)
        tr.coined = True
        return tr

    coined = False  # reverse only: also restore generated names inside longer words and hidden comments
    # hide the string literals that are arguments of output-only calls even when strings are scrubbed or
    # kept (hide_output_strings): they only reach the screen, so hiding them does not change what the program does
    hide_output = False
    output_functions: frozenset[str] = frozenset()      # the project's own log macros (output_functions)

    def _output_call(self, stack: list[str], methods: list[bool], lang: str) -> bool:
        """The innermost open call is output only: C printf / fprintf / puts / fputs / perror, Python print and the
        logging methods (logging.info(...), logger.warning(...)), or one of output_functions. Never sprintf,
        snprintf or anything whose result is data."""
        if not stack or not stack[-1]:
            return False
        name = stack[-1]
        method = bool(methods) and methods[-1]
        if name in self.output_functions:
            return True
        if lang in ("c", "cpp"):
            return not method and name in OUTPUT_C
        if lang == "python":
            return (name == "print" and not method) or (method and name in OUTPUT_PY_LOG)
        return False

    def word(self, w: str) -> str:
        hit = self.words.get(w)
        if hit is not None:
            return hit
        if self.coined and "_" in w:
            words = self.words
            return COINED_RE.sub(lambda m: words.get(m.group(1), m.group(1)), w)
        if w.endswith("_CODE") and w[:-5] in self.words:
            # CMake check_type_size(T SIZEOF_X) also sets SIZEOF_X_CODE, which config templates use (a large C project)
            return self.words[w[:-5]] + "_CODE"
        return w

    # -- content ---------------------------------------------------------
    def text(self, s: str) -> str:
        if self.secret_text is not None:
            from .secretconst import sub_text_numbers
            s = sub_text_numbers(s, lambda m: self._secret_num(m.group(0)))
        # '-DUSE_FAST' (a compiler flag in a .pc.in, a CI file or a string) names the macro USE_FAST
        # a file name ("tool_setup.h" printed by a Perl helper) follows the file, like in build files
        return TEXT_WORD_RE.sub(lambda m: self._text_path(m.group("p")) if m.group("p")
                                else m.group(0)[:2] + self.word(m.group("d")) if m.group("d")
                                else self.word(m.group(0)), s)

    def build_text(self, s: str, cmake: bool = False) -> str:
        """Makefile / CMake: names renamed (not the build language's own words), and with comments "hide"
        every '#' comment -> '# cmt_0001'. Also the reverse direction (restore), with hide_comments off."""
        out = []
        quote = ""
        for line in s.splitlines(keepends=True):
            body = line.rstrip("\r\n")
            i, quote = build_comment_scan(body, quote, '"' if cmake else "\"'")
            if not self.hide_comments:
                i = -1
            if i < 0:
                out.append(self._build_code(line, cmake))
            else:
                out.append(self._build_code(body[:i], cmake) + self._hide_comment(body[i:]) + line[len(body):])
        return "".join(out)

    def _build_code(self, s: str, cmake: bool = False) -> str:
        if self.secret_text is not None:
            from .secretconst import sub_text_numbers
            s = sub_text_numbers(s, lambda m: self._secret_num(m.group(0)))
        keep = build_language_words(s, cmake)
        # A command the project defines itself (CMake function() / macro()) whose name build_names "rename"
        # gave a w_ alias: renamed at its calls too, as at its definition (0.7.0b10, an audio codec:
        # opus_supports_cpu_detection(...) stayed while function(w_0423 ...) was renamed)
        own_cmds = {m.start(1) for m in _BUILD_CMD_RE.finditer(s)       # forward: name -> w_; back: w_ -> name
                    if self.words.get(m.group(1), "").startswith("w_")
                    or (m.group(1).startswith("w_") and m.group(1) in self.words)}
        if own_cmds:
            from .cmake_words import COMMANDS
            own_cmds = {at for at in own_cmds if s[at:at + 64].split("(")[0].strip().lower() not in COMMANDS}

        def word(w: str, at: int) -> str:
            if (at in keep and at not in own_cmds) or w in self.build_keep:
                return w
            if w in self.path_words:                # a project file or folder name (examples list, subdir)
                return self._file_name(w) if w in self.stems else self.dirs.get(w, w)
            return self.word(w)

        def one(m: re.Match) -> str:
            if m.group("p"):
                return self._text_path(m.group("p"))
            if m.group("d"):
                return m.group(0)[:2] + self.word(m.group("d"))
            if m.group("o"):
                return m.group("o")
            if m.group("h"):                        # cmdline-opts, 10-at-a-time: a name, or words joined by '-'
                if m.group("h") in self.path_words or m.group("h") in self.build_keep:
                    return self.dirs.get(m.group("h"), m.group("h"))
                return WORD_RE.sub(lambda w: word(w.group(0), m.start() + w.start()), m.group("h"))
            return word(m.group(0), m.start())
        return BUILD_WORD_RE.sub(one, s)

    def restore_build_comments(self, s: str) -> str:
        """'# cmt_0001' (build files, scripts), 'REM cmt_0001' / ':: cmt_0001' (batch) and '<# cmt_0001 #>'
        (PowerShell blocks) and '<!-- cmt_0001 -->' (Markdown, 0.7.0b12) back to the comments they stand for; only
        when the stored comment has that form."""
        store = self.comment_store
        s = _BLOCK_PLACEHOLDER_RE.sub(
            lambda m: store[m.group(1)] if store.get(m.group(1), "").startswith("<#") else m.group(0), s)
        s = _HTML_PLACEHOLDER_RE.sub(
            lambda m: store[m.group(1)] if store.get(m.group(1), "").startswith("<!--") else m.group(0), s)

        def one(m: re.Match) -> str:
            orig = store.get(m.group(2), "")
            lead = m.group(1).lower()
            ok = orig.startswith("#") if lead == "#" else orig.lower().startswith(lead)
            return orig if ok else m.group(0)
        return _BUILD_PLACEHOLDER_RE.sub(one, s)

    def script_text(self, s: str, kind: str, rest=None) -> str:
        """A script file (scriptcomments.script_kind): names translated as in text(), and with comments "hide"
        its comments replaced by placeholders (0.7.0b11). The reverse is text() + restore_build_comments().
        ``rest``: how the text outside comments is translated (default text(); packaging files: path_text())."""
        rest = rest or self.text
        if not self.hide_comments:
            return rest(s)
        from .scriptcomments import comment_spans
        out, last = [], 0
        for a, b in comment_spans(s, kind):
            out.append(rest(s[last:a]))
            out.append(self._hide_comment(s[a:b]))
            last = b
        out.append(rest(s[last:]))
        return "".join(out)

    def c_source(self, src: str) -> str:
        return self.code_source(src, "c")

    # Secret constants (forward only): number text in comments / strings -> K_ alias, or None.
    secret_text = None
    secret_plan = None
    # this file's function bodies whose text also hides small secret-table elements (see
    # secretconst.local_small_values), and the values for the token being translated
    secret_spans = None
    _local_small = None
    library_keys: set[str] = frozenset()       # Python keys of library dicts: hide mode leaves them as they are
    # names of the project's files (first part) and folders: in build files they name files, not identifiers
    path_words: set[str] = frozenset()
    copied_names: set[str] = frozenset()      # names of the files the twin carries (configure.ac, codec.pc.in)
    # build-file names that stay: CMake target names when file names are kept (libcodec.a, not libv_5840.a)
    build_keep: set[str] = frozenset()

    def _secret_num(self, text: str):
        alias = self.secret_text(text)
        if alias is None and self._local_small:
            from .secretconst import num_value
            if num_value(text) in self._local_small and self.secret_plan is not None:
                alias = self.secret_plan._text_alias(text)
        return alias

    def _secret_numbers(self, s: str) -> str:
        """Comments / strings kept as they are: only marked secret values are hidden (they always are)."""
        if self.secret_text is None:
            return s
        from .secretconst import sub_text_numbers
        return sub_text_numbers(s, lambda m: self._secret_num(m.group(0)))

    def _field_numbers(self, code: str) -> str:
        """Secret numbers in the code of an f-string field: code, so the alias is imported in the twin."""
        plan = self.secret_plan
        if plan is None or not (plan.scalars or plan.table_values):
            return code
        from .secretconst import TEXT_NUM_RE
        return TEXT_NUM_RE.sub(lambda m: plan.text_alias(m.group(0), code=True) or m.group(0), code)

    def code_source(self, src: str, lang: str = "c", secrets: dict[int, tuple[int, str]] | None = None) -> str:
        """``secrets``: offset of a secret literal (or table) in ``src`` -> (end offset, K_ alias)."""
        out: list[str] = []
        stack: list[str] = []          # label of each open ( or [ : callee name, "__all__", "[index"
        methods: list[bool] = []       # per open ( or [ : called as a method (x.info(...))
        prev: list[str] = ["", ""]     # last two significant token texts
        toks = lexer.tokenize(src, lang)
        pos, skip_to = 0, -1
        fmt_keys = self._format_keys(toks) if lang == "python" and self.hide_strings and not self.coined else set()
        for idx, t in enumerate(toks):
            start, pos = pos, pos + len(t.text)
            if start < skip_to:
                continue                                   # inside a table that was replaced as a whole
            if secrets and start in secrets:
                skip_to, alias = secrets[start]
                out.append(alias)
                prev = [prev[-1], alias]
                continue
            k = t.kind
            if self.secret_spans and k in (COMMENT, STRING, CHAR):
                text_mode = (self.scrub_comments or self.hide_comments) if k == COMMENT \
                    else (self.scrub_strings or self.hide_strings)
                self._local_small = next((v for a, b, v in self.secret_spans if a <= start < b),
                                         None) if text_mode else None
            if k == PUNCT and t.text in "([":
                label = prev[-1] if t.text == "(" else ("__all__" if prev[-2] == "__all__" and prev[-1] == "="
                                                        else "[index" if prev[-1] not in ("", "=", ",", "(", "[")
                                                        else "")
                stack.append(label)
                methods.append(t.text == "(" and prev[-2] == ".")
            elif k == PUNCT and t.text in ")]" and stack:
                stack.pop()
                if methods:
                    methods.pop()
            if k == IDENT:
                if self.protect_text_directives and t.directive in TEXT_DIRECTIVES:
                    out.append(t.text)
                else:
                    out.append(self.word(t.text))
            elif k == COMMENT:
                if self.coined:
                    out.append(self._restore_comment(t.text))
                elif self.hide_comments:
                    out.append(self._hide_comment(t.text))
                else:
                    out.append(self.text(t.text) if self.scrub_comments else self._secret_numbers(t.text))
            elif k in (STRING, CHAR):
                # code inside f"{x}" / $"{x}" / `${x}` is translated whatever the string policy
                code = map_fields(t.text, lang, self.word, self._field_numbers if lang == "python" else None) \
                    if k == STRING and interpolated(t.text, lang) else t.text
                if lang == "python" and k == STRING and self.hide_strings and not self.coined and "%(" in code \
                        and next((x.text for x in toks[idx + 1:] if x.kind not in (lexer.WS, lexer.NEWLINE)), "") == "%":
                    # 0.7.0b12: "%(rate)d" % {"rate": rate} / dict(rate=...) / locals(): the keys of the mapping
                    # become aliases with the code, so the specifier's key does too (it was kept: KeyError, and
                    # the real name visible). Only for a literal right before the '%' operator: a logging format
                    # ("%(name)s" for the log record) is left as it is.
                    code = _NAMED_SPEC_RE.sub(lambda m: m.group(1) + self.words.get(m.group(2), m.group(2)), code)
                lit = strhide.LIT_RE.match(t.text) if k == STRING and stack else None
                key = strhide.LIT_RE.match(t.text) if fmt_keys and k == STRING else None
                if lit and lit.group("body") in self.words and self._by_name(stack[-1], prev[-1], lang, toks, idx):
                    out.append(self.text(t.text))          # the string names code: rename it with the code
                elif key and key.group("body") in fmt_keys:
                    out.append(self.text(t.text))          # a key of a "%(key)d" format: a name, as in the format
                elif self.coined and k == STRING and self.string_store:
                    out.append(strhide.restore_literal(self.text(t.text), self.string_store, STRING_ID_RE))
                elif ((self.hide_strings or (self.hide_output and self._output_call(stack, methods, lang)))
                      and k == STRING and t.directive not in TEXT_DIRECTIVES
                      and not strhide.is_path_literal(t.text)
                      and not strhide.is_module_specifier(prev[-1], prev[-2])
                      and not self._library_flag(t.text, stack)
                      and not (lit and lang == "python" and lit.group("body") in self.library_keys)):
                    out.append(self._secret_numbers(self._hide_string(t.text, code)))
                elif self.scrub_strings:
                    out.append(self._scrub_string(code, t.text))
                elif k == STRING and (strhide.is_path_literal(t.text)
                                      or strhide.is_module_specifier(prev[-1], prev[-2])):
                    out.append(self.path_text(code))       # "./falconRadio", "rec_01.dat": renamed files
                else:
                    out.append(self._secret_numbers(code))
            elif k == HEADER:
                out.append(t.text[0] + self.path(t.text[1:-1]) + t.text[-1])
            else:
                out.append(t.text)
            if k not in (lexer.WS, lexer.NEWLINE, COMMENT):
                prev = [prev[-1], t.text]
            self._local_small = None
        return "".join(out)

    _FLAG_RE = re.compile(r"[\w.+\-/:]{1,24}")

    def _library_flag(self, token: str, stack: list[str]) -> bool:
        """A one-word literal passed straight to a library call - warnings.filterwarnings('ignore'),
        butter(..., btype='band'), open(p, 'rb'), x.encode('utf-8'): a mode the library reads, so it stays
        (names in it are still replaced). Prose, and anything passed to the project's own functions, is
        hidden."""
        if not stack or not stack[-1] or not re.fullmatch(r"[A-Za-z_]\w*", stack[-1]) or stack[-1] in self.words:
            return False
        m = strhide.LIT_RE.match(token)
        return bool(m) and not m.group("pre").lower().count("f") and bool(self._FLAG_RE.fullmatch(m.group("body")))

    @staticmethod
    def _format_keys(toks) -> set[str]:
        """Python: the keys of the named specifiers ("%(rate)d") of the string literals right before a '%'
        operator (0.7.0b12). A literal "rate" in that file is then the key, not text to hide."""
        keys: set[str] = set()
        sig = [i for i, t in enumerate(toks) if t.kind not in (lexer.WS, lexer.NEWLINE, COMMENT)]
        for a, b in zip(sig, sig[1:]):
            if toks[a].kind == STRING and toks[b].text == "%" and "%(" in toks[a].text:
                keys.update(m.group(2) for m in _NAMED_SPEC_RE.finditer(toks[a].text))
        return keys

    @staticmethod
    def _by_name(label: str, before: str, lang: str, toks, idx: int) -> bool:
        if label in _BY_NAME_SECOND and before == ",":
            return True
        if label in _BY_NAME_FIRST and before == "(":
            return True
        if label == "__all__" and lang == "python" and before in ("[", ","):
            return True
        if label == "[index" and lang in ("javascript", "typescript") and before == "[":
            nxt = next((t.text for t in toks[idx + 1:] if t.kind not in (lexer.WS, lexer.NEWLINE)), "")
            return nxt == "]"                                 # obj["name"]
        return False

    # -- comments --------------------------------------------------------
    def _hide_comment(self, text: str) -> str:
        if self._comment_ids is None:
            self._comment_ids = {orig: cid for cid, orig in self.comment_store.items()}
        cid = self._comment_ids.get(text)
        if cid is None:
            if self.comment_alloc is None:
                raise ValueError("hide_comments needs comment_alloc")
            cid = self.comment_alloc()
            self.comment_store[cid] = text
            self._comment_ids[text] = cid
        return comment_placeholder(cid, text)

    def _hide_string(self, text: str, shown: str | None = None) -> str:
        m = strhide.LIT_RE.match(text)
        body = m.group("body") if m else ""
        names = [x for x in re.split(r"\s*,\s*", body.strip())] if _NAME_LIST_RE.fullmatch(body) else []
        names_code = body in self.words and not self.words[body].startswith(self._FILE_ALIASES)
        if m and (names_code or (
                _DOTTED_RE.fullmatch(body) and any(p in self.words for p in body.split(".")))
                  or len(names) > 1):
            # ... and "A4, tuning" names parameters (pytest.mark.parametrize, namedtuple)
            # "fn_name" names a renamed identifier (getattr(o, "x"), __all__, nameof), and
            # "pkg.util.data" a module (importlib.resources.files, import_module): rename it the same way
            # instead of hiding it, so the code keeps working (an audio library's twin).
            return self.text(text)
        if self._string_ids is None:
            self._string_ids = {orig: sid for sid, orig in self.string_store.items()}
        if self.string_alloc is None:
            raise ValueError("hide_strings needs string_alloc")
        return strhide.hide_literal(text, self.string_store, self._string_ids, self.string_alloc, shown)

    def _restore_comment(self, text: str) -> str:
        m = PLACEHOLDER_RE.fullmatch(text)
        if m:
            cid = m.group(1) or m.group(2) or m.group(3)
            if cid in self.comment_store:
                return self.comment_store[cid]
        out = self.text(text)
        if self.comment_store and "cmt_" in out:
            # The AI edited a placeholder comment ("// cmt_0007 - now also checks NULL"): put the
            # original wording back where the id is referenced.
            store = self.comment_store
            out = COMMENT_ID_RE.sub(lambda m: comment_body(store[m.group(0)]) if m.group(0) in store
                                    else m.group(0), out)
        return out

    # -- paths -----------------------------------------------------------
    def _file_name(self, name: str) -> str:
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        if stem in self.stems and stem in self.words:
            return self.words[stem] + (dot + ext if dot else "")
        first, dot1, rest = name.partition(".")
        if dot1 and first in self.stems and first in self.words:      # config.h.cmake.in, config.h
            return self.words[first] + "." + rest
        return name

    _FILE_ALIASES = ("file_", "dir_")

    def _scrub_string(self, code: str, token: str) -> str:
        """strings "scrub": names replaced, but a word that is only a data-file or folder name stays unless
        the string is a path to it - a large C project's test server sent "dir_0007/1.1" instead of "HTTP/1.1", and
        b'verifiedserver' became b'file_0117' (behaviour changed)."""
        if strhide.is_path_literal(token) and self._names_project_path(token):
            return self.text(code)
        if self.secret_text is not None:
            from .secretconst import sub_text_numbers
            code = sub_text_numbers(code, lambda m: self._secret_num(m.group(0)))

        def one(m: re.Match) -> str:
            new = self.word(m.group(0))
            return m.group(0) if new.startswith(self._FILE_ALIASES) and new != m.group(0) else new
        return WORD_RE.sub(one, code)

    def _names_project_path(self, token: str) -> bool:
        """The literal's last path part is a project file or folder ("rec_01.dat", "InputFiles//")."""
        m = strhide.LIT_RE.match(token)
        parts = [x for x in re.split(r"[\\/]+", m.group("body") if m else token) if x]
        if not parts:
            return False
        last = parts[-1]
        stem = last.rsplit(".", 1)[0] if "." in last[1:] else last
        alias = self.words.get(stem, "")
        # 0.7.0b10: also a file the twin carries under its own name (rename_files off): a large C project's
        # docs/examples/multi-formadd.c names itself, "multi-formadd.c" became "v_0028-fn_1653.c" and did not
        # come back (the reverse reads it as a path)
        return (stem in self.stems or last in self.dirs or last in self.copied_names
                or alias.startswith(self._FILE_ALIASES + ("mod_",)))

    def _text_path(self, token: str) -> str:
        """A file name or path written in text or a build file, translated like the file it names: code files
        and folders by their twin names, data files and data folders by their aliases (rec_01.dat,
        HTTP/verifiedserver.txt); any other part stays (tool_setup.h when file names are kept)."""
        parts = token.split("/")
        out = []
        for i, part in enumerate(parts):
            if i < len(parts) - 1:
                alias = self.words.get(part, "")
                out.append(self.dirs.get(part) or (alias if alias.startswith("dir_") or (self.coined and alias)
                                                   else part))
                continue
            name = self._file_name(part)
            if name == part and part not in self.copied_names:     # a data file, not a file the twin carries
                stem, dot, ext = part.partition(".")
                alias = self.words.get(stem, "")
                if alias.startswith(("file_", "dir_")) or (self.coined and stem in self.words):
                    name = alias + dot + ext if alias else part
            out.append(name)
        return "/".join(out)

    def path_text(self, s: str) -> str:
        """Rename only the project's file and folder names in a string (strings policy "keep"): the twin
        must still find its renamed modules and data files, but no other word changes."""
        files = {w for w in self.stems if w in self.words}
        return WORD_RE.sub(lambda m: self.words[m.group(0)] if m.group(0) in files
                           else self.dirs.get(m.group(0), m.group(0)), s)

    def path(self, rel: str) -> str:
        """Translate a '/'-separated relative path (directory names + file stem)."""
        parts = rel.split("/")
        out = [self.dirs.get(p, p) for p in parts[:-1]]
        out.append(self._file_name(parts[-1]))
        return "/".join(out)
