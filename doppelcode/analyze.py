"""Identifier statistics and lexical kind inference."""

from __future__ import annotations

from dataclasses import dataclass

from . import lexer
from .lexer import COND_DIRECTIVES, IDENT, TEXT_DIRECTIVES, Token

MACRO, TYPE, FUNC, VAR = "macro", "type", "func", "var"
_PRIORITY = {VAR: 0, FUNC: 1, TYPE: 2, MACRO: 3}


@dataclass
class NameStats:
    kind: str = VAR
    code_uses: int = 0
    cond_uses: int = 0       # inside #if / #ifdef / #ifndef / #elif / #undef
    text_dir_uses: int = 0   # inside #pragma / #error / #warning / #line
    defined_macro: bool = False
    order: int = 0           # first-seen order, for stable numbering

    def promote(self, kind: str) -> None:
        if _PRIORITY[kind] > _PRIORITY[self.kind]:
            self.kind = kind

    @property
    def only_external_conditions(self) -> bool:
        """Used only in conditionals/pragmas and never #defined here: an external config macro."""
        return self.code_uses == 0 and not self.defined_macro


def _typedef_names(tokens: list[Token], sig: list[int], start: int) -> tuple[list[str], int]:
    """Names declared by the typedef starting at sig[start]. Returns (names, index after ';')."""
    names: list[str] = []
    brace = paren = 0
    pos = start + 1
    while pos < len(sig):
        t = tokens[sig[pos]]
        if t.directive is not None:
            pos += 1
            continue
        txt = t.text
        if txt == "{":
            brace += 1
        elif txt == "}":
            brace -= 1
        elif txt == "(":
            paren += 1
            # function-pointer typedef: ( * NAME )
            if (brace == 0 and pos + 3 < len(sig) and tokens[sig[pos + 1]].text == "*"
                    and tokens[sig[pos + 2]].kind == IDENT and tokens[sig[pos + 3]].text == ")"):
                names.append(tokens[sig[pos + 2]].text)
        elif txt == ")":
            paren -= 1
        elif brace == 0 and paren == 0 and t.kind == IDENT and pos + 1 < len(sig):
            nxt = tokens[sig[pos + 1]].text
            if nxt in (";", ",", "["):
                names.append(txt)
        if txt == ";" and brace == 0:
            return names, pos + 1
        pos += 1
    return names, pos


def analyze(tokens: list[Token], stats: dict[str, NameStats]) -> None:
    """Accumulate per-identifier statistics of one file into ``stats``."""
    sig = lexer.significant(tokens)
    for pos, k in enumerate(sig):
        t = tokens[k]
        if t.kind != IDENT:
            continue
        st = stats.get(t.text)
        if st is None:
            st = stats[t.text] = NameStats(order=len(stats))
        d = t.directive
        if d in COND_DIRECTIVES:
            st.cond_uses += 1
            continue
        if d in TEXT_DIRECTIVES:
            st.text_dir_uses += 1
            continue
        st.code_uses += 1
        prev = tokens[sig[pos - 1]] if pos > 0 else None
        nxt = tokens[sig[pos + 1]].text if pos + 1 < len(sig) else None
        if d == "define" and prev is not None and prev.kind == lexer.DIRECTIVE:
            st.defined_macro = True
            st.promote(MACRO)
        elif prev is not None and prev.text in ("struct", "union", "enum", "class", "namespace"):
            st.promote(TYPE)
        elif nxt == "(":
            st.promote(FUNC)

    pos = 0
    while pos < len(sig):
        t = tokens[sig[pos]]
        if t.kind == IDENT and t.text == "typedef" and t.directive is None:
            names, pos = _typedef_names(tokens, sig, pos)
            for name in names:
                if name in stats:
                    stats[name].promote(TYPE)
            continue
        pos += 1
