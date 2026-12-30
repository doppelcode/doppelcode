"""A working set (0.7.0b14): one agent request across several projects. The agent works in one folder with a neutral
subfolder per project (``project_1``, ``project_2``, ...); each project keeps its own vault. The editor extension
writes the set file and passes it with ``--set``:

    doppel translate --set SET.json --to-twin     [--prefer N] [--choose NAME=N ...] [--json]
    doppel translate --set SET.json --to-original [--stream]

The set file: ``{"members": [{"n": 1, "root": "C:/code/motor_control"}, ...]}`` (other keys are ignored).

The rules:

* a path decides the vault: ``project_2/src/mod_0003.c`` is translated with member 2's vault only;
* the request and the answer, which are not files, are read with every member's vault, in one pass over the text
  (never one vault after another: a second pass would rewrite the first one's output);
* a real name two vaults map to different twin names is never guessed: the request gets an ``ambiguous_name``
  warning with the choices (the extension asks "Which project?" and passes the answer with ``--choose``);
  ``--prefer N`` resolves it for a request that refers to one project;
* in the answer, a line that names one subfolder (or a code block whose file is known) is translated with that
  member's vault; a line that names none is read with every vault, and a twin name two vaults map to different real
  names is written both ways: ``fn_0001 (project_1: motor_init / project_2: boot_init)``;
* a path keeps its ``project_N/`` subfolder in both directions, so the reader can tell which project it is in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .prompt import (ALIAS_LIKE_RE, CODE_SPAN_RE, PLAIN_RE, SEP_RE, TOKEN_RE, PromptTranslator, Translation, Warning_,
                     _line_col, _Out)
from .translate import COMMENT_ID_RE, STRING_ID_RE, comment_body

# a member's subfolder at the start of a path: project_2/src/x.c, project_2\src\x.c
PREFIX_RE = re.compile(r"(?<![\w./\\-])project_(\d+)[\\/]")
# a name meant in one project whose twin name the other projects' vaults also have: "fn_0003 (project_2)"
MARK_RE = re.compile(r"\(project_(\d+)\)")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
TAG_RE = re.compile(r"^\x1e[\x01-\x05]")          # the extension's line-kind tag (agentcore.ts tagLine)
# a request's units (a fenced code block, else a line) and the string literals in them: a word in a
# string literal is never evidence of which project a unit is about
FENCED_RE = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)", re.S | re.M)
STRING_LIT_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"|(?<![A-Za-z0-9])\'(?:[^\'\\\n]|\\.)*\'')
# Private-use characters stand in for "project_N/" while a member's own translator reads a line: same length (so
# warning positions stay right), never part of a token
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HOLD, _HOLD_END = "\ue000", "\ue001"
# the limits for reading a member's twin words (files, bytes per file, bytes in all)
_WORDS_FILES, _WORDS_FILE, _WORDS_TOTAL = 5000, 2_000_000, 50_000_000


def _error(msg: str):
    from .project import DoppelError
    return DoppelError(msg)


@dataclass
class Member:
    n: int
    root: Path
    pt: PromptTranslator

    @property
    def label(self) -> str:
        return f"project_{self.n}"


def read_set(file: str | Path) -> list[tuple[int, Path]]:
    """The members of a set file: (n, root), in the file's order. Raises DoppelError with one line on a bad file."""
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise _error(f"cannot read the set file {file}: {e.strerror or e}")
    except ValueError:
        raise _error(f"the set file {file} is not JSON")
    members = data.get("members") if isinstance(data, dict) else None
    if not isinstance(members, list) or not members:
        raise _error(f"the set file {file} names no members")
    from . import places, trust
    out: list[tuple[int, Path]] = []
    for m in members:
        n, root = (m.get("n"), m.get("root")) if isinstance(m, dict) else (None, None)
        if not isinstance(n, int) or isinstance(n, bool) or n < 1 or not isinstance(root, str) or not root:
            raise _error(f"the set file {file}: every member needs a number n (1 or more) and a root folder")
        if any(n == k for k, _ in out):
            raise _error(f"the set file {file}: project_{n} is named twice")
        try:
            p = places.recorded(root, base=Path.cwd())
        except places.NotHere:                          # only a project the user exported or confirmed here
            if not trust.known_project(root):
                # a dot only on Windows: elsewhere the folder's name is not the one that stands in the set file
                raise _error(f"project_{n}: {places.one_line(root)} is not on this computer, and it was not exported "
                             f"or confirmed here. If it is your project, run once: doppel trust "
                             f"{places.in_command(root, 'PROJECT')}"
                             f"{places.after_command(root, 'PROJECT', dot=places.WINDOWS)}") from None
            p = Path(root)
        if not p.is_dir():
            raise _error(f"project_{n}: project folder not found: {root}")
        out.append((n, p))
    return out


