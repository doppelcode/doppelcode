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
    r'raise NotImplementedError\("(?:doppel|cobf): body withheld \((B_\d{4,})\)"\)'
    r"|\.\.\.  # cobf: body withheld \((B_\d{4,})\)"                     # cobf 0.5.0 twins
    r"|\{ /\* (?:doppel|cobf): body withheld \((B_\d{4,})\) \*/(?: (?:return|throw)\b[^;]*;)? \}")

_NOT_TYPE = re.compile(r"\b(?:static|extern|inline|__inline|__inline__|__forceinline|_Noreturn|virtual|explicit|"
                       r"constexpr|consteval|friend|register|__declspec\s*\([^)]*\)|"
                       r"__attribute__\s*\(\(.*?\)\))\s*|\[\[.*?\]\]\s*|template\s*<[^{};]*?>\s*")


def _id(m: re.Match) -> str:
    return next(g for g in m.groups() if g)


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
    text = _NOT_TYPE.sub("", " ".join(lines))
    text = re.sub(r"(?:\w+\s*(?:<[^<>]*>)?\s*::\s*)+$", "", text.strip())   # Class:: / ns:: before the name
    text = " ".join(text.split())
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


def restore(text: str, store: dict[str, dict]) -> str:
    """Put the real bodies back where the stubs are."""
    def back(m: re.Match) -> str:
        bid = _id(m)
        return store[bid]["body"] if bid in store else m.group(0)
    return STUB_RE.sub(back, text)


def stub_ids(text: str) -> set[str]:
    return {_id(m) for m in STUB_RE.finditer(text)}
