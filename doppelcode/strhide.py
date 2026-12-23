"""Hiding of string literals: "Sample rate: %d Hz\\n" -> "str_0002 %d\\n".

The placeholder keeps the literal's prefix and quotes and its *skeleton* - format specifiers
(%d, %-10s, %%), escapes (\\n, \\x1b) and f-string fields ({name}) - so printf-style calls stay
valid and the AI still sees the call's shape. Literals without a word of 3+ letters ("%02x",
"\\n") carry no meaning and are left alone.

Restore puts the original back; if the AI edited around the id ("str_0002 %u\\n (mono)") the
original wording is rebuilt around the AI's specifiers and additions.
Shared by DoppelCode (twin, prefix str_) and msgobf (messages, prefix st_).
"""

from __future__ import annotations

import re

# Python triple quotes are one quote: in '"""text {"a", "b"}"""' the body must not start with '""'
# (an audio library: a docstring became "str_1015 {"xlim_changed", ...}", a syntax error)
LIT_RE = re.compile(r'(?P<pre>(?:u8|[LuUfFrRbB]{1,2}|\$+@?|@\$*)?)(?P<q>"""|\'\'\'|["\'`])(?P<body>.*)(?P=q)\Z',
                    re.S)
_LEGACY_LIT_RE = re.compile(r'(?P<pre>(?:u8|[LuUfFrRbB]{1,2}|\$+@?|@\$*)?)(?P<q>["\'`])(?P<body>.*)(?P=q)\Z', re.S)
_ESC = r"\\(?:[0-7]{1,3}|x[0-9A-Fa-f]+|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)"
# the flags take every leading 0, so a width never starts with one: a long row of zeros was split in every way
_FLAGS = r"[-+ #0]*(?:\*|(?!0)\d+)?(?:\.(?:\*|\d+))?"
_CONV = r"(?:hh|h|ll|l|L|z|j|t|I64|I32|I)?[diouxXeEfgGcspnaA]"
# 0.7.0b10: a positional (Java / C: %1$d) or named (Python: %(rate)d, logging's %(asctime)s) specifier, a lone
# '%' with its flags at the very end of a literal (C: "Total: %" PRIu64), and a JavaScript template field
# (`${x}`, the '$' kept) are specifiers too: before, they were hidden with the words.
SPEC_RE = re.compile(_ESC + r"|%%|%(?:\d+\$|\([^()\n]*\))?" + _FLAGS + _CONV
                     + r"|%" + _FLAGS + r"\Z"
                     r"|\{\{|\}\}"                       # escaped braces: f"{{ url }}" is text, not a field
                     r"|\$\{[^{}\n]*\}"
                     r"|\{[^{}\n]*\}", re.S)
# what 0.7.0b9 and older kept: placeholders in twins exported by them must still read as untouched
_LEGACY_SPEC_RE = re.compile(_ESC + r"|%%|%" + _FLAGS + _CONV + r"|\{\{|\}\}|\{[^{}\n]*\}", re.S)
_WORD_RE = re.compile(r"[^\W\d_]{2,}")     # "F1", "Hz", "dB" are words too
_BRACE_RE = re.compile(r"[{}]")


# File and folder names in strings ("InputFiles//", "rec_01.dat", "data/out.bin", "C:\\x\\y.wav") get
# file-shaped aliases instead of str_ ids, so the twin program still finds its (renamed) data files.
# Used with fullmatch. One separator per round, never a repeat in a repeat: a long row of slashes in a string
# (a printed separator line) could be split in countless ways, and export did not end.
_PATH_BODY_RE = re.compile(r"(?:[A-Za-z]:)?[\w.\-]*(?:(?:/|\\\\)[\w.\-]*)*")
_EXT_RE = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,5}$")
_PATH_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def is_path_literal(token: str) -> bool:
    m = LIT_RE.match(token)
    if not m:
        return False
    body = m.group("body")
    if not body or not _PATH_BODY_RE.fullmatch(body) or not re.search(r"[A-Za-z]{2}", body):
        return False
    return "/" in body or "\\\\" in body or bool(_EXT_RE.search(body))


