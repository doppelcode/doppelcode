"""Withheld functions: the AI sees a function's signature, not its body.

Chosen in ``.doppel/config.json`` (or the desktop app's outline):

    "core_functions": ["dsp/filter.c::design_lowpass", "detector.py::Detector.classify", "detector.py::Detector"]
    "core_modules":   ["dsp/", "secret_algo.py"]          # every function of these files / folders

In the twin each body becomes a stub with an id (``B_0001``); the vault keeps the real body, and
``import`` puts it back byte for byte. Calls still work (the twin keeps the signature), and the
twin still parses (Python) / compiles to objects (C, C++). An AI edit of a stub is a change request:
the file is not merged until it is accepted (``--accept B_0001``).
"""

from __future__ import annotations

import re

from . import ledger

PREFIX = "B_"
LANGS = ("python", "c", "cpp")
# Python: fails loudly where it is called, not later with a None.
PY_STUB = 'raise NotImplementedError("doppel: body withheld ({id})")'
# C / C++: a non-void function returns a zero value, so the twin builds with -Werror=return-type.
C_STUB = "{{ /* doppel: body withheld ({id}) */{ret} }}"
STUB_RE = re.compile(
    r'raise NotImplementedError\("(?:doppel|cobf): body withheld \((B_(?:\d{1,3}_)?\d{4,})\)"\)'
    r"|\.\.\.  # cobf: body withheld \((B_(?:\d{1,3}_)?\d{4,})\)"                     # cobf 0.5.0 twins
    r"|\{ /\* (?:doppel|cobf): body withheld \((B_(?:\d{1,3}_)?\d{4,})\) \*/(?: (?:return|throw)\b[^;]*;)? \}")

# What stands before a return type and is no part of it: a word, or one of four forms with an end (see cut_not_type)
_NOT_TYPE_RE = re.compile(r"\b(?:static|extern|inline|__inline|__inline__|__forceinline|_Noreturn|virtual|explicit|"
                          r"constexpr|consteval|friend|register)|\b__declspec\s*(?P<declspec>\()|"
                          r"\b__attribute__\s*(?P<attribute>\(\()|(?P<brackets>\[\[)|template\s*(?P<template><)")
_ENDS = {"declspec": ")", "attribute": "))", "brackets": "]]"}
_TEMPLATE_ARGS_RE = re.compile(r"[^{};>]*")
_SPACES_RE = re.compile(r"\s*")


def _id(m: re.Match) -> str:
    return next(g for g in m.groups() if g)


def cut_not_type(text: str) -> str:
    """``text`` (one line) without `static`, `__declspec(...)`, `__attribute__((...))`, `[[...]]`, `template <...>` and
    the like. Each form goes to its first end. One without an end stays, and the search goes on one character later.
    Where the last end is, and where a template's '>' was looked for in vain, is remembered: looking again from every
    opening took minutes in a long row of openings."""
    last = {form: text.rfind(end) for form, end in _ENDS.items()}
    no_template_end = -1                                # no '>' from the last opening that failed up to this place
    out: list[str] = []
    done = pos = 0
    while m := _NOT_TYPE_RE.search(text, pos):
        form, start = m.lastgroup, m.end()
        end = -1
        if form is None:                                # a word
            end = start
        elif form == "template":
            if start > no_template_end:
                stop = _TEMPLATE_ARGS_RE.match(text, start).end()
                if text.startswith(">", stop):
                    end = stop + 1
                else:
                    no_template_end = stop              # one of '{', '}', ';' or the end of the text
        elif start <= last[form]:
            end = text.find(_ENDS[form], start) + len(_ENDS[form])
        if end < 0:
            pos = m.start() + 1
            continue
        out.append(text[done:m.start()])
        done = pos = _SPACES_RE.match(text, end).end()
    return "".join(out) + text[done:]


# `Class::`, `ns ::`, `T<int>::`, one or more in a row, written backwards
_QUALIFIER_RE = re.compile(r"(?:\s*::(?:\s*>[^<>]*<)?\s*\w+)+")


def cut_qualifier(text: str) -> str:
    """``text`` without the `Class::` / `ns::` at its end. Read backwards from the end, where there is one way only:
    a search from the front began again at every character, and a very long type did not end."""
    m = _QUALIFIER_RE.match(text[::-1])
    return text[:len(text) - m.end()] if m else text


