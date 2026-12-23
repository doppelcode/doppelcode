"""Comments an AI dropped while rewriting code.

With ``comments: hide`` the twin's comments are placeholders (``// cmt_0040``). An AI that returns a whole
function often leaves them out (all nine comments of two functions, in one case), and import would
then delete the real comments from the original. A placeholder the AI dropped next to code it kept is put
back; one that went together with the code around it (a deleted block) stays deleted.
"""

from __future__ import annotations

import difflib
import re

_ID = r"cmt_(?:\d{1,3}_)?\d{4,}"
# A line that is only a placeholder comment: // cmt_0001, /* cmt_0001 */, # cmt_0001
COMMENT_LINE_RE = re.compile(rf"^[ \t]*(?://[ \t]*{_ID}|/\*[ \t]*{_ID}[ \t]*\*/|#[ \t]*{_ID})[ \t]*$")
# A placeholder comment at the end of a code line, with all blanks before it (tried once per row of blanks)
TRAILING_RE = re.compile(rf"(?<![ \t])[ \t]*(?://[ \t]*{_ID}|/\*[ \t]*{_ID}[ \t]*\*/)[ \t]*$")


def _norm(line: str) -> str:
    return "".join(line.split())


def keep(old: str | None, new: str) -> tuple[str, int]:
    """``new`` with the placeholder comments the AI dropped from kept code put back, and how many."""
    if not old or "cmt_" not in old:
        return new, 0
    nl = "\r\n" if "\r\n" in new else "\n"
    old_lines = old.replace("\r\n", "\n").split("\n")
    new_lines = new.replace("\r\n", "\n").split("\n")
    present = set(re.findall(_ID, new))
    out: list[str] = []
    count = 0
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        olds, news = old_lines[i1:i2], new_lines[j1:j2]
        if op == "equal" or op == "insert":
            out += news
            continue
        if op == "delete":
            # only comments (and blank lines) went: the AI dropped them, the code is still there
            if all(COMMENT_LINE_RE.match(l) or not l.strip() for l in olds):
                back = [l for l in olds if COMMENT_LINE_RE.match(l) and re.search(_ID, l).group(0) not in present]
                out += back
                count += len(back)
            continue
        if all(COMMENT_LINE_RE.match(l) or not l.strip() for l in olds) and not any(l.strip() for l in news):
            # comments turned into empty lines: the comments come back in their place
            back = [l for l in olds if COMMENT_LINE_RE.match(l) and re.search(_ID, l).group(0) not in present]
            out += back + news[len(back):]
            count += len(back)
            continue
        # replace: walk the new lines; before each one, put back the comment lines that stood right before
        # the matching old line; restore trailing comments of lines whose code is unchanged
        old_code = {}                                   # normalised code -> index in olds
        for k, l in enumerate(olds):
            if not COMMENT_LINE_RE.match(l):
                old_code.setdefault(_norm(TRAILING_RE.sub("", l)), k)
        used = set()
        for l in news:
            k = old_code.get(_norm(TRAILING_RE.sub("", l))) if l.strip() else None
            if k is not None and k not in used:
                used.add(k)
                c = k - 1
                lead = []
                while c >= 0 and (COMMENT_LINE_RE.match(olds[c]) or not olds[c].strip()) and c not in used:
                    if COMMENT_LINE_RE.match(olds[c]) and re.search(_ID, olds[c]).group(0) not in present:
                        lead.insert(0, olds[c])
                    used.add(c)
                    c -= 1
                out += lead
                count += len(lead)
                m = TRAILING_RE.search(olds[k])
                if m and not TRAILING_RE.search(l) and re.search(_ID, m.group(0)).group(0) not in present:
                    l = l.rstrip() + m.group(0)
                    count += 1
            out.append(l)
    return nl.join(out), count