class SetTranslator:
    """Both directions for a working set. Construct with (n, Project) pairs; nothing is written."""

    def __init__(self, members: list[tuple[int, object]]):
        self.members: list[Member] = []
        from .project import DoppelError
        for n, proj in members:
            try:
                self.members.append(Member(n, proj.root, PromptTranslator(proj)))
            except DoppelError as e:
                raise _error(f"project_{n}: {e}")
        self.by_n = {m.n: m for m in self.members}
        self._words: dict[int, set[str]] = {}

    @classmethod
    def from_file(cls, file: str | Path) -> "SetTranslator":
        from .project import Project
        return cls([(n, Project(str(root))) for n, root in read_set(file)])

    # -- to the twin ----------------------------------------------------------------------------------------
    @staticmethod
    def _split_path(token: str) -> tuple[str, str, str, str]:
        """(lead such as ./, the path with / separators, trailing separator, the separator the token used)."""
        sep = "\\" if "\\" in token and "/" not in token else "/"
        lead = re.match(r"(?:\.{1,2}[\\/])*", token).group(0)
        body = token[len(lead):]
        trail = body[-1] if body[-1:] in "\\/" else ""
        return lead, SEP_RE.sub("/", body.rstrip("\\/")), trail, sep

    @staticmethod
    def _twin_of(pt: PromptTranslator, tok: str) -> str | None:
        """The twin name a member's vault gives an identifier, or None when the vault does not know it."""
        return pt.withheld.get(tok) or pt.fwd.get(tok) or pt.dirs.get(tok)

    def _twin_words(self, mem: Member) -> set[str]:
        """The words a member's twin shows (code, strings and text), read once per translation.
        Only the files the last export wrote, unchanged since (their hash is the baseline's), and
        within limits. The agent writes in the twin: a word it added must not count as one the twin already shows."""
        if mem.n not in self._words:
            from .project import sha
            words: set[str] = set()
            budget = _WORDS_TOTAL
            try:
                twin = Path(mem.pt.project.twin).resolve()
                mem.pt.project.require_a_twin(twin, "read")
                mem.pt.project.look_at_twin(twin)             # a link to another place in it: no words from there
                entries = list(mem.pt.project.vault.baseline.values())[:_WORDS_FILES]
            except Exception:
                twin, entries = None, []
            for b in entries:
                try:
                    f = (twin / str(b.get("twin", ""))).resolve()
                    if twin not in f.parents or f.is_symlink() or not f.is_file():
                        continue
                    size = f.stat().st_size
                    if size > _WORDS_FILE or size > budget:
                        continue
                    data = f.read_bytes()
                except (OSError, ValueError):
                    continue
                if sha(data) != b.get("twin_sha"):
                    continue                                  # changed since the export: maybe the agent's words
                budget -= size
                words.update(WORD_RE.findall(data.decode("utf-8", errors="ignore")))
            self._words[mem.n] = words
        return self._words[mem.n]

    def _shows(self, mem: Member, tok: str) -> bool:
        """The member's twin has this word under its own name: a kept identifier, or text an export wrote."""
        return tok in mem.pt.kept or tok in self._twin_words(mem)

    def _others(self, owner: int, tok: str) -> dict[int, str]:
        """The twin names the other members' vaults give a name the owning member's vault does not know."""
        return {m.n: t for m in self.members if m.n != owner and (t := self._twin_of(m.pt, tok))}

    @staticmethod
    def _exact(members: list[Member], rel: str, lead: str, trail: str, sep: str) -> dict[int, str]:
        """The members that have this project file, each with its twin path under project_N."""
        exact: dict[int, str] = {}
        for mem in members:
            hit = mem.pt.paths.get(rel) or mem.pt.paths.get(mem.pt.paths_lower.get(rel.lower(), ""))
            if hit:
                exact[mem.n] = lead + f"project_{mem.n}" + sep + hit.replace("/", sep) + trail
        return exact

    def _path_keeps_other(self, owner: int, spelled: str) -> bool:
        """The owner's spelling of a path still holds a word only another member's vault knows."""
        mem = self.by_n[owner]
        return any(self._others(owner, w) and not self._twin_of(mem.pt, w) and not self._shows(mem, w)
                   for w in WORD_RE.findall(spelled))

    def _known(self, tok: str) -> bool:
        """A name some member knows (real or twin side): never "unknown" in the set."""
        return any(tok in m.pt.fwd or tok in m.pt.withheld or tok in m.pt.dirs or tok in m.pt.kept
                   or tok in m.pt.twin_names for m in self.members)

    def _pick(self, tok: str, cands: dict[int, str], prefer: int | None, choose: dict[str, int]) -> str | None:
        n = choose.get(tok)
        if n in cands:
            return cands[n]
        if prefer in cands:
            return cands[prefer]
        return None

    def _marked(self, new: str, cands: dict[int, str]) -> str:
        """The agent sees a twin name in every project folder whose vault has it. A name meant in one
        project whose twin name another member's vault also has carries its project: ``fn_0003 (project_2)``."""
        owners = [n for n, t in cands.items() if t == new]
        if len(owners) != 1:
            return new                                    # every vault that knows it agrees: no project to name
        if any(new in m.pt.twin_names for m in self.members if m.n != owners[0]):
            return f"{new} (project_{owners[0]})"
        return new

    def _units(self, text: str, code_spans: list[tuple[int, int]]) -> list[tuple[int, int, int | None]]:
        """The request's units (a fenced code block, else a line), each with the one member it
        points to, or None. Evidence: a member's folder or file in a path, or a name outside string literals that
        only one member's vault has (a plain English word only in code context). A word inside a string literal
        never counts: a Python project's "B (uint8)" is not about the C project whose vault has uint8."""
        spans: list[tuple[int, int]] = []
        pos = 0
        for f in FENCED_RE.finditer(text):
            spans += [(pos + m.start(), pos + m.end()) for m in re.finditer(r"[^\n]+", text[pos:f.start()])]
            spans.append(f.span())
            pos = f.end()
        spans += [(pos + m.start(), pos + m.end()) for m in re.finditer(r"[^\n]+", text[pos:])]
        units: list[tuple[int, int, int | None]] = []
        for a, b in spans:
            chunk = text[a:b]
            quoted = [m.span() for m in STRING_LIT_RE.finditer(chunk)]
            found: set[int] = set()
            for m in TOKEN_RE.finditer(chunk):
                if any(q0 <= m.start() < q1 for q0, q1 in quoted):
                    continue
                kind = "rel" if m.lastgroup == "rel1" else m.lastgroup
                tok = m.group(0)
                if kind == "rel":
                    tok = tok.rstrip(".,;:!?)]}")
                    pm = PREFIX_RE.match(chunk, m.start())
                    if pm and int(pm.group(1)) in self.by_n:
                        found.add(int(pm.group(1)))
                        continue
                    _, rel, _, _ = self._split_path(tok)
                    hits = [mem.n for mem in self.members if mem.pt.paths.get(rel)
                            or mem.pt.paths_lower.get(rel.lower())]
                    if len(hits) == 1:
                        found.add(hits[0])
                elif kind == "id":
                    owners = [mem.n for mem in self.members if self._twin_of(mem.pt, tok)]
                    if len(owners) == 1 and (not PLAIN_RE.fullmatch(tok) or PromptTranslator._code_context(
                            text, a + m.start(), a + m.end(), code_spans)):
                        found.add(owners[0])
            units.append((a, b, found.pop() if len(found) == 1 else None))
        return units

    def to_twin(self, text: str, prefer: int | None = None, choose: dict[str, int] | None = None) -> Translation:
        choose = choose or {}
        out = _Out(text)
        mine: list[Warning_] = []
        resolved: set[tuple[int, int]] = set()          # spans a member's vault translated (or that are ambiguous)

        def ambiguous(start: int, end: int, cands: dict[int, str], what: str) -> None:
            line, col = _line_col(text, start)
            listed = " and ".join(f"project_{n} ({t})" for n, t in sorted(cands.items()))
            w = Warning_("ambiguous_name", text[start:end], start, end - start, line, col,
                         f"{what} in {listed}: which project? (nothing is guessed)")
            w.choices = [{"project": n, "twin": t} for n, t in sorted(cands.items())]
            mine.append(w)

        code_spans = [m.span() for m in CODE_SPAN_RE.finditer(text)]
        units = self._units(text, code_spans)
        literals = [m.span() for m in STRING_LIT_RE.finditer(text)]
        for m in TOKEN_RE.finditer(text):
            kind = "rel" if m.lastgroup == "rel1" else m.lastgroup
            start, end = m.span()
            tok = m.group(0)
            if kind in ("abs", "num"):
                continue                                  # the members' own checks report these
            # a unit about one project is renamed with that project's vault only
            owner = next((u[2] for u in units if u[0] <= start < u[1]), None)
            members = [self.by_n[owner]] if owner is not None else self.members
            if kind == "rel":
                tok = tok.rstrip(".,;:!?)]}")
                end = start + len(tok)
                if not tok:
                    continue
                lead, rel, trail, sep = self._split_path(tok)
                exact = self._exact(members, rel, lead, trail, sep)
                if not exact and owner is not None:
                    # a file only another member has, in a line about this one (a quoted path is no evidence)
                    exact = self._exact([m for m in self.members if m.n != owner], rel, lead, trail, sep)
                if exact:
                    resolved.add((start, end))
                    new = next(iter(exact.values())) if len(exact) == 1 else self._pick(tok, exact, prefer, choose)
                    if new is None:
                        ambiguous(start, end, exact, "a file")
                    else:
                        out.put(start, end, new)
                    continue
                # no project file: folder and file names word by word. The vaults that rename it agree, or it is
                # ambiguous (a vault that keeps a word does not know it as a name)
                cands = {mem.n: t for mem in members if (t := mem.pt._path_to_twin(tok)[0]) != tok}
                if owner is not None and self._path_keeps_other(owner, cands.get(owner, tok)):
                    # the owner's spelling keeps a word only another member's vault knows: every vault decides
                    cands = {mem.n: t for mem in self.members if (t := mem.pt._path_to_twin(tok)[0]) != tok}
                if not cands:
                    continue
                resolved.add((start, end))
                values = set(cands.values())
                new = values.pop() if len(values) == 1 else self._pick(tok, cands, prefer, choose)
                if new is None:
                    ambiguous(start, end, cands, "a path")
                else:
                    out.put(start, end, new)
                continue
            # an identifier: a plain English word that is a name only in code context (as one project does it)
            cands = {mem.n: t for mem in members if (t := self._twin_of(mem.pt, tok))}
            if not cands and owner is not None:
                # another project's name in a unit about this one. It stays only when this
                # project's twin shows the word itself ("B (uint8)" in its own string); otherwise the vault that knows
                # it translates it, and a name two other vaults know is asked about (never kept, never guessed)
                others = self._others(owner, tok)
                if others and self._shows(self.by_n[owner], tok):
                    resolved.add((start, end))
                    continue
                cands = others
            if not cands:
                continue
            if PLAIN_RE.fullmatch(tok) and not PromptTranslator._code_context(text, start, end, code_spans):
                continue                                  # prose: the members' phrase checks report it
            # a quoted word in a unit about no project, which another member's twin already
            # shows as text ("B (uint8)" in a Python string), is that text, not the other project's name: kept
            if owner is None and any(a <= start < b for a, b in literals) and any(
                    tok in self._twin_words(mem) for mem in self.members if mem.n not in cands):
                resolved.add((start, end))
                continue
            resolved.add((start, end))
            values = set(cands.values())
            new = values.pop() if len(values) == 1 else self._pick(tok, cands, prefer, choose)
            if new is None:
                ambiguous(start, end, cands, "a name")
            else:
                out.put(start, end, self._marked(new, cands))

        # every member's own checks (sensitive terms, secrets, parts of names, real paths), as one list: a word one
        # vault knows is not "unknown" in the set, and a path some member has is not a missing file
        warns: list[Warning_] = list(mine)
        seen = {(w.kind, w.position, w.length) for w in warns}
        for mem in self.members:
            for w in mem.pt.to_twin(text).warnings:
                span = (w.position, w.position + w.length)
                if w.kind == "unknown_identifier" and (span in resolved or self._known(w.text)):
                    continue
                if w.kind == "real_path" and span in resolved:
                    continue
                key = (w.kind, w.position, w.length)
                if key not in seen:
                    seen.add(key)
                    warns.append(w)
        warns.sort(key=lambda w: (w.position, w.kind))
        return Translation("to-twin", out.done(), out.replacements, warns)

    # -- back to the original -------------------------------------------------------------------------------
    @staticmethod
    def _id_back(pt: PromptTranslator, tok: str) -> str:
        """An identifier back to the real name with one member's vault (as PromptTranslator.to_original does)."""
        tok = pt.current_name(tok)
        if tok in pt.withheld_back:
            return pt.withheld_back[tok]
        data = pt.project.vault.data
        if STRING_ID_RE.fullmatch(tok) and tok in data.get("strings", {}):
            return data["strings"][tok]
        if COMMENT_ID_RE.fullmatch(tok) and tok in data.get("comments", {}):
            return comment_body(data["comments"][tok])
        new = pt.rtr.word(tok)
        if new == tok and tok in pt.rtr.dirs:
            new = pt.rtr.dirs[tok]
        return new

    def _hold(self, line: str) -> str:
        return PREFIX_RE.sub(lambda m: _HOLD * (len(m.group(0)) - 1) + _HOLD_END, line)

    def _one_member(self, mem: Member, line: str, base: int, warns: list[Warning_]) -> str:
        """The line with one member's vault; its project_N/ prefixes kept as they are."""
        held = self._hold(line)
        tr = mem.pt.to_original(held)
        back = tr.text
        # put the prefixes back in the order they were held (each kept exactly as written)
        for m in PREFIX_RE.finditer(line):
            ph = _HOLD * (len(m.group(0)) - 1) + _HOLD_END
            back = back.replace(ph, m.group(0), 1)
        for w in tr.warnings:
            warns.append(Warning_(w.kind, w.text, base + w.position, w.length, 0, 0, w.detail, w.severity))
        return back

    def _all_members(self, line: str, base: int, warns: list[Warning_]) -> str:
        """The line with every member's vault, token by token; a twin name two vaults read differently is written
        both ways, never picked."""
        out = _Out(line)

        def both(tok: str, cands: dict[int, str]) -> str:
            return f"{tok} (" + " / ".join(f"project_{n}: {v}" for n, v in sorted(cands.items())) + ")"

        for m in TOKEN_RE.finditer(line):
            kind = "rel" if m.lastgroup == "rel1" else m.lastgroup
            start, end = m.span()
            tok = m.group(0)
            if kind in ("abs", "num"):
                continue
            if kind == "rel":
                tok = tok.rstrip(".,;:!?)]}")
                end = start + len(tok)
                if not tok:
                    continue
                pm = PREFIX_RE.match(line, start)
                if pm and int(pm.group(1)) in self.by_n:
                    mem = self.by_n[int(pm.group(1))]
                    rest = tok[pm.end() - start:]
                    if rest:
                        out.put(start, end, tok[:pm.end() - start] + mem.pt._path_to_original(rest))
                    continue
                cands = {mem.n: mem.pt._path_to_original(tok) for mem in self.members}
                cands = {n: v for n, v in cands.items() if v != tok}
                values = set(cands.values())
                if len(values) == 1:
                    out.put(start, end, values.pop())
                elif values:
                    out.put(start, end, both(tok, cands))
                continue
            cands = {mem.n: v for mem in self.members if (v := self._id_back(mem.pt, tok)) != tok}
            values = set(cands.values())
            if len(values) == 1:
                out.put(start, end, values.pop())
            elif values:
                out.put(start, end, both(tok, cands))
            elif ALIAS_LIKE_RE.fullmatch(tok) and not any(tok in mem.pt.twin_names for mem in self.members):
                warns.append(Warning_("unknown_twin_name", tok, base + start, len(tok), 0, 0,
                                      "a name in the twin's style no vault of the set knows (a new name from the "
                                      "AI?): left as it is"))
        return out.done()

    def back_lines(self) -> "LineBack":
        """A stateful reader for the answer, line by line (the stream): fences remember their file's project."""
        return LineBack(self)

    def to_original(self, text: str) -> Translation:
        reader = self.back_lines()
        # "\n" only: str.splitlines also splits at \x1e, the extension's line-kind tag
        parts = [reader.line(line) for line in re.findall(r"[^\n]*\n|[^\n]+$", text)]
        warns = reader.warnings
        for w in warns:
            w.line, w.column = _line_col(text, w.position)
        return Translation("to-original", "".join(parts), {}, warns)


