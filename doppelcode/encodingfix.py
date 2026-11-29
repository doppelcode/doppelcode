"""Files that are not UTF-8 (Windows-1255 Hebrew comments, Windows-1252 degree or micro signs).

DoppelCode keeps every file's bytes: text is decoded as UTF-8 with ``surrogateescape``, so a byte that is not
UTF-8 travels as a surrogate and is written back unchanged. The twin therefore has the original's encoding too.
An AI agent's editor often does not: it opens the twin file as UTF-8 and saves it that way, which turns every
such byte into U+FFFD, or it guesses the code page and saves real characters as UTF-8. Import would then write
those bytes into the original on lines the AI never touched.

``repair`` compares the AI's version (after reverse translation) with the base (the original's bytes at the
last sync). A line whose only difference is that encoding damage gets the base line's bytes back. Lines the AI
really changed are written in the file's code page when it can be told from the repaired lines, so the
original does not end up in two encodings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Single-byte code pages tried in this order; the one that explains the most lines wins.
CANDIDATES = ("cp1255", "cp1252", "cp1251", "cp1250", "cp1253", "cp1254", "cp1256", "cp1257", "cp1258")

_SURROGATES = re.compile("[\udc80-\udcff]+")
_FFFD_RUN = re.compile("�+")


@dataclass
class Repair:
    data: bytes
    lines: int = 0                # lines given back their original bytes
    encoding: str | None = None   # the code page the AI's editor used, when it could be told
    reencoded: int = 0            # changed lines written in that code page
    left_utf8: int = 0            # changed lines with characters the code page does not have (left as UTF-8)


def _dec(data: bytes) -> str:
    return data.decode("utf-8", errors="surrogateescape")


def _enc(text: str) -> bytes:
    return text.encode("utf-8", errors="surrogateescape")


def _split(text: str) -> list[tuple[str, str]]:
    """(content, line end) pairs; the line end is '' for a last line without one."""
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        out.append((body, line[len(body):]))
    return out


def repair(theirs: bytes, base: bytes | None) -> Repair:
    """``theirs`` with the lines that only lost the base's encoding given back their original bytes."""
    if base is None:
        return Repair(theirs)
    base_text = _dec(base)
    if not _SURROGATES.search(base_text):
        return Repair(theirs)                     # the original is UTF-8 (or ASCII): nothing to repair
    their_text = _dec(theirs)
    if _SURROGATES.search(their_text) or their_text.isascii():
        return Repair(theirs)                     # still the original's encoding, or no candidate lines

    by_fffd: dict[str, str | None] = {}
    by_cp: dict[str, dict[str, str | None]] = {cp: {} for cp in CANDIDATES}

    def put(table: dict[str, str | None], key: str, body: str) -> None:
        if table.get(key, body) != body:
            table[key] = None                     # two different base lines look the same: ambiguous
        else:
            table[key] = body

    for body, _ in _split(base_text):
        if not _SURROGATES.search(body):
            continue
        put(by_fffd, _SURROGATES.sub("�", body), body)
        raw = _enc(body)
        for cp in CANDIDATES:
            try:
                put(by_cp[cp], raw.decode(cp), body)
            except UnicodeDecodeError:
                pass

    lines = _split(their_text)
    out: list[str] = []
    fixed = 0
    votes: dict[str, int] = {}
    unmatched: list[int] = []
    for i, (body, end) in enumerate(lines):
        if body.isascii():
            out.append(body + end)
            continue
        hit = None
        if "�" in body:
            hit = by_fffd.get(_FFFD_RUN.sub("�", body))
        else:
            for cp in CANDIDATES:
                h = by_cp[cp].get(body)
                if h is not None:
                    hit = h
                    votes[cp] = votes.get(cp, 0) + 1
        if hit is not None:
            out.append(hit + end)
            fixed += 1
        else:
            out.append(body + end)
            unmatched.append(i)

    rep = Repair(theirs, lines=fixed)
    if not fixed:
        return rep
    if votes:
        rep.encoding = max(CANDIDATES, key=lambda cp: (votes.get(cp, 0), -CANDIDATES.index(cp)))
        for i in unmatched:
            body, end = lines[i]
            if "�" in body:
                continue
            try:
                out[i] = _dec(body.encode(rep.encoding)) + end
                rep.reencoded += 1
            except UnicodeEncodeError:
                rep.left_utf8 += 1
    rep.data = _enc("".join(out))
    return rep
