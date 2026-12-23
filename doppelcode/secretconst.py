"""Secret constants: numeric literals and tables that must not reach the AI.

Marked values (line tag ``doppel:secret``, or the old ``cobf:secret``, ``secret_symbols``, ``secret_values``) are replaced in the
twin by aliases ``K_NNNN``; the vault keeps the literal text. A twin-only file (``doppel_secrets.py`` /
``doppel_secrets.h``) gives the aliases neutral dummy values so the twin still parses, compiles and runs.

Every occurrence of a marked scalar value in code is hidden (each site with its own alias), so the
value never appears in the twin. Tables are hidden as a whole. The common values 0, 1, -1, 2 and 0.5
are never hidden by value (only at a tagged or named site) and never count as leaks.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from . import lexer
from . import pyparse

SECRET_PREFIX = "K_"
SECRET_ALIAS_RE = re.compile(r"K_(?:\d{1,3}_)?\d{4,}")
TAG = "doppel:secret"
LEGACY_TAG = "cobf:secret"         # still read in the original's comments
COMMON = {0.0, 1.0, -1.0, 2.0, 0.5}
HINT_WORDS = ("threshold", "coef", "gain", "alpha", "beta", "limit", "cutoff", "freq")
PY_MODULE = "doppel_secrets"
LEGACY_PY_MODULE = "cobf_secrets"
PY_IMPORT_RE = re.compile(r"^from (?:doppel|cobf)_secrets import [\w, ]*  # (?:doppel|cobf)[ \t]*\r?\n", re.M)
TWIN_NOTE = "DoppelCode: twin-only dummy values. Real values stay on the owner's PC. Do not edit."

# Numbers inside comments, strings and text: 145, 0x91, 1.45e2, .5 (also "145Hz").
TEXT_NUM_RE = re.compile(r"(?<![\w.])(?:0[xX][0-9a-fA-F]+|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)(?![\d.])")
# Format specifications are never numbers of the program: printf "%.2f" "%-8.3lf" "%5d",
# Python / C++ std::format "{:.2f}" "{0:>8.3f}" "{value:.1%}".
# The flags take every leading 0, so a width never starts with one (a long row of zeros was split in every way).
PRINTF_SPEC_RE = re.compile(r"%[-+ #0']*(?:(?!0)\d+|\*)?(?:\.(?:\d+|\*))?(?:hh|h|ll|l|L|q|j|z|t|I64|I32)?"
                            r"[diouxXeEfFgGaAcspn%]")
# A replacement field's format spec (Python str.format / f-string, C++ std::format): only the part after
# ':' is protected, and only when it follows the spec grammar and either ends in a presentation type or
# has no precision - so JSON / dict text ('{"gain": 0.97}', "{a: 0.97}") is never protected. The field
# itself ("{0.97 * x:.2f}") is still scanned.
_SPEC_HEAD = r"(?:[^{}]?[<>=^])?[-+ ]?z?#?0?\d*[_,]?"
BRACE_SPEC_RE = re.compile(r"\{[^{}:]*:(?P<spec>" + _SPEC_HEAD + r"(?:\.\d+)?[bcdeEfFgGnosxX%]|" + _SPEC_HEAD
                           + r")\}")

# Well-known constants that name an algorithm (sequence of values, in order).
TELLTALE = {
    "AES S-box": [0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B],
    "AES inverse S-box": [0x52, 0x09, 0x6A, 0xD5, 0x30, 0x36],
    "AES Rcon": [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36],
    "FIPS-197 plaintext": [0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77],
    "FIPS-197 AES-128 ciphertext": [0x69, 0xC4, 0xE0, 0xD8, 0x6A, 0x7B, 0x04, 0x30],
    "FIPS-197 AES-128 key": [0x2B, 0x7E, 0x15, 0x16, 0x28, 0xAE, 0xD2, 0xA6],
    "CRC-32 polynomial": [0xEDB88320],
    "CRC-32 polynomial (normal)": [0x04C11DB7],
    "SHA-256 IV": [0x6A09E667],
    "MD5 / SHA-1 IV": [0x67452301],
}


def num_value(text: str) -> float | None:
    """Numeric value of a Python / C literal ('0x1bU' -> 27, '1.0f' -> 1.0, '1_000' -> 1000)."""
    t = text.replace("_", "").replace("'", "")
    if t.lower().startswith("0x"):
        t = t.rstrip("uUlL")
        try:
            return float(int(t, 16))
        except ValueError:
            return None
    if t[-1:] in "jJ":
        return None
    t = re.sub(r"(?<![uUlLfF])[uUlLfF]+$", "", t)          # from the start of the row only: a long row is slow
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


def is_float_text(text: str) -> bool:
    t = text.lower()
    return not t.startswith("0x") and ("." in t or "e" in t or t.endswith("f"))


def num_key(text: str) -> tuple[float, bool] | None:
    """What a marked value matches: the value and whether it is written as a float. "3.0", "3." and
    "3.0f" are one key; the integer 3 is another, so marking 3.0 never hides loop bounds or indexes."""
    v = num_value(text)
    return None if v is None else (v, is_float_text(text))


def value_keys(values) -> set[tuple[float, bool]]:
    """secret_values from the config (strings or JSON numbers) -> keys."""
    return {k for k in (num_key(str(x)) for x in values) if k is not None and k[0] not in COMMON}


def small_int(v: float) -> bool:
    """0..15 and their negatives: indexes, loop bounds, symbol numbers - never hidden as table elements."""
    return v.is_integer() and abs(v) < 16


def power_of_two(v: float) -> bool:
    """32, 0x80, 256, 4096: sizes and bit masks - generic, never hidden as table elements."""
    return v.is_integer() and v > 0 and (int(v) & (int(v) - 1)) == 0


def _telling_small_table(text: str, lang: str) -> bool:
    """3..7 numbers, not an arithmetic progression, with a value other than 0 / 1 / a power of two: a
    target sequence {10, 5, 3, 1}, a few tuned gains."""
    vals = [num_value(t.text) for t, _, _ in _tokens_with_offsets(text, lang) if t.kind == lexer.NUMBER]
    vals = [v for v in vals if v is not None]
    if not 3 <= len(vals) <= 7 or len({b - a for a, b in zip(vals, vals[1:])}) == 1:
        return False                                  # {0, 1, 2, 3}: an index list, not know-how
    return any(abs(v) not in (0, 1) and not power_of_two(abs(v)) for v in vals)


def table_keys(sites: list[Site], lang: str) -> set[tuple[float, bool]]:
    """Keys of the elements of the secret tables among `sites`: a table's values must not show up as
    literals elsewhere (a test generator that hard-codes some of them, for example)."""
    out: set[tuple[float, bool]] = set()
    for s in sites:
        if s.kind == "array":
            for t, _, _ in _tokens_with_offsets(s.text, lang):
                k = num_key(t.text) if t.kind == lexer.NUMBER else None
                if k is not None and k[0] not in COMMON and not small_int(k[0]) and not power_of_two(k[0]):
                    out.add(k)
    return out


_TABLE_NAME_RE = re.compile(r"(\w+)\s*(?:\[[^\]]*\]\s*)*(?::[^=\n]*)?=\s*$")


def table_name(src: str, start: int) -> str | None:
    """`const int pick_order[] = {...}` / `TABLE = [...]`: the name the table at `start` is assigned to."""
    m = _TABLE_NAME_RE.search(src[max(0, start - 200):start])
    return m.group(1) if m else None


def local_small_values(marked) -> dict[str, list[tuple[int, int, set[float]]]]:
    """Small integer elements of secret tables ({10, 5, 3, 1}) are too common to hide everywhere, but in the
    strings and comments of a function that uses the table - its name, one of its other values, or a table
    linked to it by indexing (`tone_table[pick_order[i]]`) - they tell the table (a test generator
    that prints "Tone 10 / 5 / 3"). `marked`: (file, source, FileSecrets) of each file.
    -> file -> [(body start, body end, small values to hide in that body's text)]."""
    from . import ledger
    tables: list[tuple[str | None, set[float], set[float]]] = []
    for f, src, fs in marked:
        for s in fs.sites:
            if s.kind != "array":
                continue
            vals = array_values(s.text, f.mode)
            small = {v for v in vals if small_int(v) and v not in COMMON}
            big = {v for v in vals if not (small_int(v) or power_of_two(abs(v))) and v not in COMMON}
            tables.append((table_name(src, s.start), small, big))
    if not any(small for _, small, _ in tables):
        return {}
    group = list(range(len(tables)))

    def root(i: int) -> int:
        while group[i] != i:
            i = group[i]
        return i
    every = "\n".join(src for _, src, _ in marked)
    for i, (a, _, _) in enumerate(tables):
        for j, (b, _, _) in enumerate(tables):
            if a and b and i != j and re.search(rf"\b{re.escape(a)}\s*\[[^\]]*\b{re.escape(b)}\b", every):
                group[root(i)] = root(j)
    groups: dict[int, tuple[set[str], set[float], set[float]]] = {}
    for i, (name, small, big) in enumerate(tables):
        g = groups.setdefault(root(i), (set(), set(), set()))
        if name:
            g[0].add(name)
        g[1].update(small)
        g[2].update(big)
    groups = {k: g for k, g in groups.items() if g[1]}
    out: dict[str, list[tuple[int, int, set[float]]]] = {}
    for f, src, fs in marked:
        arrays = [(s.start, s.end) for s in fs.sites if s.kind == "array"]
        toks = [(t, pos) for t, pos, _ in _tokens_with_offsets(src, f.mode)
                if t.kind in (lexer.IDENT, lexer.NUMBER) and not any(a <= pos < b for a, b in arrays)]
        for fn in ledger.functions(src, f.mode):
            if fn.body_start < 0 or not fn.body_end:
                continue
            body = [t for t, pos in toks if fn.body_start <= pos < fn.body_end]
            names = {t.text for t in body if t.kind == lexer.IDENT}
            nums = {num_value(t.text) for t in body if t.kind == lexer.NUMBER}
            hide: set[float] = set()
            for tnames, small, big in groups.values():
                if names & tnames or nums & big:
                    hide |= small
            if hide:
                out.setdefault(f.rel, []).append((fn.body_start, fn.body_end, hide))
    return out


def format_spans(s: str) -> list[tuple[int, int]]:
    """Format specifications in a text: printf conversions and the spec part of replacement fields."""
    spans = [m.span() for m in PRINTF_SPEC_RE.finditer(s)]
    spans += [m.span("spec") for m in BRACE_SPEC_RE.finditer(s)]
    return sorted(spans)


def text_numbers(s: str):
    """Numbers in a comment / string / text, outside format specifications."""
    spans = format_spans(s)
    for m in TEXT_NUM_RE.finditer(s):
        if not any(a <= m.start() < b for a, b in spans):
            yield m


def key_hit(k: tuple[float, bool] | None, marked: set[tuple[float, bool]]) -> bool:
    """A literal with key k is marked: same value and form, or any form of an integer mark ("145" hides
    145, 145.0, 0x91 and 1.45e2; only a float mark "3.0" spares the integer 3)."""
    return k is not None and (k in marked or (k[0], False) in marked)


def sub_text_numbers(s: str, repl) -> str:
    """Replace numbers in text (repl(match) -> str or None), leaving format specifications alone."""
    out, last = [], 0
    for m in text_numbers(s):
        new = repl(m)
        if new is not None:
            out += [s[last:m.start()], new]
            last = m.end()
    return "".join(out) + s[last:] if out else s


@dataclass
class Site:
    start: int                  # offset of the literal (or the whole table) in the original file
    end: int
    text: str                   # exact original text
    kind: str                   # "scalar" | "array"
    line: int
    key: str = ""               # stable identity: file | function | text | n
    count: int = 1              # number of elements (arrays)
    is_float: bool = False


@dataclass
class FileSecrets:
    sites: list[Site] = field(default_factory=list)
    insert_after_line: int = 0  # Python: the twin's import line goes after this line


@dataclass
class Candidate:
    rel: str
    line: int
    text: str
    rule: str
    symbol: str | None = None
    function: str = ""          # enclosing function ("" = file scope), filled by Project.secret_candidates


# Ranking of `secrets suggest` (large projects have thousands of candidates): tables first, then known
# algorithm constants, then values compared with a variable (thresholds), then the rest.
RULE_RANK = {"coefficient table": 0, "small table": 0, "known algorithm constant": 1,
             "compared with a variable": 2, "name suggests a tuned value": 3, "tuned float": 4, "hex constant": 5}
_TABLE_SIZE_RE = re.compile(r"table of (\d+) numbers")


def table_size(c: Candidate) -> int:
    m = _TABLE_SIZE_RE.fullmatch(c.text)
    return int(m.group(1)) if m else 0


def rank_key(c: Candidate):
    """Sort key: rule rank, larger tables first, then file and line."""
    return RULE_RANK.get(c.rule, 9), -table_size(c), c.rel, c.line


def candidate_marks(cands) -> tuple[set[tuple[float, bool]], set[str]]:
    """What marking these candidates means: the values (num_key) and the names (tables, tuned names)."""
    values = {num_key(c.text) for c in cands if not table_size(c) and c.rule != "known algorithm constant"}
    return {k for k in values if k is not None and k[0] not in COMMON}, {c.symbol for c in cands if c.symbol}


# ---------------------------------------------------------------------------------------------- tokens
def _tokens_with_offsets(src: str, lang: str):
    out, pos, line = [], 0, 1
    for t in lexer.tokenize(src, lang):
        out.append((t, pos, line))
        pos += len(t.text)
        line += t.text.count("\n")
    return out


def _line_starts(src: str) -> list[int]:
    starts = [0]
    for m in re.finditer("\n", src):
        starts.append(m.end())
    return starts


def _offset(src_lines: list[str], starts: list[int], lineno: int, col_bytes: int) -> int:
    """AST (line, UTF-8 byte column) -> character offset."""
    line = src_lines[lineno - 1] if lineno - 1 < len(src_lines) else ""
    col = len(line.encode("utf-8", errors="surrogateescape")[:col_bytes].decode("utf-8", errors="ignore"))
    return starts[lineno - 1] + col


def _numeric_const(node) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool))