def prose_slash(token: str) -> bool:
    """0.7.0b14: "Connect/disconnect", "Yes/No", "read/write": two words and one slash, with no extension, no leading
    or trailing separator and no drive - prose, unless one of the words names a file or folder of the project (the
    caller checks). Before, "Connect" got a folder alias from a docstring and every button text "Connect" was
    reported as a file name the twin shows."""
    m = LIT_RE.match(token)
    body = m.group("body") if m else token
    # a separator in the source text is "/" or an escaped backslash (two characters)
    if re.match(r"[A-Za-z]:|[/~.]|\\\\", body) or re.search(r"(?:/|\\\\)$", body) or _EXT_RE.search(body):
        return False
    return len([p for p in re.split(r"/|\\\\", body) if p]) == 2 and len(re.findall(r"(?:/|\\\\)+", body)) == 1


def path_words(token: str) -> list[tuple[str, str]]:
    """(word, "dir" | "file") for the names in a path literal; extensions and drive letters stay."""
    body = LIT_RE.match(token).group("body")
    body = re.sub(r"^[A-Za-z]:", "", body)
    parts = [p for p in re.split(r"/|\\\\", body)]
    out = []
    for i, part in enumerate(parts):
        if not part or part in (".", ".."):
            continue
        is_last = i == len(parts) - 1
        name = _EXT_RE.sub("", part) if is_last else part
        for w in _PATH_WORD_RE.findall(name):
            out.append((w, "file" if is_last else "dir"))
    return out


def is_module_specifier(prev: str, prev2: str) -> bool:
    """The string names a module: require("x"), import("x"), import ... from "x", import "x".
    Hiding it would break loading the library (and it names a public package anyway)."""
    return prev in ("from", "import") or (prev == "(" and prev2 in ("require", "import"))


def should_hide(body: str) -> bool:
    if re.fullmatch(r"__\w+__", body):            # "__main__", "__init__": runtime names, not text
        return False
    # ".1" fits both repeats, so the second one never starts with it: a long row was split at every place
    if re.fullmatch(r"[vV]?\d+\.\d+(?:\.\d+(?=[-+.~]|\Z))*(?!\.\d+(?:[-+.~]|\Z))(?:[-+.~][0-9A-Za-z]+)*", body):
        return False                              # "8.23.1-DEV": a version, read back by build scripts (a large C project)
    return bool(_WORD_RE.search(SPEC_RE.sub(" ", body)))


def is_raw(pre: str) -> bool:
    """Raw / verbatim literals (Python r'', C# @"", C++ R"()"): a backslash is not an escape."""
    return "r" in pre.lower() or "@" in pre


def _brace_ends(body: str) -> dict[int, int]:
    """The place of each '{' that has an end -> the place of its '}'. Read once for the whole body: looking for the
    end again from every '{' took minutes in a long string of '{' without one."""
    ends: dict[int, int] = {}
    waiting: list[int] = []
    for m in _BRACE_RE.finditer(body):
        if m.group() == "{":
            waiting.append(m.start())
        elif waiting:
            ends[waiting.pop()] = m.start()
    return ends


def _spec_tokens(body: str, legacy: bool = False):
    """The specifiers, escapes, '{{' / '}}' and {fields} of a body, in order. A field is matched with its
    nested braces: f"{header:{width}}" and f"{name + f'_{n}'}" are one field each (an audio codec's scripts). A
    JavaScript template field keeps its '$' (`${x}`). ``legacy``: as 0.7.0b9 and older read it."""
    spec_re = _LEGACY_SPEC_RE if legacy else SPEC_RE
    ends = _brace_ends(body)
    i, n = 0, len(body)
    while i < n:
        if body.startswith(("{{", "}}"), i):
            yield body[i:i + 2]
            i += 2
            continue
        dollar = not legacy and body.startswith("${", i)
        if body[i] == "{" or dollar:
            k = i + 1 if dollar else i
            if k in ends:
                yield body[i:ends[k] + 1]
                i = ends[k] + 1
                continue
            i = k + 1                                    # an unbalanced '{': text
            continue
        m = spec_re.match(body, i)
        if m and m.end() > i and not m.group(0).startswith(("{", "${")):
            yield m.group(0)
            i = m.end()
            continue
        i += 1


