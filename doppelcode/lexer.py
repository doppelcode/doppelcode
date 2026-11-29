"""Lossless lexer for C, C++, C#, Java, JavaScript, TypeScript and Python.

``tokenize(src, lang)`` returns a list of Token objects whose texts concatenate back to ``src``
exactly. Only the token kinds that matter for renaming are distinguished; everything else is kept
as opaque text. ``lang`` is a key of languages.LANGUAGES (default "c").

String forms handled per language:
  C / C++   "..." '...' with L u U u8 prefixes, C++ raw R"delim(...)delim"
  C#        "..." '...' @"verbatim" $"interpolated" $@"..." @$"..." and raw triple-quoted strings
  Java      "..." '...' and triple-quoted text blocks
  JS / TS   "..." '...' (both strings) and `template ${literals}`
  Python    '...' "..." and triple-quoted strings, with r b u f prefixes (an f-string is one token)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .languages import LANGUAGES

IDENT = "ident"
NUMBER = "number"
STRING = "string"
CHAR = "char"
COMMENT = "comment"
WS = "ws"
NEWLINE = "newline"
PUNCT = "punct"
HEADER = "header"  # <file.h> or "file.h" after #include
DIRECTIVE = "directive"  # the name right after '#' at line start (define, include, region, ...)

_IDENT_RE = re.compile(r"[^\W\d]\w*")
_PPNUM_RE = re.compile(r"\.?\d(?:[eEpP][+-]|[\w.'])*")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_C_STRING_PREFIXES = {"L", "u", "U", "u8"}
_CPP_RAW_PREFIXES = {"R", "LR", "uR", "UR", "u8R"}

INCLUDE_DIRECTIVES = {"include", "include_next", "import"}
# Directives whose identifiers are "conditions" (external config macros / C# symbols).
COND_DIRECTIVES = {"if", "ifdef", "ifndef", "elif", "elifdef", "elifndef", "undef"}
# Directives whose words are free text / compiler words.
TEXT_DIRECTIVES = {"pragma", "error", "warning", "line", "ident", "sccs", "region", "endregion", "nullable"}


@dataclass(slots=True)
class Token:
    kind: str
    text: str
    directive: str | None = None  # name of the preprocessor directive this token is part of


def _scan_quoted(src: str, i: int, quote: str, multiline: bool = False) -> int:
    """Return index just past the closing quote (or end of line if unterminated)."""
    n = len(src)
    j = i + 1
    while j < n:
        c = src[j]
        if c == "\\" and j + 1 < n:
            j += 2
            continue
        if c == quote:
            return j + 1
        if c == "\n" and not multiline:
            return j
        j += 1
    return n


def _scan_verbatim(src: str, i: int) -> int:
    """C# @"..." : no escapes, "" is a quote, may span lines. ``i`` is at the opening quote."""
    n = len(src)
    j = i + 1
    while j < n:
        if src[j] == '"':
            if j + 1 < n and src[j + 1] == '"':
                j += 2
                continue
            return j + 1
        j += 1
    return n


def _scan_quote_run(src: str, i: int) -> int:
    """C# raw / Java text block: N>=3 quotes ... the same N quotes. ``i`` is at the first quote."""
    k = i
    while k < len(src) and src[k] == '"':
        k += 1
    run = k - i
    end = src.find('"' * run, k)
    return len(src) if end < 0 else end + run


def _scan_cpp_raw(src: str, i: int) -> int:
    """C++ R"delim( ... )delim". ``i`` is at the opening quote."""
    paren = src.find("(", i + 1)
    if paren < 0 or paren - i > 17:
        return _scan_quoted(src, i, '"')
    delim = src[i + 1:paren]
    end = src.find(")" + delim + '"', paren + 1)
    return len(src) if end < 0 else end + len(delim) + 2


def _line_comment_end(src: str, i: int) -> int:
    n = len(src)
    j = i + 2
    while j < n:
        if src[j] == "\n":
            k = j - 1
            if k >= 0 and src[k] == "\r":
                k -= 1
            if k >= 0 and src[k] == "\\":  # line continuation inside // comment
                j += 1
                continue
            return j
        j += 1
    return n


