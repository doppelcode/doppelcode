"""Import safety for alias-shaped names the AI wrote itself.

The reverse mapping turns every DoppelCode alias back into its real name. That is right for plain uses of
existing names (`fn_0002(ctx)`), but wrong when the AI *coins* a name in DoppelCode's style: a new parameter
called `v_0048` would silently become `fips_expected`, a new string "str_0013" would become "ALL PASS".

On the lines the AI added or changed, three things are flagged (plain references stay silent):

  declares  a known alias in a declaration position (function, parameter, local, field, type, macro)
            that the old version of the same file did not declare - the AI reused it for something new
  unknown   an alias-shaped name that is not in the vault (`fn_0017`): a new name in DoppelCode's style
  string    a string literal that is exactly "str_NNNN" and was not in the old version of the file

Flagged files are not merged until every finding is resolved with --rename OLD=new or --accept.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from . import lexer, strhide
from .languages import LANGUAGES
from .vault import KIND_PREFIX, OPAQUE_PREFIX

_PREFIXES = sorted({p.rstrip("_") for p in KIND_PREFIX.values()} | {OPAQUE_PREFIX.rstrip("_")}, key=len,
                   reverse=True)
ALIAS_RE = re.compile(r"(?:%s)_(?:\d{1,3}_)?\d{4,}" % "|".join(_PREFIXES))
STRING_ID_BODY_RE = re.compile(r"str_(?:\d{1,3}_)?\d{4,}")
KIND_OF_PREFIX = {p.rstrip("_"): k for k, p in KIND_PREFIX.items()}

_SKIP = (lexer.WS, lexer.NEWLINE, lexer.COMMENT)
_START = {"", "(", ",", ";", "{", "}"}
_QUALIFIERS = {
    "const", "static", "extern", "volatile", "register", "inline", "unsigned", "signed", "long", "short",
    "struct", "enum", "union", "public", "private", "protected", "internal", "final", "readonly", "override",
    "virtual", "async", "export", "sealed", "abstract", "mutable", "constexpr", "thread_local", "transient",
    "synchronized", "default", "out", "ref", "in", "params", "this", "partial", "unsafe", "new",
}
_TYPE_KEYWORDS = {
    "int", "char", "void", "float", "double", "long", "short", "unsigned", "signed", "bool", "_Bool", "auto",
    "byte", "sbyte", "ushort", "uint", "ulong", "decimal", "string", "object", "boolean", "number", "any",
    "dynamic", "wchar_t", "char16_t", "char32_t", "char8_t",
}
_TYPE_INTRO = {"struct", "union", "enum", "class", "interface", "record", "namespace"}
_BINDING_KW = {
    "javascript": {"var", "let", "const", "function"},
    "typescript": {"var", "let", "const", "function", "type"},
    "csharp": {"var", "delegate"},
    "java": {"var"},
}


@dataclass
class Finding:
    rel: str            # twin path of the file
    line: int
    token: str          # the alias as the AI wrote it (for strings: str_NNNN, without quotes)
    kind: str           # "declares" | "unknown" | "string"
    meaning: str | None  # what the alias means in the vault (None: not in the vault)
    value: str | None = None   # "secret": the literal that replaced the alias
    code: str = ""             # the twin line, stripped (0.7.0b10: the message shows the exact line)

    def describe(self) -> str:
        where = f"{self.rel}:{self.line}"
        if self.kind == "withheld":
            return (f"{where}: edit to withheld function {self.token} ({self.meaning}) not merged - apply it on "
                    f"the original yourself, or take the AI's version with --accept {self.token}")
        if self.kind == "secret":
            return (f"{where}: {self.token} is a secret constant the AI replaced by the literal {self.value} - "
                    f"--accept {self.token} takes {self.value}, --rename {self.token}=@keep keeps the secret, "
                    f"--rename {self.token}=@secret takes {self.value} and marks it secret")
        line = f"  (line: {self.code})" if self.code else ""
        if self.kind == "declares":
            return (f"{where}: {self.token} is declared here as something new, but {self.token} already means "
                    f"'{self.meaning}' - it would be restored as '{self.meaning}'{line}")
        if self.kind == "unknown":
            return f"{where}: {self.token} is a new name in DoppelCode's alias style (not in the vault){line}"
        if self.meaning is not None:
            return (f"{where}: \"{self.token}\" is a new string, but {self.token} already means "
                    f"{self.meaning} - it would be restored as that text{line}")
        return f"{where}: \"{self.token}\" is a new string in DoppelCode's placeholder style (not in the vault){line}"


def changed_lines(old: str | None, new: str) -> set[int]:
    """1-based numbers of the lines in ``new`` that were added or changed relative to ``old``."""
    new_lines = new.splitlines()
    if old is None:
        return set(range(1, len(new_lines) + 1))
    sm = difflib.SequenceMatcher(None, old.splitlines(), new_lines, autojunk=False)
    out: set[int] = set()
    for op, _, _, j1, j2 in sm.get_opcodes():
        if op in ("replace", "insert"):
            out.update(range(j1 + 1, j2 + 1))
    return out


def _significant(src: str, lang: str) -> list[tuple[lexer.Token, int]]:
    """Tokens without whitespace / comments, each with its 1-based line number."""
    out, line = [], 1
    for t in lexer.tokenize(src, lang):
        if t.kind not in _SKIP:
            out.append((t, line))
        line += t.text.count("\n")
    return out


def member_access(sig: list[tuple[lexer.Token, int]], i: int) -> bool:
    """``sig[i]`` follows '.' or '->' (the lexer splits '->' into '-' '>'): a use of an existing field or
    attribute (``state->v_0014 = x``, ``self.v_0003 = y``), never a declaration (0.7.0b10)."""
    if i < 1:
        return False
    prev = sig[i - 1][0].text
    return prev in (".", "->", "?.") or (prev == ">" and i >= 2 and sig[i - 2][0].text == "-")


def declared_positions(sig: list[tuple[lexer.Token, int]], lang: str) -> set[int]:
    """Indexes (into ``sig``) of identifiers that are being declared."""
    if lang == "python":
        return _python_decls(sig)
    kw = LANGUAGES[lang].keywords
    binding = _BINDING_KW.get(lang, set())
    texts = [t.text for t, _ in sig]
    out: set[int] = set()
    for i, (t, _) in enumerate(sig):
        if t.kind != lexer.IDENT or t.text in kw or member_access(sig, i):
            continue
        prev = texts[i - 1] if i else ""
        nxt = texts[i + 1] if i + 1 < len(texts) else ""
        if i and sig[i - 1][0].kind == lexer.DIRECTIVE and prev == "define":
            out.add(i)
        elif prev in binding:
            out.add(i)
        elif prev in _TYPE_INTRO:
            if nxt in ("{", ":", ";", "<", "extends", "implements", "("):
                out.add(i)
        elif nxt in ("(", "[", "=", ",", ";", ")", ":", "{") and _typed(sig, texts, i, kw):
            out.add(i)
    return out


def _typed(sig, texts: list[str], i: int, kw: frozenset) -> bool:
    """`Type name`, `Type *name`, `List<int> name`, `int[] name`, with a sensible token before the type."""
    j = i - 1
    while j >= 0 and texts[j] in ("*", "&", "&&", "?", "]", "["):
        j -= 1
    if j < 0:
        return False
    if texts[j] == ">":                               # generic type: skip back to the matching '<'
        depth = 0
        while j >= 0:
            depth += texts[j] == ">"
            depth -= texts[j] == "<"
            if depth == 0:
                break
            j -= 1
        j -= 1
        if j < 0 or sig[j][0].kind != lexer.IDENT:
            return False
    tok = sig[j][0]
    if tok.kind != lexer.IDENT or (tok.text in kw and tok.text not in _TYPE_KEYWORDS):
        return False
    before = texts[j - 1] if j else ""
    return before in _START or before in _QUALIFIERS or before in _TYPE_KEYWORDS


def _python_decls(sig) -> set[int]:
    texts = [t.text for t, _ in sig]
    out: set[int] = set()
    depth, in_def = 0, False
    for i, (t, line) in enumerate(sig):
        prev = texts[i - 1] if i else ""
        nxt = texts[i + 1] if i + 1 < len(texts) else ""
        if t.kind == lexer.PUNCT:
            if t.text in "([{":
                depth += 1
            elif t.text in ")]}":
                depth -= 1
                if depth == 0:
                    in_def = False
            continue
        if t.kind != lexer.IDENT:
            continue
        if t.text == "def" or t.text == "class":
            in_def = t.text == "def"
            continue
        line_start = i == 0 or sig[i - 1][1] != line
        if prev in ("def", "class", "as", "for", "import"):
            out.add(i)
        elif in_def and depth == 1 and prev in ("(", ",", "*", "**") and nxt in (",", ")", "=", ":"):
            out.add(i)                                                  # parameter
        elif line_start and nxt in ("=", ":") and depth == 0 and (i + 2 >= len(texts) or texts[i + 2] != "="):
            out.add(i)                                                  # x = ... / x: int = ...
        elif (prev == "." and i >= 2 and texts[i - 2] == "self" and nxt == "="
              and (i < 3 or sig[i - 3][1] != line)):
            out.add(i)                                                  # self.x = ... (a field)
    return out


def find(rel: str, old: str | None, new: str, lang: str, aliases: dict[str, str],
         strings: dict[str, str], secrets: frozenset[str] | set[str] = frozenset(),
         members: frozenset[str] | set[str] = frozenset()) -> list[Finding]:
    """Findings on the added / changed lines of one code file. ``aliases``: alias -> real name;
    ``secrets``: the K_ aliases of secret constants; ``members``: the known fields, aliases the twin already
    uses after '.' or '->' (``known_members``): assigning one through member access is a use (0.7.0b10)."""
    changed = changed_lines(old, new)
    if not changed:
        return []
    sig = _significant(new, lang)
    secret_out = _secret_replacements(rel, old, new, lang, sig, secrets, aliases) if old and secrets else []
    decls = declared_positions(sig, lang)
    old_declared: set[str] = set()
    if old is not None:
        old_sig = _significant(old, lang)
        old_declared = {old_sig[i][0].text for i in declared_positions(old_sig, lang)}
    out: list[Finding] = []
    seen: set[tuple[int, str, str]] = set()
    lines = new.splitlines()
    for i, (t, line) in enumerate(sig):
        if line not in changed:
            continue
        f = None
        if t.kind == lexer.IDENT and ALIAS_RE.fullmatch(t.text):
            if t.text not in aliases:
                f = Finding(rel, line, t.text, "unknown", None)
            elif i in decls and t.text not in old_declared and not (t.text in members and member_access(sig, i)):
                f = Finding(rel, line, t.text, "declares", aliases[t.text])
        elif t.kind == lexer.STRING:
            m = strhide.LIT_RE.match(t.text)
            if m and STRING_ID_BODY_RE.fullmatch(m.group("body")) and (old is None or t.text not in old):
                body = m.group("body")
                f = Finding(rel, line, body, "string", strings.get(body))
        if f and (f.line, f.token, f.kind) not in seen:
            seen.add((f.line, f.token, f.kind))
            code = lines[line - 1].strip() if 0 < line <= len(lines) else ""
            f.code = code if len(code) <= 100 else code[:97] + "..."
            out.append(f)
    return out + secret_out


_MEMBER_RE = re.compile(r"(?:\.|->|\?\.)\s*(%s)\b" % ALIAS_RE.pattern)


def known_members(texts) -> set[str]:
    """Aliases used after '.', '->' or '?.' in the given twin texts: the project's known fields and attributes."""
    out: set[str] = set()
    for text in texts:
        out.update(_MEMBER_RE.findall(text))
    return out