def return_type(src: str, body_start: int, symbol: str) -> str | None:
    """C / C++ return type written before the function name ('' for constructors / destructors,
    None when it cannot be read, e.g. a function returning a function pointer)."""
    name = re.split(r"[.:]", symbol.split("#")[0])[-1]
    head = src[:body_start]
    hits = list(re.finditer(r"(?<![\w~])%s\s*\(" % re.escape(name), head))
    if not hits:
        return None
    before = head[:hits[-1].start()]
    cut = max([before.rfind(c) + len(c) for c in (";", "}", "{", "*/") if c in before] + [0])
    lines = [ln.split("//")[0] for ln in before[cut:].splitlines() if not ln.strip().startswith("#")]
    text = cut_not_type(" ".join(lines))
    text = " ".join(cut_qualifier(text.strip()).split())
    if "(" in text or "[" in text or text.endswith("~"):
        return None if "(" in text or "[" in text else ""
    return text


_RET_TYPE_RE = re.compile(r"(\*/ return \()([^;]*)(\)\{0\}; \}$)")


def translate_stub(text: str, word) -> str:
    """Rename the identifiers of a C stub's return type with the twin's names (word: name -> twin name)."""
    return _RET_TYPE_RE.sub(lambda m: m.group(1) + re.sub(r"[A-Za-z_]\w*", lambda w: word(w.group(0)),
                                                          m.group(2)) + m.group(3), text)


def stub(lang: str, bid: str, ret_type: str | None = "void") -> str:
    if lang == "python":
        return PY_STUB.format(id=bid)
    t = ret_type
    if t is None or t in ("", "void") or re.fullmatch(r"(?:const\s+)?void", t or ""):
        ret = ""                                           # void, constructor, destructor, unknown
    elif lang == "cpp":
        ret = " throw 0;" if "&" in t or t in ("auto", "decltype(auto)") else " return {};"
    else:
        ret = f" return ({t}){{0}};"                       # C99 compound literal: scalars, pointers, structs
    return C_STUB.format(id=bid, ret=ret)


def chosen(rel: str, symbol: str, cfg: dict) -> bool:
    """Is this function withheld by the config? ``rel::Class`` withholds every method of the class."""
    for m in cfg.get("core_modules", []):
        m = m.replace("\\", "/")
        if rel == m or (m.endswith("/") and rel.startswith(m)) or rel.startswith(m.rstrip("/") + "/"):
            return True
    base = symbol.split("#")[0]
    for entry in cfg.get("core_functions", []):
        f, sep, sym = entry.partition("::")
        if sep and f.replace("\\", "/") == rel and (sym == symbol or sym == base or base.startswith(sym + ".")):
            return True
    return False


def active(cfg: dict) -> bool:
    return bool(cfg.get("core_modules") or cfg.get("core_functions"))


class Plan:
    """The withheld functions of one export: file -> {body start: (body end, stub)}."""

    def __init__(self, vault):
        self.vault = vault
        self.store: dict[str, dict] = vault.data.setdefault("withheld", {})
        self.ids: dict[str, str] = vault.data.setdefault("withheld_ids", {})
        self.files: dict[str, dict[int, tuple[int, str]]] = {}
        self.symbols: dict[str, set[str]] = {}
        # released for the next export only (`doppel withhold release B_0001`): the body goes to the twin
        self.released: set[str] = set(vault.data.get("withheld_release", []))

    @property
    def count(self) -> int:
        return sum(len(v) for v in self.files.values())

    def add(self, rel: str, src: str, lang: str, cfg: dict) -> None:
        if lang not in LANGS:
            return
        spans: list[tuple[int, int, str]] = []
        for fn in ledger.functions(src, lang):
            if fn.body_start < 0 or not chosen(rel, fn.symbol, cfg) or f"{rel}::{fn.symbol}" in self.released:
                continue
            if any(a <= fn.body_start and fn.body_end <= b for a, b, _, _ in spans):
                continue                                        # nested in a function already withheld
            if lang == "python":                                # a trailing "# comment" belongs to the body
                eol = src.find("\n", fn.body_end)
                eol = len(src) if eol < 0 else eol
                if src[fn.body_end:eol].strip().startswith("#"):
                    fn.body_end = len(src[:eol].rstrip("\r"))
            key = f"{rel}::{fn.symbol}"
            bid = self.ids.get(key)
            if bid is None:
                bid = self.vault.new_name(PREFIX, set())
                self.ids[key] = bid
            self.store[bid] = {"file": rel, "symbol": fn.symbol, "body": src[fn.body_start:fn.body_end]}
            ret = None if lang == "python" else return_type(src, fn.body_start, fn.symbol)
            spans.append((fn.body_start, fn.body_end, bid, ret))
        if spans:
            self.files[rel] = {a: (b, stub(lang, bid, ret)) for a, b, bid, ret in spans}
            self.symbols[rel] = {self.store[bid]["symbol"] for _, _, bid, _ in spans}