def tokenize(src: str, lang: str = "c") -> list[Token]:
    if lang == "python":
        return _tokenize_python(src)
    profile = LANGUAGES.get(lang, LANGUAGES["c"])
    c_family = lang in ("c", "cpp")
    tokens: list[Token] = []
    append = tokens.append
    i = 0
    n = len(src)
    line_start = True
    directive: str | None = None
    expect_directive_name = False

    while i < n:
        c = src[i]

        if c == "\n":
            append(Token(NEWLINE, c))
            i += 1
            line_start = True
            directive = None
            expect_directive_name = False
            continue

        if c == "\\":
            m = re.match(r"\\\r?\n", src[i:i + 3])
            if m:
                append(Token(WS, m.group(0), directive))
                i += len(m.group(0))
                continue

        m = _WS_RE.match(src, i)
        if m:
            append(Token(WS, m.group(0), directive))
            i = m.end()
            continue

        if c == "/" and i + 1 < n:
            nxt = src[i + 1]
            if nxt == "/":
                j = _line_comment_end(src, i)
                append(Token(COMMENT, src[i:j], directive))
                i = j
                continue
            if nxt == "*":
                j = src.find("*/", i + 2)
                j = n if j < 0 else j + 2
                append(Token(COMMENT, src[i:j], directive))
                i = j
                continue

        if c_family and directive in INCLUDE_DIRECTIVES and c in "<\"":
            close = ">" if c == "<" else "\""
            j = src.find(close, i + 1)
            eol = src.find("\n", i + 1)
            if j >= 0 and (eol < 0 or j < eol):
                append(Token(HEADER, src[i:j + 1], directive))
                i = j + 1
                line_start = False
                continue

        # C# special strings: @"..." $"..." $@"..." @$"..." and raw """...""" (also $"""...""")
        if lang == "csharp" and c in "@$":
            m = re.match(r'(?:\$+@?|@\$*)(?=")', src[i:i + 8])
            if m:
                q = i + len(m.group(0))
                if src.startswith('"""', q):
                    j = _scan_quote_run(src, q)
                elif "@" in m.group(0):
                    j = _scan_verbatim(src, q)
                else:
                    j = _scan_quoted(src, q, '"')
                append(Token(STRING, src[i:j], directive))
                i = j
                line_start = False
                continue

        if c == '"' and lang in ("csharp", "java") and src.startswith('"""', i):
            j = _scan_quote_run(src, i)
            append(Token(STRING, src[i:j], directive))
            i = j
            line_start = False
            continue

        if c == "`" and lang in ("javascript", "typescript"):
            j = _scan_quoted(src, i, "`", multiline=True)
            append(Token(STRING, src[i:j], directive))
            i = j
            line_start = False
            continue

        if c == "\"" or c == "'":
            j = _scan_quoted(src, i, c)
            kind = STRING if c == "\"" or not profile.char_quote else CHAR
            append(Token(kind, src[i:j], directive))
            i = j
            line_start = False
            continue

        m = _IDENT_RE.match(src, i)
        if m:
            word = m.group(0)
            end = m.end()
            if c_family and end < n and src[end] == '"' and word in _CPP_RAW_PREFIXES and lang == "cpp":
                j = _scan_cpp_raw(src, end)
                append(Token(STRING, src[i:j], directive))
                i = j
                line_start = False
                continue
            if c_family and word in _C_STRING_PREFIXES and end < n and src[end] in "\"'":
                q = src[end]
                j = _scan_quoted(src, end, q)
                append(Token(STRING if q == "\"" else CHAR, src[i:j], directive))
                i = j
                line_start = False
                continue
            if expect_directive_name:
                directive = word
                expect_directive_name = False
                append(Token(DIRECTIVE, word, directive))
            else:
                append(Token(IDENT, word, directive))
            i = end
            line_start = False
            continue

        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = _PPNUM_RE.match(src, i)
            append(Token(NUMBER, m.group(0), directive))
            i = m.end()
            line_start = False
            continue

        if c == "#" and line_start and profile.preprocessor:
            expect_directive_name = True
            directive = ""
            append(Token(PUNCT, c, directive))
            i += 1
            line_start = False
            continue

        append(Token(PUNCT, c, directive))
        expect_directive_name = False
        i += 1
        line_start = False

    return tokens


# -- Python -------------------------------------------------------------------------------------
_PY_TOKEN_RE = re.compile(r"""
    (?P<nl>\r?\n)
  | (?P<ws>[ \t\f\v\r]+|\\\r?\n)
  | (?P<comment>\#[^\r\n]*)
  | (?P<string>(?i:rb|br|rf|fr|r|b|u|f)?(?:'''[\s\S]*?(?:'''|\Z)|\"\"\"[\s\S]*?(?:\"\"\"|\Z)
                |'(?:\\[\s\S]|[^'\\\r\n])*'?|"(?:\\[\s\S]|[^"\\\r\n])*"?))
  | (?P<ident>[^\W\d]\w*)
  | (?P<number>(?:0[xXoObB][\w]+|\d[\d_]*\.?[\d_]*(?:[eE][+-]?\d+)?[jJ]?|\.\d[\d_]*(?:[eE][+-]?\d+)?[jJ]?))
  | (?P<punct>[\s\S])
""", re.X)
_PY_KIND = {"nl": NEWLINE, "ws": WS, "comment": COMMENT, "string": STRING, "ident": IDENT, "number": NUMBER,
            "punct": PUNCT}


def _tokenize_python(src: str) -> list[Token]:
    return [Token(_PY_KIND[m.lastgroup], m.group(0)) for m in _PY_TOKEN_RE.finditer(src)]


def untokenize(tokens: list[Token]) -> str:
    return "".join(t.text for t in tokens)


def significant(tokens: list[Token]) -> list[int]:
    """Indices of tokens that are not whitespace, newline or comment."""
    return [k for k, t in enumerate(tokens) if t.kind not in (WS, NEWLINE, COMMENT)]
