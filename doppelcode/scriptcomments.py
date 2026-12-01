"""Comments in script files (0.7.0b11): shell, Perl, PowerShell, batch, awk and other scripts with a '#!' line, which
builds and tests often run. With comments "hide" they are replaced like code comments (# cmt_0001, REM cmt_0001,
:: cmt_0001, <# cmt_0001 #>, same line count) and import puts them back; before 0.7.0b11 they stayed in the twin.

The rules are conservative: a wrongly hidden "comment" would change a script the build runs.

  shell (sh, bash)   full-line '#' comments, and '#' after whitespace outside quotes; heredoc bodies are left alone;
                     '$#' and '${#x}' are not comments
  perl               full-line '#' comments only ('#' can be a regex delimiter); POD and everything after
                     __END__ / __DATA__ are left alone, so are heredoc bodies
  powershell         as shell (quotes ' and "; backtick escapes), plus '<# ... #>' blocks that start a line and
                     end a line; '#requires' lines stay
  batch              REM and :: lines
  hash               (awk, python and other '#!' scripts) full-line '#' comments only
The first line's '#!' always stays.
"""

from __future__ import annotations

import re

EXT_KIND = {".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ksh": "shell", ".pl": "perl", ".pm": "perl",
            ".ps1": "powershell", ".psm1": "powershell", ".bat": "batch", ".cmd": "batch", ".awk": "hash"}
_HEREDOC_SHELL_RE = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w.]*)\2")
_HEREDOC_PERL_RE = re.compile(r"<<(~?)[ \t]*(['\"]?)([A-Za-z_]\w*)\2")
_BATCH_RE = re.compile(r"^([ \t]*@?)((?:[Rr][Ee][Mm])(?=[ \t]|$).*|::.*)$")
_POD_START_RE = re.compile(r"^=[a-zA-Z]")


def script_kind(rel: str, text: str) -> str | None:
    """The comment rules for a text file, or None (not a script)."""
    name = rel.rsplit("/", 1)[-1].lower()
    dot = name.rfind(".")
    kind = EXT_KIND.get(name[dot:]) if dot > 0 else None
    if kind:
        return kind
    if text.startswith("#!"):
        first = text.split("\n", 1)[0].lower()
        if "perl" in first:
            return "perl"
        if re.search(r"\b(?:ba|z|k)?sh\b", first):
            return "shell"
        if "pwsh" in first or "powershell" in first:
            return "powershell"
        return "hash"
    return None


def _quoted_hash(line: str, quote: str, quotes: str, escape: str) -> tuple[int, str]:
    """(index of a '#' that starts a comment, or -1; the quote still open at the end of the line). A comment '#'
    is outside quotes and at the start of the line or after whitespace / ';' / '|' / '&' / '('."""
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == escape and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch == escape:
            i += 2
            continue
        elif ch in quotes:
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t;|&("):
            return i, quote
        i += 1
    return -1, quote


def comment_spans(text: str, kind: str) -> list[tuple[int, int]]:
    """(start, end) offsets of the comments to hide; each ends at a line end (a PowerShell block at its '#>')."""
    spans: list[tuple[int, int]] = []
    pos = 0
    lines = text.splitlines(keepends=True)
    quote = ""
    heredoc: tuple[str, bool] | None = None          # (terminator, leading whitespace allowed)
    pod = False
    block_start: int | None = None
    for no, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        start = pos
        pos += len(raw)
        stripped = line.lstrip(" \t")
        indent = len(line) - len(stripped)
        if no == 0 and line.startswith("#!"):
            continue
        if heredoc:
            if (line.strip() if heredoc[1] else line) == heredoc[0]:
                heredoc = None
            continue
        if kind == "perl":
            if pod:
                pod = not line.startswith("=cut")
                continue
            if _POD_START_RE.match(line):
                pod = not line.startswith("=cut")
                continue
            if line.startswith(("__END__", "__DATA__")):
                break
            if stripped.startswith("#"):
                spans.append((start + indent, start + len(line)))
            else:
                m = _HEREDOC_PERL_RE.search(line)
                if m and "#" not in line[:m.start()]:
                    heredoc = (m.group(3), m.group(1) == "~")
            continue
        if kind == "batch":
            m = _BATCH_RE.match(line)
            if m:
                spans.append((start + len(m.group(1)), start + len(line)))
            continue
        if kind == "powershell":
            if block_start is not None:
                if line.rstrip().endswith("#>"):
                    spans.append((block_start, start + len(line.rstrip())))
                    block_start = None
                elif "#>" in line:
                    block_start = None              # code after '#>' on the same line: left alone
                continue
            if not quote and stripped.startswith("<#"):
                if stripped.rstrip().endswith("#>") and len(stripped.rstrip()) > 3:
                    spans.append((start + indent, start + len(line.rstrip())))
                elif "#>" not in stripped:
                    block_start = start + indent
                continue
            if not quote and stripped.lower().startswith("#requires"):
                continue
        if kind == "hash":
            if stripped.startswith("#"):
                spans.append((start + indent, start + len(line)))
            continue
        # shell and powershell line comments
        was_open = bool(quote)
        i, quote = _quoted_hash(line, quote, "\"'", "`" if kind == "powershell" else "\\")
        if i >= 0:
            spans.append((start + i, start + len(line)))
        if kind == "shell" and not was_open:
            m = _HEREDOC_SHELL_RE.search(line if i < 0 else line[:i])
            if m and not line[:m.start()].endswith("<"):        # '<<<' is a here-string
                heredoc = (m.group(3), m.group(1) == "-")
    return spans