def reused_in_new_functions(rel: str, old: str | None, new: str, lang: str, aliases: dict[str, str]) -> list[str]:
    """Warnings (not blocking): a new Python function binds an existing alias as a parameter or local
    (for example, a function used v_0005 = 'features' for its own local). It imports fine - the
    name comes back as the old meaning - but that may not be what the AI meant."""
    if lang != "python":
        return []
    changed = changed_lines(old, new)
    if not changed:
        return []
    old_defs = set()
    if old is not None:
        old_sig = _significant(old, lang)
        old_defs = {old_sig[i + 1][0].text for i, (t, _) in enumerate(old_sig[:-1]) if t.text == "def"}
    sig = _significant(new, lang)
    decls = declared_positions(sig, lang)
    out, seen = [], set()
    current = None                                    # (name, def line) of the function the token is in
    for i, (t, line) in enumerate(sig):
        if t.text == "def" and i + 1 < len(sig):
            current = (sig[i + 1][0].text, line)
            continue
        if (current and current[1] in changed and current[0] not in old_defs and i in decls
                and t.kind == lexer.IDENT and t.text in aliases and t.text != current[0]
                and line in changed and (t.text, current[0]) not in seen):
            seen.add((t.text, current[0]))
            out.append(f"{rel}:{line}: the new function {current[0]} uses {t.text} for its own variable; "
                       f"{t.text} means '{aliases[t.text]}', so it comes back as '{aliases[t.text]}' "
                       f"(--rename {t.text}=<name> gives it its own name)")
    return out