# -- doppel withhold add / remove ---------------------------------------------------------------
# The editor extension called its own config writer and its own port of the function parser; the CLI owns the edit
# now. An entry with "::" is a function (core_functions); any other entry is a file or folder (core_modules, a folder
# written with a trailing "/"). The same normalization as the extension: "\" is "/", a trailing "/" does not make
# two module entries different.

_SYMBOL_RE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


def _safe_rel(text: str, what: str) -> str:
    from .project import DoppelError
    rel = text.strip().replace("\\", "/").rstrip("/")
    parts = rel.split("/")
    if (not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel)
            or any(p in ("", ".", "..") for p in parts)):
        raise DoppelError(f"{what} {text!r}: give a path inside the project, relative to its folder "
                          "(no absolute path, no '..')")
    return rel


def same_module(a: str, b: str) -> bool:
    return a.replace("\\", "/").rstrip("/") == b.replace("\\", "/").rstrip("/")


def _refuse_a_link(project, text: str, rel: str) -> None:
    """Before anything looks at the file: a link on the way to it that is not followed."""
    from .project import DoppelError
    why = project.left_out(rel)
    if why:
        raise DoppelError(f"{text!r} is not opened: {why}")


def parse_entry(project, text: str, check: bool) -> tuple[str, str]:
    """(config key, entry as written to the config). ``check`` (add): the file or folder must be in the project, and
    a function must be one the parser finds in its file (``file::Class`` names every method of a class)."""
    from .project import DoppelError, decode
    if "::" in text:
        f, _, sym = text.partition("::")
        rel = _safe_rel(f, "the file of")
        if not _SYMBOL_RE.fullmatch(sym):
            raise DoppelError(f"{text!r}: give a function as FILE::NAME (a method as FILE::Class.method)")
        if check:
            _refuse_a_link(project, text, rel)
            path = project.root / rel
            if not path.is_file():
                raise DoppelError(f"{text!r}: no such file in the project: {rel}")
            lang = project._mode_for(rel)
            if lang not in LANGS:
                raise DoppelError(f"{text!r}: functions can be withheld in Python, C and C++ files only")
            names = {fn.symbol.split("#")[0] for fn in ledger.functions(decode(path.read_bytes()), lang)}
            if not any(n == sym or n.startswith(sym + ".") for n in names):
                raise DoppelError(f"{text!r}: no function {sym} in {rel}")
        return "core_functions", f"{rel}::{sym}"
    rel = _safe_rel(text, "")
    if check:
        _refuse_a_link(project, text, rel)
        path = project.root / rel
        if not path.exists():
            raise DoppelError(f"{text!r}: no such file or folder in the project")
        return "core_modules", rel + "/" if path.is_dir() else rel
    return "core_modules", rel + ("/" if text.strip().replace("\\", "/").endswith("/") else "")


def edit(project, action: str, texts: list[str]) -> dict:
    """``withhold add`` / ``remove``: every entry is read first (one bad entry changes nothing), then the config is
    written once. Returns {"changed": [{key, entry}], "unchanged": [...], "strings_hidden": bool}."""
    from .config import PROTECTION_KEYS, set_config_values, user_config
    entries = [parse_entry(project, t, check=action == "add") for t in texts]
    user = user_config(project.root)
    lists = {k: list(user.get(k) or []) for k in ("core_functions", "core_modules")}
    changed, unchanged = [], []
    for key, entry in entries:
        cur = lists[key]
        hit = [e for e in cur if (same_module(e, entry) if key == "core_modules" else e == entry)]
        if action == "add" and not hit:
            cur.append(entry)
            changed.append({"key": key, "entry": entry})
        elif action == "remove" and hit:
            lists[key] = [e for e in cur if e not in hit]
            changed.append({"key": key, "entry": hit[0]})
        else:
            unchanged.append({"key": key, "entry": entry})
    before = any(user.get(k) for k in PROTECTION_KEYS)
    if changed:
        set_config_values(project.root, {k: v for k, v in lists.items() if v != list(user.get(k) or [])})
    after = any((lists.get(k) if k in lists else user.get(k)) for k in PROTECTION_KEYS)
    return {"changed": changed, "unchanged": unchanged,
            "strings_hidden": "strings" not in user and after and not before}


def restore(text: str, store: dict[str, dict]) -> str:
    """Put the real bodies back where the stubs are."""
    def back(m: re.Match) -> str:
        bid = _id(m)
        return store[bid]["body"] if bid in store else m.group(0)
    return STUB_RE.sub(back, text)


def stub_ids(text: str) -> set[str]:
    return {_id(m) for m in STUB_RE.finditer(text)}
