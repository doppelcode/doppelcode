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
    # the project declares the name (a macro, a typedef, a struct / union / enum tag with a body,
    # a variable, parameter or function name after its type); type_uses: written as the type of a declaration
    declared: bool = False
    type_uses: int = 0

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


# words that can stand right before a name without being its type
_NOT_A_TYPE = frozenset("return else goto case sizeof do typedef struct union enum class namespace new delete throw "
                        "co_return co_yield operator template typename using public private protected".split())
_DECL_END = frozenset((";", "=", ",", "[", "(", ")", ":"))
_TYPE_BEFORE = frozenset((";", "{", "}", "(", ",", ")", ":", "<"))


def _declared_after_type(tokens: list[Token], sig: list[int], pos: int) -> int | None:
    """When the name at sig[pos] is declared by a C declaration ('acc40_t total;', 'int f(',
    'sat16 *p = ...'), the position of the name written as its type; else None. 'a * b' in an expression is not
    one: the type must start a declaration (after ';', '{', '(', ',', a qualifier or another type word)."""
    nxt = tokens[sig[pos + 1]].text if pos + 1 < len(sig) else None
    if nxt not in _DECL_END:
        return None
    p = pos - 1
    while p >= 0 and tokens[sig[p]].text in ("*", "&", "&&", "const", "volatile", "restrict"):
        p -= 1
    if p < 0:
        return None
    t = tokens[sig[p]]
    if t.kind != IDENT or t.text in _NOT_A_TYPE or t.directive is not None:
        return None
    before = tokens[sig[p - 1]] if p > 0 else None
    if before is None or before.text in _TYPE_BEFORE or (before.kind == IDENT and before.text not in _NOT_A_TYPE):
        return p
    return None


_OPEN = {")": "(", "]": "[", "}": "{"}
_POINTER_PARTS = ("*", "&", "&&", "const", "volatile", "restrict")


def _skip_pointer_parts(tokens: list[Token], sig: list[int], p: int) -> int:
    while p >= 0 and tokens[sig[p]].text in _POINTER_PARTS:
        p -= 1
    return p


def _statement_start(tokens: list[Token], sig: list[int], p: int) -> int | None:
    """The first position of the statement that holds sig[p], walking back over nested brackets; None when sig[p]
    sits inside an open '(' or '[' (call arguments, a for header, an index)."""
    closers: list[str] = []
    while p >= 0:
        txt = tokens[sig[p]].text
        if txt in _OPEN:
            closers.append(_OPEN[txt])
        elif txt in ("(", "[", "{"):
            if closers:
                closers.pop()
            elif txt == "{":
                return p + 1
            else:
                return None
        elif not closers and txt in (";", "}"):
            return p + 1
        p -= 1
    return 0


def _later_declarator(tokens: list[Token], sig: list[int], pos: int) -> bool:
    """'int total, accum;': the name at sig[pos] follows a comma in a statement whose first declarator follows its
    type, so it is declared too. 'g(total, accum)' and 'y = x, accum;' are not declarations."""
    p = _skip_pointer_parts(tokens, sig, pos - 1)
    if p < 0 or tokens[sig[p]].text != ",":
        return False
    start = _statement_start(tokens, sig, p)
    if start is None:
        return False
    depth = 0
    for q in range(start, p):
        txt = tokens[sig[q]].text
        if txt in ("(", "[", "{"):
            depth += 1
        elif txt in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and tokens[sig[q]].kind == IDENT and tokens[sig[q + 1]].text in _DECL_END:
            # the first declarator ('total' in 'static int total = 2, *accum;')
            return _declared_after_type(tokens, sig, q) is not None
    return False


def _enum_constant(tokens: list[Token], sig: list[int], pos: int) -> bool:
    """'enum mode { lin, sat = 2 };': a name at the top of an enum body, first or after a comma."""
    prev = tokens[sig[pos - 1]].text if pos > 0 else None
    nxt = tokens[sig[pos + 1]].text if pos + 1 < len(sig) else None
    if prev not in ("{", ",") or nxt not in (",", "=", "}"):
        return False
    p, closers = pos - 1, 0
    while p >= 0:
        txt = tokens[sig[p]].text
        if txt in _OPEN:
            closers += 1
        elif txt in ("(", "[", "{"):
            if closers:
                closers -= 1
            elif txt != "{":
                return False
            else:
                break
        elif not closers and txt == ";":
            return False
        p -= 1
    if p < 0:
        return False
    # 'enum {', 'enum tag {', 'enum class tag {', 'enum tag : base {'
    for q in range(p - 1, max(p - 6, -1), -1):
        txt = tokens[sig[q]].text
        if txt == "enum":
            return True
        if txt in (";", "{", "}", "(", ")", "="):
            return False
    return False


def _function_pointer(tokens: list[Token], sig: list[int], pos: int) -> bool:
    """'int (*fract)(void);', 'int (*fract[4])(int);': the name in a pointer declarator in parentheses after a type.
    A call through a pointer ('(*fract)(x)') has no type before the '('."""
    p = _skip_pointer_parts(tokens, sig, pos - 1)
    if p == pos - 1 or p < 1 or tokens[sig[p]].text != "(":
        return False
    q = pos + 1
    if q < len(sig) and tokens[sig[q]].text == "[":
        depth = 0
        while q < len(sig):
            txt = tokens[sig[q]].text
            depth += txt == "["
            depth -= txt == "]"
            q += 1
            if depth == 0:
                break
    if q + 1 >= len(sig) or tokens[sig[q]].text != ")" or tokens[sig[q + 1]].text not in ("(", "["):
        return False
    t = tokens[sig[p - 1]]
    return t.kind == IDENT and t.text not in _NOT_A_TYPE and t.directive is None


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
            st.declared = True
            st.promote(MACRO)
        elif prev is not None and prev.text in ("struct", "union", "enum", "class", "namespace"):
            st.promote(TYPE)
            if nxt in ("{", ";", ":"):
                st.declared = True
        elif nxt == "(":
            st.promote(FUNC)
        if d is None and prev is not None:
            p = _declared_after_type(tokens, sig, pos)
            if p is not None:
                st.declared = True
                tname = tokens[sig[p]].text
                tst = stats.get(tname)
                if tst is not None:
                    tst.type_uses += 1
            elif (_later_declarator(tokens, sig, pos) or _enum_constant(tokens, sig, pos)
                  or _function_pointer(tokens, sig, pos)):
                st.declared = True

    pos = 0
    while pos < len(sig):
        t = tokens[sig[pos]]
        if t.kind == IDENT and t.text == "typedef" and t.directive is None:
            names, pos = _typedef_names(tokens, sig, pos)
            for name in names:
                if name in stats:
                    stats[name].promote(TYPE)
                    stats[name].declared = True
            continue
        pos += 1
