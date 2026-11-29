"""Exposure ledger: what code was made available to an AI, and when.

File ``.doppel/ledger.jsonl`` - one JSON object per line, append-only, kept forever (an audit trail):

    {"time": "...Z", "event": "export", "session": "s_0007", "file": "src/resample.c",
     "symbol": "resample_block", "kind": "body", "sha": "<hash of the normalised body>"}

Events: ``export`` (a function body or a secret alias written into the twin), ``msgobf`` (a message
hidden by the message tool contained a whole function body of the project), ``override`` (export ran
over an exposure budget). It records what was *made available*, not what an AI actually read.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import lexer
from . import pyparse
from .languages import LANGUAGES

LEDGER = "ledger.jsonl"
_SKIP = (lexer.WS, lexer.NEWLINE, lexer.COMMENT)
_NOT_FUNCS = {"if", "for", "while", "switch", "catch", "return", "sizeof", "do", "else", "using", "lock", "fixed",
              "foreach", "synchronized", "with", "elif", "try", "unsafe", "checked", "unchecked", "when", "until",
              "function", "typeof", "decltype", "alignof", "defined", "assert", "static_assert", "case", "throw",
              "new", "delete", "await", "yield", "in", "of", "is", "as", "not", "and", "or", "lambda"}
_SCOPES = {"class", "struct", "namespace", "interface", "enum", "record", "union", "impl", "object"}


@dataclass
class Function:
    symbol: str            # qualified name in the original: Class.method, namespace.func
    sha: str               # hash of the body with whitespace normalised
    start_line: int
    end_line: int
    body_start: int = -1   # character offsets of the body: '{' .. '}' inclusive, or Python's first
    body_end: int = -1     # statement (docstring included) .. end of the function


def body_hash(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text).strip().encode("utf-8", errors="surrogateescape")).hexdigest()[:16]


def functions(src: str, lang: str) -> list[Function]:
    """Functions (with bodies) of one source file. Python from the syntax tree, the others from the
    lexer: a name, its parameter list and a brace-matched body."""
    if lang == "python":
        return _python_functions(src)
    if lang not in LANGUAGES:
        return []
    toks, line, pos, offs = [], 1, 0, []
    for t in lexer.tokenize(src, lang):
        if t.kind not in _SKIP and t.directive is None:
            toks.append((t, line))
            offs.append(pos)
        line += t.text.count("\n")
        pos += len(t.text)
    texts = [t.text for t, _ in toks]
    lines = src.splitlines()
    out: list[Function] = []
    scopes: list[tuple[str, int]] = []         # (name, brace depth at which it ends)
    depth, i = 0, 0
    pending_scope: str | None = None
    while i < len(toks):
        t, ln = toks[i]
        if t.kind == lexer.IDENT and t.text in _SCOPES and i + 1 < len(toks) and toks[i + 1][0].kind == lexer.IDENT:
            pending_scope = toks[i + 1][0].text
        if texts[i] == "{":
            depth += 1
            if pending_scope:
                scopes.append((pending_scope, depth))
                pending_scope = None
        elif texts[i] == "}":
            if scopes and scopes[-1][1] == depth:
                scopes.pop()
            depth -= 1
        elif texts[i] == ";":
            pending_scope = None
        elif t.kind == lexer.IDENT and t.text not in _NOT_FUNCS and i + 1 < len(toks) and texts[i + 1] == "(":
            j, d = i + 1, 0
            while j < len(toks):                               # the parameter list
                d += texts[j] == "("
                d -= texts[j] == ")"
                if d == 0:
                    break
                j += 1
            k = j + 1
            if k < len(toks) and texts[k] == ":" and (k + 1 >= len(toks) or texts[k + 1] != ":"):
                d = 0                                          # C++ constructor: skip the initializer list
                while k < len(toks) and k - j < 200 and not (texts[k] == "{" and d == 0):
                    d += texts[k] == "("
                    d -= texts[k] == ")"
                    k += 1
            while k < len(toks) and texts[k] not in ("{", ";", "=", ",", ")") and k - j < 12:
                k += 1                                         # const, noexcept, throws X, -> T
            is_call = i > 0 and texts[i - 1] in (".", "new", "=", "return")
            if k < len(toks) and texts[k] == "{" and not is_call:
                e, d = k, 0
                while e < len(toks):
                    d += texts[e] == "{"
                    d -= texts[e] == "}"
                    if d == 0:
                        break
                    e += 1
                end_line = toks[min(e, len(toks) - 1)][1]
                prefix = ".".join(s for s, _ in scopes)
                name = (prefix + "." if prefix else "") + t.text.replace("::", ".")
                if i >= 2 and texts[i - 1] == "::":
                    name = toks[i - 2][0].text + "." + name
                elif i >= 3 and texts[i - 1] == ":" and texts[i - 2] == ":":
                    name = (prefix + "." if prefix else "") + toks[i - 3][0].text + "." + t.text
                n = sum(1 for f in out if f.symbol == name or f.symbol.startswith(name + "#"))
                if n:
                    name += f"#{n + 1}"                        # overloads: checksum, checksum#2
                body = "\n".join(lines[ln - 1:end_line])
                e_last = min(e, len(toks) - 1)
                out.append(Function(name, body_hash(body), ln, end_line, offs[k],
                                    offs[e_last] + len(texts[e_last])))
                i = e + 1
                continue
        i += 1
    return out


def _python_functions(src: str) -> list[Function]:
    try:
        tree = pyparse.parse(src)
    except SyntaxError:
        return []
    lines = src.splitlines()
    keep = src.splitlines(keepends=True)
    starts = [0]
    for ln in keep:
        starts.append(starts[-1] + len(ln))

    def offset(lineno: int, col_bytes: int) -> int:
        text = keep[lineno - 1] if lineno - 1 < len(keep) else ""
        return starts[lineno - 1] + len(text.encode("utf-8", errors="surrogateescape")[:col_bytes].decode("utf-8", errors="ignore"))

    out: list[Function] = []

    def visit(node, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                end = child.end_lineno or child.lineno
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                first = child.body[0]
                out.append(Function(name, body_hash("\n".join(lines[start - 1:end])), start, end,
                                    offset(first.lineno, first.col_offset),
                                    offset(child.end_lineno, child.end_col_offset)))
                visit(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")
            else:
                visit(child, prefix)
    visit(tree, "")
    return out


# ---------------------------------------------------------------------------------------------- file
def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read(state_dir: Path) -> list[dict]:
    p = state_dir / LEDGER
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue                                   # a damaged line never stops the report
    return out


def append(state_dir: Path, events: list[dict]) -> None:
    if not events:
        return
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / LEDGER).open("a", encoding="utf-8") as fh:
        for e in events:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")


def last_sent(events: list[dict]) -> dict[tuple[str, str], dict]:
    """(file, symbol) -> the last body event."""
    out: dict[tuple[str, str], dict] = {}
    for e in events:
        if e.get("kind") == "body":
            out[(e.get("file", ""), e.get("symbol", ""))] = e
    return out


def folder_of(rel: str) -> str:
    return rel.rsplit("/", 1)[0] + "/" if "/" in rel else "./"


# ---------------------------------------------------------------------------------------------- msgobf
def record_message(project_root: Path, text: str, lang: str | None, state_dir_name: str | None = None) -> int:
    """The message tool hid ``text`` for an AI: log every whole function body of the project in it.
    Returns the number of bodies found. Never raises (the message tool must not fail because of it)."""
    try:
        from .project import Project
        if not lang:
            return 0
        found = {f.sha: f for f in functions(text, lang)}
        if not found:
            return 0
        proj = Project(project_root)
        files, _ = proj.scan()
        events = []
        for f in files:
            if f.excluded or f.mode != lang and not (lang in ("c", "cpp") and f.mode in ("c", "cpp")):
                continue
            for fn in functions(f.data.decode("utf-8", errors="replace"), f.mode):
                if fn.sha in found:
                    events.append({"time": now(), "event": "msgobf", "session": "msgobf", "file": f.rel,
                                   "symbol": fn.symbol, "kind": "body", "sha": fn.sha})
        append(Path(project_root) / state_dir_name if state_dir_name else proj.state_dir, events)
        return len(events)
    except Exception:                                      # noqa: BLE001 - logging only
        return 0
