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
  yaml               (0.7.0b12; .yml, .yaml) full-line '#' comments and '#' after whitespace outside quotes;
                     the bodies of block scalars ('run: |', 'text: >') are left alone
  markdown           (0.7.0b12; .md, .markdown) '<!-- ... -->' comments, also over several lines; fenced and
                     indented code blocks and inline code are left alone
  toml               (0.7.0b12; .toml) '#' outside strings; multi-line strings ('''...''', \"\"\"...\"\"\") are left alone
  requirements       (0.7.0b12; pip requirements*.txt / constraints*.txt) '#' at the line start or after whitespace
                     ('pkg @ https://x/y#egg=z' keeps its '#')
  m4                 (0.7.0b12; configure.ac) '#' and 'dnl' comments outside m4 quotes ([...]): quoted text, such as
                     the C code of a configure test ('[#include <stdio.h>]'), is left alone
The first line's '#!' always stays. Documentation and YAML files are not scripts, but their comments carry the same
things as code comments (copyright headers with authors' names, notes), so they get the same treatment.
"""

from __future__ import annotations

import re

EXT_KIND = {".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ksh": "shell", ".pl": "perl", ".pm": "perl",
            ".ps1": "powershell", ".psm1": "powershell", ".bat": "batch", ".cmd": "batch", ".awk": "hash",
            ".yml": "yaml", ".yaml": "yaml", ".md": "markdown", ".markdown": "markdown", ".toml": "toml",
            ".ac": "m4"}
_REQUIREMENTS_RE = re.compile(r"(?:requirements|constraints)[\w.-]*\.txt")
# a YAML line that starts a block scalar: 'key: |', '- >-', 'run: |2' (a comment may follow the indicator)
_YAML_BLOCK_RE = re.compile(r"(?:^|:[ \t]+|^-[ \t]+|[ \t]-[ \t]+)[|>][1-9+-]{0,2}[ \t]*(?:#.*)?$")
_MD_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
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
    if _REQUIREMENTS_RE.fullmatch(name):
        return "requirements"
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


def _yaml_hash(line: str, quote: str) -> tuple[int, str]:
    """As _quoted_hash, for YAML: a quote opens a quoted scalar only where a value can start (after whitespace,
    ':', '[', '{', ',' or '-'), so "don't" in a plain value is no quote; '' is a quote in '...'; a comment '#' is
    at the line start or after whitespace."""
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                if quote == "'" and line[i + 1:i + 2] == "'":
                    i += 2
                    continue
                quote = ""
        elif ch in "'\"" and (i == 0 or line[i - 1] in " \t:[{,-"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return i, quote
        i += 1
    return -1, quote


def _yaml_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos, quote = 0, ""
    block_indent: int | None = None          # inside a block scalar: the indent of the line that started it
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        start = pos
        pos += len(raw)
        stripped = line.lstrip(" \t")
        indent = len(line) - len(stripped)
        if block_indent is not None:
            if not stripped or indent > block_indent:
                continue                     # the block's text: '#' there is content, not a comment
            block_indent = None
        i, quote = _yaml_hash(line, quote)
        if i >= 0:
            spans.append((start + i, start + len(line)))
        code = line[:i] if i >= 0 else line
        if not quote and _YAML_BLOCK_RE.search(code.rstrip()):
            block_indent = indent
    return spans


def _toml_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos, multi = 0, ""                       # multi: the open ''' or \"\"\" of a multi-line string
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        start = pos
        pos += len(raw)
        i, n = 0, len(line)
        while i < n:
            if multi:
                j = line.find(multi, i)
                while j > 0 and multi == '"""' and line[j - 1] == "\\" and line[j - 2:j] != "\\\\":
                    j = line.find(multi, j + 1)
                if j < 0:
                    break
                i, multi = j + 3, ""
                continue
            ch = line[i]
            if line.startswith(('"""', "'''"), i):
                multi, i = line[i:i + 3], i + 3
            elif ch in "\"'":
                j = i + 1
                while j < n and line[j] != ch:
                    j += 2 if ch == '"' and line[j] == "\\" else 1
                i = j + 1
            elif ch == "#":
                spans.append((start + i, start + n))
                break
            else:
                i += 1
    return spans


def _requirements_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        m = re.search(r"(?:^|(?<=[ \t]))#", line)
        if m:
            spans.append((pos + m.start(), pos + len(line)))
        pos += len(raw)
    return spans


_M4_DNL_RE = re.compile(r"dnl(?![\w])")


def _m4_spans(text: str) -> list[tuple[int, int]]:
    """configure.ac: '#' (copied into the configure script as a shell comment) and 'dnl' (dropped by m4) comments,
    only outside m4 quotes and only at the line start or after whitespace (or '(' / ',' for dnl)."""
    spans: list[tuple[int, int]] = []
    pos, depth = 0, 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        start = pos
        pos += len(raw)
        i, n = 0, len(line)
        while i < n:
            ch = line[i]
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth = max(depth - 1, 0)
            elif depth == 0 and (i == 0 or line[i - 1] in " \t"):
                if ch == "#":
                    spans.append((start + i, start + n))
                    break
                if _M4_DNL_RE.match(line, i):
                    spans.append((start + i, start + n))
                    break
            elif depth == 0 and line[i - 1] in "(," and _M4_DNL_RE.match(line, i):
                spans.append((start + i, start + n))
                break
            i += 1
    return spans


def _markdown_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    fence = ""
    open_at: int | None = None               # offset of a '<!--' whose '-->' is on a later line
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        start = pos
        pos += len(raw)
        if open_at is None:
            m = _MD_FENCE_RE.match(line)
            if fence:
                if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                        and not line.strip().strip(fence[0]):
                    fence = ""
                continue
            if m:
                fence = m.group(1)
                continue
            if line.startswith(("    ", "\t")):
                continue                     # an indented code block (or a deeply indented list item: left alone)
        i = 0
        while i <= len(line):
            if open_at is not None:
                j = line.find("-->", i)
                if j < 0:
                    break
                spans.append((open_at, start + j + 3))
                open_at, i = None, j + 3
                continue
            j = line.find("<!--", i)
            if j < 0:
                break
            if line.count("`", 0, j) % 2:
                i = j + 4                    # inside inline code: not a comment; look further
                continue
            k = line.find("-->", j + 4)
            if k < 0:
                open_at = start + j
                break
            spans.append((start + j, start + k + 3))
            i = k + 3
    return spans


def comment_spans(text: str, kind: str) -> list[tuple[int, int]]:
    """(start, end) offsets of the comments to hide; each ends at a line end (a PowerShell block at its '#>', a
    Markdown comment at its '-->')."""
    if kind == "yaml":
        return _yaml_spans(text)
    if kind == "markdown":
        return _markdown_spans(text)
    if kind == "toml":
        return _toml_spans(text)
    if kind == "requirements":
        return _requirements_spans(text)
    if kind == "m4":
        return _m4_spans(text)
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
