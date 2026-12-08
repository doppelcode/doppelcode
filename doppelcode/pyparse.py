"""ast.parse for project and library sources. Their SyntaxWarnings (for example an invalid escape sequence
in a regex string) come from the code being read, not from DoppelCode, so they are not printed."""

from __future__ import annotations

import ast
import re
import warnings


BOM = "﻿"
_BOM_BYTES = len(BOM.encode("utf-8"))

# A byte that is not UTF-8 is decoded with surrogateescape to one character U+DC80..U+DCFF, which ast.parse
# cannot take (it encodes the text as strict UTF-8). For parsing it stands as one ASCII control character: one
# character and one byte, like the escaped byte written back, so every position stays the same. The string
# values get their bytes back after parsing.
_ESCAPED = re.compile("[\udc80-\udcff]")
_STAND_IN = "\x01"
# lines as the Python tokenizer counts them (a form feed or a file separator does not end a line)
_LINE = re.compile(r"[^\r\n]*(?:\r\n?|\n)|[^\r\n]+\Z")


def has_escaped(text: str) -> bool:
    """True when the text holds a byte that is not UTF-8 (decoded with surrogateescape)."""
    return _ESCAPED.search(text) is not None


def stand_in(src: str) -> str:
    """The text with each byte that is not UTF-8 replaced by one ASCII character (same positions), for the
    standard functions that encode the text as strict UTF-8, such as ast.get_source_segment."""
    return _ESCAPED.sub(_STAND_IN, src) if isinstance(src, str) else src


def parse(src: str, **kwargs) -> ast.AST:
    """A text that starts with a byte order mark is parsed without it, as Python reads such a file; the column
    offsets on line 1 then count the mark again, so they still match the text that holds it.

    A byte that is not UTF-8 (decoded with surrogateescape) is parsed as a stand-in character: in a comment or
    a string it is read as text, elsewhere it is still a syntax error. Each string value gets the bytes of its
    own literal back; in a bytes literal it is a syntax error, as Python reports it."""
    marked = isinstance(src, str) and src.startswith(BOM)
    escaped = isinstance(src, str) and _ESCAPED.search(src) is not None
    text = stand_in(src) if escaped else src
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        tree = ast.parse(text[1:] if marked else text, **kwargs)
    if marked:
        for node in ast.walk(tree):
            if getattr(node, "lineno", None) == 1 and getattr(node, "col_offset", None) is not None:
                node.col_offset += _BOM_BYTES
            if getattr(node, "end_lineno", None) == 1 and getattr(node, "end_col_offset", None) is not None:
                node.end_col_offset += _BOM_BYTES
    if escaped:
        _restore_bytes(tree, src)
    return tree


def _segment(lines: list[str], node: ast.AST) -> str:
    """The source text of a node, from its positions (UTF-8 byte columns, one byte per escaped byte)."""
    first, last = getattr(node, "lineno", None), getattr(node, "end_lineno", None)
    start, end = getattr(node, "col_offset", None), getattr(node, "end_col_offset", None)
    if None in (first, last, start, end) or not 1 <= first <= last <= len(lines):
        return ""

    def cut(line: str, a: int | None, b: int | None) -> str:
        return line.encode("utf-8", errors="surrogateescape")[a:b].decode("utf-8", errors="surrogateescape")

    if first == last:
        return cut(lines[first - 1], start, end)
    return "".join([cut(lines[first - 1], start, None), *lines[first:last - 1], cut(lines[last - 1], None, end)])


def _restore_bytes(tree: ast.AST, src: str) -> None:
    """Put the escaped bytes back into the string values: the stand-ins of a string literal (or of the text
    pieces of an f-string) are, in order, the escaped bytes of its source text. A literal whose counts differ
    (a stand-in written as an escape sequence, a byte in a nested literal) keeps its value."""
    lines = _LINE.findall(src)
    pieces: set[int] = set()
    for node in ast.walk(tree):                         # a parent comes before its children
        if isinstance(node, ast.JoinedStr):
            parts = [v for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
            pieces.update(id(v) for v in parts)
            _put_back(parts, _segment(lines, node))
        elif isinstance(node, ast.Constant) and id(node) not in pieces:
            if isinstance(node.value, bytes) and _ESCAPED.search(_segment(lines, node)):
                raise SyntaxError("bytes can only contain ASCII literal characters",
                                  (None, node.lineno, node.col_offset + 1, None))
            if isinstance(node.value, str) and _STAND_IN in node.value:
                _put_back([node], _segment(lines, node))


def _put_back(parts: list[ast.Constant], text: str) -> None:
    found = _ESCAPED.findall(text)
    if not found or sum(p.value.count(_STAND_IN) for p in parts) != len(found):
        return
    it = iter(found)
    for p in parts:
        if _STAND_IN in p.value:
            p.value = "".join(next(it) if ch == _STAND_IN else ch for ch in p.value)