def skeleton(body: str, raw: bool = False, quote: str = "", fstring: bool = False, legacy: bool = False) -> str:
    """The specifiers, escapes and {fields} of a literal body. In a plain string, a {field} that holds the
    literal's own quote character is prose ({"xlim_changed", ...} in a docstring), not a format field: left
    out. In an f-string every field is code and stays."""
    q = "" if fstring else quote[:1]
    return "".join(t if t.startswith("\\") else " " + t for t in _spec_tokens(body, legacy)
                   if not (raw and t.startswith("\\")) and not (q and t.startswith("{") and t != "{{"
                                                                and q in t))   # `${...}` is always code


def hide_literal(token: str, store: dict[str, str], ids: dict[str, str], alloc, shown: str | None = None) -> str:
    """``store``: id -> original literal; ``ids``: original literal -> id (kept in sync).
    ``shown``: the literal with its interpolation fields already translated ({text} -> {v_0007}); the
    placeholder's skeleton is taken from it, while the vault keeps the original."""
    m = LIT_RE.match(token)
    if not m or not should_hide(m.group("body")):
        return shown or token
    cid = ids.get(token)
    if cid is None:
        cid = alloc()
        store[cid] = token
        ids[token] = cid
    sm = LIT_RE.match(shown) if shown else m
    return (f'{m.group("pre")}{m.group("q")}{cid}'
            f'{skeleton((sm or m).group("body"), is_raw(m.group("pre")), m.group("q"), "f" in m.group("pre").lower())}'
            f'{m.group("q")}')


def _rebuild(original_body: str, after: str) -> str:
    """Put the original wording back around the AI's version of the skeleton.

    ``after`` is what follows the id in the AI's literal, e.g. " %u (fatal)\\n" for an original
    "CBC encrypt error %d\\n". When the AI kept the number of specifiers, slot i gets the original
    text i, then whatever the AI added there; otherwise the original wording comes first and the
    AI's text follows unchanged (never duplicating the original's specifiers)."""
    texts = SPEC_RE.split(original_body)
    specs = list(SPEC_RE.finditer(after))
    if len(specs) != len(texts) - 1:
        return re.sub(r"  +", " ", "".join(texts)).rstrip(" ") + after
    out, last = [], 0
    for i, m in enumerate(specs):
        gap = after[last:m.start()]
        if not m.group(0).startswith("\\") and gap.startswith(" "):
            gap = gap[1:]                     # the space the skeleton put before %-specifiers
        out.append(texts[i] + gap + m.group(0))
        last = m.end()
    return "".join(out) + texts[-1] + after[last:]


def restore_literal(token: str, store: dict[str, str], id_re: re.Pattern) -> str:
    m = LIT_RE.match(token)
    if not m:
        return token
    body = m.group("body")
    hits = [h for h in id_re.finditer(body) if h.group(0) in store]
    if not hits:
        return token
    if len(hits) == 1:
        orig = store[hits[0].group(0)]
        for rx in (LIT_RE, _LEGACY_LIT_RE):    # cobf <= 0.6.2 read '"""' as '"' + body '""...""'
            om = rx.match(orig)
            if om and token in (f'{om.group("pre")}{om.group("q")}{hits[0].group(0)}'
                                f'{skeleton(om.group("body"), is_raw(om.group("pre")), q, "f" in om.group("pre").lower(), old)}'
                                f'{om.group("q")}'
                                for q in (om.group("q"), "") for old in (False, True)):
                return orig                   # untouched placeholder
    out, last = [], 0
    for i, h in enumerate(hits):
        om = LIT_RE.match(store[h.group(0)])
        end = hits[i + 1].start() if i + 1 < len(hits) else len(body)
        out.append(body[last:h.start()])
        out.append(_rebuild(om.group("body"), body[h.end():end]) if om else body[h.start():end])
        last = end
    return f'{m.group("pre")}{m.group("q")}{"".join(out)}{m.group("q")}'