def _secret_replacements(rel, old, new, lang, sig, secrets, aliases) -> list[Finding]:
    """A K_ alias that disappeared from a changed block in which a new number appeared: the AI replaced
    a secret constant by a literal value."""
    from .secretconst import PY_IMPORT_RE                  # the twin-only import line lists every alias
    old = PY_IMPORT_RE.sub("\n", old)                     # blank, not removed: line numbers stay
    new = PY_IMPORT_RE.sub("\n", new)
    sig = _significant(new, lang)
    old_sig = _significant(old, lang)
    old_k = {t.text for t, _ in old_sig if t.kind == lexer.IDENT and t.text in secrets}
    gone = old_k - {t.text for t, _ in sig if t.kind == lexer.IDENT and t.text in secrets}
    if not gone:
        return []
    old_lines, new_lines = old.splitlines(), new.splitlines()
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace":
            continue
        block_old = "\n".join(old_lines[i1:i2])
        old_numbers = {t.text for t, ln in old_sig if t.kind == lexer.NUMBER and i1 < ln <= i2}
        numbers = [(t.text, ln) for t, ln in sig if t.kind == lexer.NUMBER and j1 < ln <= j2
                   and t.text not in old_numbers]
        for alias in sorted(gone):
            if numbers and re.search(r"\b%s\b" % alias, block_old):
                text, line = numbers.pop(0)
                out.append(Finding(rel, line, alias, "secret", aliases.get(alias), text))
    return out