def _numeric_display(node) -> bool:
    """[1.5, -2, 3] / (1, 2): a table of plain numbers with 2+ elements."""
    if not isinstance(node, (ast.List, ast.Tuple)) or len(node.elts) < 2:
        return False
    return all(_numeric_const(e) or (isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd))
                                     and _numeric_const(e.operand)) for e in node.elts)


def _target_names(node) -> list[str]:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    out = []
    for t in targets:
        for n in ast.walk(t):
            if isinstance(n, ast.Name):
                out.append(n.id)
            elif isinstance(n, ast.Attribute):
                out.append(n.attr)
    return out


def _qualnames(tree) -> list[tuple[int, int, str]]:
    """(first line, last line, qualified name) of every function / class, outer first."""
    out = []

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                out.append((child.lineno, child.end_lineno or child.lineno, name))
                visit(child, name + ".")
            else:
                visit(child, prefix)
    visit(tree, "")
    return out


def _qual_at(quals, line: int) -> str:
    best = ""
    for a, b, name in quals:
        if a <= line <= b:
            best = name                       # outer first, so the last hit is the innermost
    return best


# ---------------------------------------------------------------------------------------------- Python
def _python_assignments(tree):
    """(names, value node) for assignments, defaults and keyword arguments."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            yield _target_names(node), node.value
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            pos = a.posonlyargs + a.args
            for arg, default in zip(pos[len(pos) - len(a.defaults):], a.defaults):
                yield [arg.arg], default
            for arg, default in zip(a.kwonlyargs, a.kw_defaults):
                if default is not None:
                    yield [arg.arg], default
        elif isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg:
                    yield [kw.arg], kw.value


def python_secrets(src: str, rel: str, symbols: set[str], values: set[tuple[float, bool]]) -> FileSecrets:
    try:
        tree = pyparse.parse(src)
    except SyntaxError:
        return FileSecrets()
    lines = src.splitlines(keepends=True)
    starts = _line_starts(src)
    toks = _tokens_with_offsets(src, "python")
    number_at = {pos: (t, line) for t, pos, line in toks if t.kind == lexer.NUMBER}
    tagged = {line for t, _, line in toks if t.kind == lexer.COMMENT and (TAG in t.text or LEGACY_TAG in t.text)}
    quals = _qualnames(tree)

    scalars: dict[int, Site] = {}
    arrays: list[Site] = []

    def add_const(node) -> None:
        off = _offset(lines, starts, node.lineno, node.col_offset)
        if off in number_at:
            t, line = number_at[off]
            scalars[off] = Site(off, off + len(t.text), t.text, "scalar", line, is_float=is_float_text(t.text))

    def add_value(node) -> None:
        if _numeric_display(node):
            a = _offset(lines, starts, node.lineno, node.col_offset)
            b = _offset(lines, starts, node.end_lineno, node.end_col_offset)
            arrays.append(Site(a, b, src[a:b], "array", node.lineno, count=len(node.elts)))
            return
        for n in ast.walk(node):
            if _numeric_const(n):
                add_const(n)

    # 1. Named symbols (assignments, defaults, keyword arguments).
    if symbols:
        for names, value in _python_assignments(tree):
            if any(n in symbols for n in names):
                add_value(value)
    # 2. Tagged lines: every number on the line; a table that starts there as a whole.
    if tagged:
        for node in ast.walk(tree):
            if getattr(node, "lineno", None) in tagged:
                if _numeric_display(node):
                    add_value(node)
                elif _numeric_const(node):
                    add_const(node)
    # Tables win over their own elements.
    arrays = _dedupe_arrays(arrays)
    scalars = {o: s for o, s in scalars.items() if not any(a.start <= o < a.end for a in arrays)}
    # 3. Value list, and 4. every other occurrence of a marked scalar value.
    marked = {num_key(s.text) for s in scalars.values()} | values
    marked = {k for k in marked if k is not None and k[0] not in COMMON}
    for off, (t, line) in number_at.items():
        if off in scalars or any(a.start <= off < a.end for a in arrays):
            continue
        if key_hit(num_key(t.text), marked):
            scalars[off] = Site(off, off + len(t.text), t.text, "scalar", line, is_float=is_float_text(t.text))

    sites = sorted(list(scalars.values()) + arrays, key=lambda s: s.start)
    seen: dict[tuple[str, str], int] = {}
    for s in sites:
        qual = _qual_at(quals, s.line)
        ident = (qual, s.text if s.kind == "scalar" else "array")
        n = seen.get(ident, 0)
        seen[ident] = n + 1
        s.key = f"{rel}|{qual}|{ident[1]}|{n}"
    return FileSecrets(sites, _python_import_line(tree))


def _dedupe_arrays(arrays: list[Site]) -> list[Site]:
    out: list[Site] = []
    for a in sorted(arrays, key=lambda s: (s.start, -(s.end - s.start))):
        if not any(o.start <= a.start and a.end <= o.end for o in out):
            out.append(a)
    return out


def _python_import_line(tree) -> int:
    """Line after which the twin's `from doppel_secrets import ...` goes: after the leading imports
    (and a module docstring / __future__ imports)."""
    last = 0
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = node.end_lineno or node.lineno
        elif i == 0 and isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) \
                and isinstance(node.value.value, str):
            last = node.end_lineno or node.lineno
        else:
            break
    return last


def python_dummy(site: Site) -> str:
    if site.kind == "array":
        return f"[0] * {site.count}" if site.text.lstrip().startswith("[") else f"(0,) * {site.count}"
    return "1.0" if site.is_float else "1"


def python_twin_module(entries: dict[str, str]) -> str:
    """entries: alias -> dummy expression."""
    lines = [f"# {TWIN_NOTE}"] + [f"{a} = {d}" for a, d in sorted(entries.items())]
    return "\n".join(lines) + "\n"


def python_import_line(aliases) -> str:
    return f"from {PY_MODULE} import {', '.join(sorted(aliases))}  # doppel\n"


def insert_after_line(text: str, line: int, insert: str) -> str:
    parts = text.splitlines(keepends=True)
    line = min(line, len(parts))
    if line and parts and not parts[line - 1].endswith("\n"):
        parts[line - 1] += "\n"
    return "".join(parts[:line]) + insert + "".join(parts[line:])


def strip_python_import(text: str) -> str:
    return PY_IMPORT_RE.sub("", text, count=1)


# ---------------------------------------------------------------------------------------------- suggest
def _value_seq(toks) -> list[tuple[float, int]]:
    return [(num_value(t.text), line) for t, _, line in toks if t.kind == lexer.NUMBER]


def telltale_hits(toks) -> list[tuple[int, str]]:
    seq = _value_seq(toks)
    vals = [v for v, _ in seq]
    hits = []
    for name, pattern in TELLTALE.items():
        n = len(pattern)
        for i in range(len(vals) - n + 1):
            if vals[i:i + n] == [float(p) for p in pattern]:
                hits.append((seq[i][1], name))
                break
    return hits


_NAME_BEFORE_RE = re.compile(r"\s*=\s*(?:(?:\][^\]]*\[)+\s*)?(\w+)")


def name_before(src: str) -> str | None:
    """The name before `[..][..] =` at the end of ``src``. Read backwards from the end: a search from the front tried
    every word of a long file, for each table again."""
    m = _NAME_BEFORE_RE.match(src[::-1])
    return m.group(1)[::-1] if m else None


def suggest(src: str, rel: str, lang: str) -> list[Candidate]:
    toks = _tokens_with_offsets(src, lang)
    sig = [(t, pos, line) for t, pos, line in toks if t.kind not in (lexer.WS, lexer.NEWLINE, lexer.COMMENT)]
    out: list[Candidate] = []
    found: dict[tuple[int, str], Candidate] = {}

    def add(line: int, text: str, rule: str, symbol: str | None = None) -> None:
        old = found.get((line, text))
        if old is None:
            found[(line, text)] = c = Candidate(rel, line, text, rule, symbol)
            out.append(c)
        elif RULE_RANK.get(rule, 9) < RULE_RANK.get(old.rule, 9):     # the stronger reason wins (ranking)
            old.rule, old.symbol = rule, symbol or old.symbol

    for i, (t, _, line) in enumerate(sig):
        if t.kind != lexer.NUMBER:
            continue
        v = num_value(t.text)
        if v is None or v in COMMON:
            continue
        if is_float_text(t.text):
            mant = re.split(r"[eE]", t.text.rstrip("fF"))[0]
            digits = mant.replace(".", "").lstrip("0")
            decimals = len(mant.split(".")[1]) if "." in mant else 0
            if (len(digits) >= 3 or decimals >= 2) and not (re.search(r"[eE]", t.text) and len(digits) <= 1):
                add(line, t.text, "tuned float")
        if t.text.lower().startswith("0x") and v >= 0x10 and not power_of_two(v) and not power_of_two(v + 1) \
                and not (v % 0x100 == 0):
            add(line, t.text, "hex constant")                  # 0x63, 0x1b; not masks like 0xFF / 0x80 / 0x100
        before = "".join(x.text for x, _, _ in sig[max(0, i - 2):i])
        after = "".join(x.text for x, _, _ in sig[i + 1:i + 3])
        if (before.endswith(("<", ">", "<=", ">=")) and not before.endswith(("<<", ">>", "->", "=>"))
                or after.startswith(("<", ">")) and not after.startswith(("<<", ">>"))) \
                and (is_float_text(t.text) or not (small_int(v) or power_of_two(abs(v)))):        # loop bounds: i < 4, n <= 256
            add(line, t.text, "compared with a variable")
    for line, name in telltale_hits(toks):
        add(line, name, "known algorithm constant")
    tables: list[tuple[int, int]] = []           # line spans of tables: their elements are not listed one by one
    if lang in ("c", "cpp"):
        hinted = {t.text for t, _, _ in toks if t.kind == lexer.IDENT and any(h in t.text.lower() for h in HINT_WORDS)}
        lines = src.splitlines()
        named: dict[int, str | None] = {}        # line -> its first such name; each line is read once
        for site in c_secrets(src, rel, lang, hinted, set(), propagate=False).sites:
            v = num_value(site.text) if site.kind == "scalar" else None
            if site.kind == "scalar" and v not in COMMON:
                if site.line not in named:
                    named[site.line] = next((w for w in re.findall(r"\w+", lines[site.line - 1]) if w in hinted), None)
                add(site.line, site.text, "name suggests a tuned value", named[site.line])
        every = {t.text for t, _, _ in toks if t.kind == lexer.IDENT}
        for site in c_secrets(src, rel, lang, every, set(), propagate=False).sites:
            if site.kind == "array":
                tables.append((site.line, site.line + site.text.count("\n")))
            if site.kind == "array" and (site.count >= 8 or _telling_small_table(site.text, lang)):
                add(site.line, f"table of {site.count} numbers",
                    "coefficient table" if site.count >= 8 else "small table", name_before(src[:site.start]))
    if lang == "python":
        try:
            tree = pyparse.parse(src)
        except SyntaxError:
            return out
        for names, value in _python_assignments(tree):
            hint = next((n for n in names if any(h in n.lower() for h in HINT_WORDS)), None)
            if hint:
                for n in ast.walk(value):
                    if _numeric_const(n) and float(n.value) not in COMMON:
                        add(n.lineno, repr(n.value), "name suggests a tuned value", hint)
            if _numeric_display(value):
                tables.append((value.lineno, value.end_lineno or value.lineno))
            if _numeric_display(value) and (len(value.elts) >= 8 or _telling_small_table(
                    ast.get_source_segment(pyparse.stand_in(src), value) or "", "python")):
                add(value.lineno, f"table of {len(value.elts)} numbers",
                    "coefficient table" if len(value.elts) >= 8 else "small table", names[0] if names else None)
    out = [c for c in out if not (c.rule in ("hex constant", "tuned float", "compared with a variable")
                                  and any(a <= c.line <= b for a, b in tables))]
    return sorted(out, key=lambda c: (c.rel, c.line))


# ---------------------------------------------------------------------------------------------- leaks
def leak_hits(text: str, lang: str | None, scalars: set[tuple[float, bool]],
              arrays: list[list[float]], table_values: set[float] = frozenset()) -> list[tuple[int, str]]:
    """(line, value text) of every marked value still visible in a twin file."""
    hits: list[tuple[int, str]] = []
    scalars = {k for k in scalars if k[0] not in COMMON}
    as_int = {v for v, is_float in scalars if not is_float}
    any_form = {v for v, _ in scalars}

    def leaked(text: str, in_text: bool = False) -> bool:
        """Any written form counts (0x91, 1.45e2 leak 145), except that an integer literal is no leak
        of a value marked as a float (3 is not 3.0). In comments / strings a table element counts in
        any form ("400Hz" for a table value 400.0)."""
        k = num_key(text)
        return k is not None and (k[0] in as_int or (k[1] and k[0] in any_form)
                                  or (in_text and k[0] in table_values))

    if lang:
        toks = _tokens_with_offsets(text, lang)
        for t, _, line in toks:
            if t.kind == lexer.NUMBER:
                if leaked(t.text):
                    hits.append((line, t.text))
            elif t.kind in (lexer.STRING, lexer.COMMENT, lexer.CHAR) or t.kind == "directive_text":
                for m in text_numbers(t.text):
                    if leaked(m.group(0), True):
                        hits.append((line + t.text.count("\n", 0, m.start()), m.group(0)))
        runs = _number_runs(toks)
        for arr in arrays:
            n = min(len(arr), 4)
            probe = arr[:n]
            if n < 3:
                continue
            for run in runs:
                vals = [v for v, _ in run]
                i = next((i for i in range(len(vals) - n + 1) if vals[i:i + n] == probe), None)
                if i is not None:
                    hits.append((run[i][1], "table " + ", ".join(f"{x:g}" for x in probe) + ", ..."))
                    break
    else:
        for lineno, line in enumerate(text.splitlines(), 1):
            for m in text_numbers(line):
                if leaked(m.group(0), True):
                    hits.append((lineno, m.group(0)))
    return hits


def _number_runs(toks) -> list[list[tuple[float, int]]]:
    """Numbers written as a list (separated only by commas and signs): where a table would show up."""
    runs, cur = [], []
    for t, _, line in toks:
        if t.kind == lexer.NUMBER:
            cur.append((num_value(t.text), line))
        elif t.kind in (lexer.WS, lexer.NEWLINE, lexer.COMMENT) or t.text in (",", "-", "+"):
            continue
        else:
            if len(cur) >= 3:
                runs.append(cur)
            cur = []
    if len(cur) >= 3:
        runs.append(cur)
    return runs


def array_values(text: str, lang: str) -> list[float]:
    return [v for t, _, _ in _tokens_with_offsets(text, lang) if t.kind == lexer.NUMBER
            for v in [num_value(t.text)] if v is not None]


# ---------------------------------------------------------------------------------------------- plan
class Plan:
    """The secrets of one export: which literal goes to which alias, per file. Aliases are stable: a
    site (file | function | literal | n) keeps its alias across exports; the vault keeps the literal."""

    def __init__(self, vault, forbidden: set[str]):
        self.vault = vault
        self.forbidden = forbidden
        self.store: dict[str, dict] = vault.data.setdefault("secrets", {})
        # this export's sites only (a site removed from the code drops out); the last export's map keeps
        # the aliases stable
        self._old_sites: dict[str, str] = dict(vault.data.get("secret_sites", {}))
        self.by_site: dict[str, str] = {}
        vault.data["secret_sites"] = self.by_site
        self.by_text: dict[str, str] = vault.data.setdefault("secret_texts", {})
        self.files: dict[str, dict[int, tuple[int, str]]] = {}
        self.imports: dict[str, tuple[int, list[str]]] = {}
        self.dummies: dict[str, dict[str, str]] = {}      # language -> alias -> dummy expression
        self.scalars: set[tuple[float, bool]] = set()     # num_key of every marked scalar
        self.arrays: list[list[float]] = []
        self.literal_of: dict[str, str] = {}               # alias -> literal, for this export
        self.table_values: set[float] = set()              # elements of secret tables (text matches by value)
        self.import_lines: dict[str, int] = {}             # Python file -> line after which the import goes
        # file -> [(body start, body end, small table elements hidden in that function's text)]
        self.local_small: dict[str, list[tuple[int, int, set[float]]]] = {}

    @property
    def active(self) -> bool:
        return bool(self.files)

    def _alias_for(self, key: str, text: str, meta: dict) -> str:
        alias = self.by_site.get(key) or self._old_sites.get(key)
        if alias is None or self.store.get(alias, {}).get("literal") != text:
            alias = self.vault.new_name(SECRET_PREFIX, self.forbidden)
        self.by_site[key] = alias
        self.store[alias] = {"literal": text, **meta}
        return alias

    def add_python(self, rel: str, fs: FileSecrets) -> None:
        self.add(rel, fs, "python")

    def add(self, rel: str, fs: FileSecrets, lang: str) -> None:
        self.import_lines[rel] = fs.insert_after_line
        if not fs.sites:
            return
        family = "python" if lang == "python" else "c"
        mapping: dict[int, tuple[int, str]] = {}
        for s in fs.sites:
            meta = {"type": "array" if s.kind == "array" else ("float" if s.is_float else "int"),
                    "file": rel, "line": s.line, "lang": family}
            if s.kind == "array":
                meta["count"] = s.count
            alias = self._alias_for(s.key, s.text, meta)
            mapping[s.start] = (s.end, alias)
            self.literal_of[alias] = s.text
            self.dummies.setdefault(family, {})[alias] = python_dummy(s) if family == "python" else c_dummy(s)
            if s.kind == "array":
                self.arrays.append(array_values(s.text, lang))
            else:
                k = num_key(s.text)
                if k is not None and k[0] not in COMMON:
                    self.scalars.add(k)
        self.files[rel] = mapping
        self.imports[rel] = (fs.insert_after_line, sorted({a for _, a in mapping.values()}))

    def text_alias(self, text: str, code: bool = False) -> str | None:
        """A number inside a comment / string / text file that equals a secret value -> its alias.
        ``code``: the number is code inside an f-string field, so the alias also gets a dummy value."""
        k = num_key(text)
        if k is None or not (key_hit(k, self.scalars) or k[0] in self.table_values):
            return None
        alias = self._text_alias(text)
        if code:
            site = Site(0, 0, text, "scalar", 0, is_float=is_float_text(text))
            self.dummies.setdefault("python", {}).setdefault(alias, python_dummy(site))
            meta = self.store[alias]
            if meta.get("type") == "text":              # only used in text so far: now it is code too
                meta.update(type="float" if site.is_float else "int", lang="python")
            self.by_site[f"f-string|{text}"] = alias     # part of this export's dummy file
        return alias

    def _text_alias(self, text: str) -> str:
        alias = self.by_text.get(text)
        if alias is None or self.store.get(alias, {}).get("literal") != text:
            alias = next((a for a, lit in sorted(self.literal_of.items()) if lit == text), None)
            if alias is None:
                alias = self.vault.new_name(SECRET_PREFIX, self.forbidden)
                self.store[alias] = {"literal": text, "type": "text"}
            self.by_text[text] = alias
        self.literal_of.setdefault(alias, text)
        return alias


# ---------------------------------------------------------------------------------------------- C / C++
C_HEADER = "doppel_secrets.h"
LEGACY_C_HEADER = "cobf_secrets.h"
C_INCLUDE_RE = re.compile(r'^#include "(?:\.\./)*(?:doppel|cobf)_secrets\.h" /\* (?:doppel|cobf) \*/[ \t]*\r?\n',
                          re.M)
_C_INIT_OK = {",", "-", "+", "{", "}"}


def c_secrets(src: str, rel: str, lang: str, symbols: set[str], values: set[tuple[float, bool]],
              propagate: bool = True) -> FileSecrets:
    toks = _tokens_with_offsets(src, lang)
    sig = [(t, pos, line) for t, pos, line in toks if t.kind not in (lexer.WS, lexer.NEWLINE, lexer.COMMENT)]
    texts = [t.text for t, _, _ in sig]
    tagged = {line for t, _, line in toks if t.kind == lexer.COMMENT and (TAG in t.text or LEGACY_TAG in t.text)}
    # numbers that may be replaced: code and #define values (not #if / #line / #pragma)
    number_idx = [i for i, (t, _, _) in enumerate(sig)
                  if t.kind == lexer.NUMBER and t.directive in (None, "define")]
    first_include = next((line for t, _, line in toks if t.kind == lexer.DIRECTIVE and t.text == "include"), 0)

    def match(i: int, open_: str, close: str) -> int:
        depth = 0
        for j in range(i, len(sig)):
            depth += texts[j] == open_
            depth -= texts[j] == close
            if depth == 0:
                return j
        return len(sig) - 1

    def numeric_brace(i: int) -> tuple[int, int] | None:
        """sig[i] is '{': (index of the matching '}', number count) if it holds only numbers."""
        j = match(i, "{", "}")
        inner = sig[i:j + 1]
        if all(t.kind == lexer.NUMBER or t.text in _C_INIT_OK for t, _, _ in inner):
            n = sum(t.kind == lexer.NUMBER for t, _, _ in inner)
            return (j, n) if n >= 2 else None
        return None

    def init_span(i: int) -> range:
        """Indexes of the initializer after the '=' at sig[i] (up to ',' ';' or a closing bracket)."""
        depth, j = 0, i + 1
        while j < len(sig):
            if texts[j] in "([{":
                depth += 1
            elif texts[j] in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif texts[j] in ",;" and depth == 0:
                break
            j += 1
        return range(i + 1, j)

    scalars: dict[int, Site] = {}
    arrays: list[Site] = []

    def add_scalar(i: int) -> None:
        t, pos, line = sig[i]
        if t.kind == lexer.NUMBER and t.directive in (None, "define"):
            scalars[pos] = Site(pos, pos + len(t.text), t.text, "scalar", line, is_float=is_float_text(t.text))

    def add_array(i: int) -> bool:
        hit = numeric_brace(i)
        if not hit:
            return False
        j, n = hit
        start, end = sig[i][1], sig[j][1] + 1
        arrays.append(Site(start, end, src[start:end], "array", sig[i][2], count=n))
        return True

    def add_init(i_eq: int) -> None:
        span = init_span(i_eq)
        if span and texts[span.start] == "{" and add_array(span.start):
            return
        for k in span:
            add_scalar(k)

    for i, (t, _, line) in enumerate(sig):
        if t.kind == lexer.IDENT and t.text in symbols:
            if t.directive == "define" and i and sig[i - 1][0].kind == lexer.DIRECTIVE:
                k = i + 1
                while k < len(sig) and sig[k][2] == line and sig[k][0].directive == "define":
                    add_scalar(k)
                    k += 1
                continue
            k = i + 1
            while k < len(sig) and texts[k] == "[":
                k = match(k, "[", "]") + 1
            if k < len(sig) and texts[k] == "=" and (k + 1 >= len(sig) or texts[k + 1] != "="):
                add_init(k)
        if line in tagged:
            if texts[i] == "=" and i + 1 < len(sig) and texts[i + 1] == "{" and add_array(i + 1):
                continue
            add_scalar(i)
    arrays = _dedupe_arrays(arrays)
    scalars = {o: s for o, s in scalars.items() if not any(a.start <= o < a.end for a in arrays)}
    marked = ({num_key(s.text) for s in scalars.values()} if propagate else set()) | values
    marked = {k for k in marked if k is not None and k[0] not in COMMON}
    for i in number_idx:
        t, pos, _ = sig[i]
        if pos not in scalars and not any(a.start <= pos < a.end for a in arrays) and key_hit(num_key(t.text), marked):
            add_scalar(i)

    # stable keys: the enclosing function (or file scope) + literal + n
    func_at: dict[int, str] = {}
    depth, cand, current = 0, "", ""
    for i, (t, pos, _) in enumerate(sig):
        if depth == 0 and t.kind == lexer.IDENT and i + 1 < len(sig) and texts[i + 1] == "(":
            cand = t.text
        if texts[i] == "{":
            if depth == 0 and i and texts[i - 1] == ")":
                current = cand
            depth += 1
        elif texts[i] == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                current = ""
        func_at[pos] = current
    sites = sorted(list(scalars.values()) + arrays, key=lambda s: s.start)
    seen: dict[tuple[str, str], int] = {}
    for s in sites:
        qual = func_at.get(s.start, "")
        ident = (qual, s.text if s.kind == "scalar" else "array")
        n = seen.get(ident, 0)
        seen[ident] = n + 1
        s.key = f"{rel}|{qual}|{ident[1]}|{n}"
    return FileSecrets(sites, first_include)


def c_dummy(site: Site) -> str:
    if site.kind == "array":
        return "{0}" if site.text.count("{") > 1 else "{" + ", ".join(["0"] * site.count) + "}"
    if site.is_float:
        return "(1.0f)" if site.text.endswith(("f", "F")) else "(1.0)"
    return "(1)"


def c_twin_header(entries: dict[str, str]) -> str:
    lines = [f"/* {TWIN_NOTE} */", "#ifndef DOPPEL_SECRETS_H", "#define DOPPEL_SECRETS_H"]
    lines += [f"#define {a} {d}" for a, d in sorted(entries.items())]
    return "\n".join(lines + ["#endif", ""])


def c_include_line(twin_rel: str) -> str:
    up = "../" * twin_rel.count("/")
    return f'#include "{up}{C_HEADER}" /* doppel */\n'


def strip_c_include(text: str) -> str:
    return C_INCLUDE_RE.sub("", text, count=1)