class LineBack:
    """The answer, one line at a time. A line that names exactly one member's subfolder is that member's; inside a
    code fence, the member the fence's line (or the line before it) named; otherwise every member's vault."""

    def __init__(self, st: SetTranslator):
        self.st = st
        self.offset = 0
        self.last_single: int | None = None
        self.in_fence = False
        self.fence_member: int | None = None
        self.warnings: list[Warning_] = []

    def line(self, raw: str) -> str:
        st = self.st
        body = TAG_RE.sub("", raw)
        named = {int(n) for n in PREFIX_RE.findall(body) + MARK_RE.findall(body) if int(n) in st.by_n}
        fence = FENCE_RE.match(body) is not None
        if fence and not self.in_fence:
            self.in_fence = True
            self.fence_member = next(iter(named)) if len(named) == 1 else self.last_single
            scope = [named.pop()] if len(named) == 1 else None
        elif fence and self.in_fence:
            self.in_fence = False
            self.fence_member = None
            scope = None
        elif self.in_fence and self.fence_member is not None:
            scope = [self.fence_member]
        elif len(named) == 1:
            scope = [next(iter(named))]
            self.last_single = scope[0]
        else:
            scope = None
            if len(named) > 1:
                self.last_single = None
        if scope:
            out = st._one_member(st.by_n[scope[0]], raw, self.offset, self.warnings)
        else:
            out = st._all_members(raw, self.offset, self.warnings)
        self.offset += len(raw)
        return out