def replace_number(text: str, lang: str, line: int, number: str, replacement: str) -> str:
    """Replace the first number token ``number`` on ``line`` by ``replacement``."""
    out, ln, done = [], 1, False
    for t in lexer.tokenize(text, lang):
        if not done and ln == line and t.kind == lexer.NUMBER and t.text == number:
            out.append(replacement)
            done = True
        else:
            out.append(t.text)
        ln += t.text.count("\n")
    return "".join(out)


def apply_renames(new: str, lang: str, changed: set[int], renames: dict[str, str]) -> str:
    """Replace renamed aliases on the changed lines: identifiers by name, string literals "str_NNNN" by the
    new literal text given in ``renames`` (already a complete literal body)."""
    if not renames:
        return new
    out, line = [], 1
    for t in lexer.tokenize(new, lang):
        text = t.text
        if line in changed:
            if t.kind == lexer.IDENT and text in renames:
                text = renames[text]
            elif t.kind == lexer.STRING:
                m = strhide.LIT_RE.match(text)
                if m and m.group("body") in renames and STRING_ID_BODY_RE.fullmatch(m.group("body")):
                    text = f'{m.group("pre")}{m.group("q")}{renames[m.group("body")]}{m.group("q")}'
        out.append(text)
        line += t.text.count("\n")
    return "".join(out)
