"""3-way merge of AI edits (already de-obfuscated) into the original file.

Uses ``git merge-file`` when available. Result kinds:
  "theirs"   - original untouched since last sync: take the AI version
  "ours"     - AI made no effective change: keep the original
  "merged"   - both changed different regions: clean merge
  "conflict" - overlapping changes: merged text contains conflict markers
  "nomerge"  - both changed and no merge tool is available
"""

from __future__ import annotations

import difflib
import shutil
import subprocess
import tempfile
from pathlib import Path

from .trust import which as _which      # b13: the search path only, never the current folder

CRLF = b"\r\n"
LF = b"\n"


def git_path() -> str | None:
    return _which("git")


def _eol(data: bytes) -> bytes:
    crlf = data.count(CRLF)
    return CRLF if crlf and crlf * 2 >= data.count(LF) else LF


def _to_eol(data: bytes, eol: bytes) -> bytes:
    data = data.replace(CRLF, LF)
    return data if eol == LF else data.replace(LF, eol)


def _restyle(merged_lf: bytes, ours: bytes) -> bytes:
    """The merge result (LF line ends) in the original's line-end style. When the original mixes CRLF and LF,
    every line kept from it keeps its own bytes; only the lines that changed take the usual style."""
    eol = _eol(ours)
    crlf = ours.count(CRLF)
    if crlf == 0 or crlf == ours.count(LF):
        return _to_eol(merged_lf, eol)
    ours_lines = ours.splitlines(keepends=True)
    new_lines = merged_lf.splitlines(keepends=True)
    key = lambda line: line.rstrip(b"\r\n")  # noqa: E731
    sm = difflib.SequenceMatcher(None, [key(x) for x in ours_lines], [key(x) for x in new_lines], autojunk=False)
    out: list[bytes] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out += ours_lines[i1:i2]
        else:
            out += [key(x) + (eol if x.endswith(LF) else b"") for x in new_lines[j1:j2]]
    return b"".join(out)


def merge3(ours: bytes, base: bytes | None, theirs: bytes, label: str = "file") -> tuple[str, bytes]:
    # Line ends do not take part in the merge: editors and agents rewrite them (an agent adds LF lines to a CRLF
    # file, the user's editor saves the whole file as CRLF again), and a line whose only change is its line end
    # would conflict with the AI's next change next to it. The three are merged with LF line ends and the result
    # gets the original's style back.
    ours_n = _to_eol(ours, LF)
    theirs_n = _to_eol(theirs, LF)
    base_n = _to_eol(base, LF) if base is not None else None
    if ours_n == theirs_n or theirs_n == base_n:
        return "ours", ours
    if base_n is not None and ours_n == base_n:
        return "theirs", _restyle(theirs_n, ours)
    git = git_path()
    if base_n is None or git is None:
        return "nomerge", theirs
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, data in (("ours", ours_n), ("base", base_n), ("theirs", theirs_n)):
            p = Path(tmp) / name
            p.write_bytes(data)
            paths.append(str(p))
        proc = subprocess.run(
            [git, "merge-file", "-p", "-L", f"{label} (original)", "-L", f"{label} (last sync)",
             "-L", f"{label} (AI)", *paths],
            cwd=tmp, capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode == 0:
        return "merged", _restyle(proc.stdout, ours)
    if 0 < proc.returncode < 128:
        return "conflict", _restyle(proc.stdout, ours)
    return "nomerge", theirs
