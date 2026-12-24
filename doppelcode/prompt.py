"""Prompt translation (0.7.0b6; severities 0.7.0b7): a request to the AI written with the project's real names, translated to the
twin's names (and checked for leaks), and the AI's reply translated back.

    doppel translate <project> --to-twin      [--text TEXT | --file FILE]    (default: stdin)
    doppel translate <project> --to-original  [--text TEXT | --file FILE]

Reads the project's .doppel state only and writes nothing. The rules:

* whole identifiers only, case-sensitive; a whole identifier is one token, so the longest name always wins
  (``sample_rate_hz`` is never read as ``sample_rate`` + ``_hz``, ``rate`` inside ``sample_rate`` is not a word);
* file and folder paths with ``/`` or ``\\`` follow the twin (``Utils/Utils_ReadWriteFile.c`` -> ``Utils/mod_0001.c``);
* text in backticks and code fences is translated like any other text;
* a withheld function becomes its ``B_`` id (never its body or purpose line);
* back to the original, the reverse translator of ``import`` is used (the same one that restores names inside the
  strings and comments the AI writes), so names the AI coined from an alias are restored as import restores them;
  names in the alias style the vault does not know (new names from the AI) stay as they are.

Warnings never block: sensitive terms, secret values, parts of real names, identifiers the vault does not know,
and real file paths. A single word of a real name that is also a common English word ("block", "first") has the
severity "info" instead of "warning" (0.7.0b7): it is reported, but does not count as a possible leak.
"""

from __future__ import annotations

import contextlib
import getpass
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import languages, ledger, references, secretscan, strhide
from .trust import which as _which      # b13: the search path only, never the current folder
from .english import is_common_word
from .keepset import ALWAYS_KEEP, is_reserved
from .translate import _BUILD_EXTS, _COMMON_PARTS, COMMENT_ID_RE, STRING_ID_RE, comment_body, name_parts
from .secretconst import TEXT_NUM_RE, num_value

CODE_KINDS = ("func", "type", "var", "macro")
WARNING_KINDS = ("secret", "sensitive_term", "secret_value", "name_part", "unknown_identifier", "real_path",
                 "unknown_twin_name", "ambiguous_name")

# An absolute path (C:\x, C:/x, \\host\share, /home/x) or a relative one with at least one separator. Trailing
# sentence punctuation is cut off after the match.
_ABS = (r"(?<![\w%])[A-Za-z]:[\\/][^\s\"'<>|`*]*"
        r"|(?<![\w\\])\\\\[A-Za-z0-9][\w.$-]*\\[^\s\"'<>|`*]+"
        r"|(?<![\w.])/(?:home|Users|mnt|media)/[^\s\"'<>|`*]+")
_REL = r"(?<![\w./\\:-])(?:\.{1,2}[\\/])?[\w-]+(?:\.[\w-]+)*(?:[\\/][\w.-]+)+[\\/]?"
# a file name without a folder: only with a file extension (Detector.classify is two names, not a file)
_EXTS = _BUILD_EXTS + "|c_|cs|java|js|ts|jsx|tsx|go|rs|dat|csv|wav|bin|raw|pcm|log|md|xml|html|ipynb|ino"
_FILE = r"(?<![\w./\\-])[\w-]+(?:\.[\w-]+)*\.(?:%s)(?![\w-])" % _EXTS
TOKEN_RE = re.compile(r"(?P<abs>%s)|(?P<rel>%s)|(?P<rel1>%s)|(?P<num>%s)|(?P<id>(?<![\w$])[A-Za-z_]\w*)"
                      % (_ABS, _REL, _FILE, TEXT_NUM_RE.pattern))
SEP_RE = re.compile(r"[\\/]+")
ALIAS_LIKE_RE = re.compile(r"[A-Za-z]+_(?:\d{1,3}_)?\d{4,}")             # fn_0001, M_0002, K_0001, B_0003, cmt_0004
QUOTED_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'')
_CAMEL_RE = re.compile(r"[a-z0-9][A-Z]")
_HUMP_RE = re.compile(r"[A-Z][a-z0-9]+")
PLAIN_RE = re.compile(r"[a-z]+")
# inline code and fenced blocks (an unclosed fence runs to the end of the text)
CODE_SPAN_RE = re.compile(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]+`", re.S)


def name_words(name: str) -> list[str]:
    """sample_rate_hz / sampleRateHz / SampleRateHz -> ["sample", "rate", "hz"]."""
    return [p.lower() for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", name)]


def looks_like_identifier(word: str) -> bool:
    """snake_case, UPPER_CASE with an underscore, camelCase, PascalCase with two humps or more."""
    core = word.strip("_")
    if len(core) < 3 or not any(c.isalpha() for c in core):
        return False
    if "_" in core:
        return True
    if _CAMEL_RE.search(core) and not core.isupper():
        return core[0].islower() or len(_HUMP_RE.findall(core)) >= 2
    return False


@dataclass
class Warning_:
    kind: str
    text: str           # what was found (shown in the original window only)
    position: int       # offset in the input text
    length: int
    line: int           # 1-based
    column: int         # 1-based
    detail: str = ""
    severity: str = "warning"   # or "info": reported, not counted as a possible leak
    choices: list | None = None  # 0.7.0b14 (working set): ambiguous_name: [{"project": n, "twin": name}, ...]

    def to_json(self) -> dict:
        out = {"kind": self.kind, "severity": self.severity, "text": self.text, "position": self.position,
               "length": self.length, "line": self.line, "column": self.column, "detail": self.detail}
        if self.choices is not None:
            out["choices"] = self.choices
        return out


@dataclass
class Translation:
    direction: str
    text: str
    replacements: dict[tuple[str, str], int] = field(default_factory=dict)
    warnings: list[Warning_] = field(default_factory=list)
    # names the request may mean without writing them ("the rms calculation function"),
    # best first; ``clear``: the first one is a clear pick (pre-selected), else a short list to pick from
    suggestions: list = field(default_factory=list)
    clear: bool = False

    def to_json(self) -> dict:
        return {"direction": self.direction, "text": self.text,
                "replacements": [{"from": a, "to": b, "count": n} for (a, b), n in self.replacements.items()],
                "warnings": [w.to_json() for w in self.warnings],
                "suggestions": [c.to_json() for c in self.suggestions], "clear": self.clear}

    @property
    def leaks(self) -> list[Warning_]:
        """The warnings proper (severity "warning"), without the information."""
        return [w for w in self.warnings if w.severity == "warning"]


class _Out:
    """The translated text, built from the input's spans, with the replacements counted."""

    def __init__(self, text: str):
        self.src = text
        self.parts: list[str] = []
        self.pos = 0
        self.replacements: dict[tuple[str, str], int] = {}

    def put(self, start: int, end: int, new: str) -> None:
        old = self.src[start:end]
        self.parts.append(self.src[self.pos:start])
        self.parts.append(new)
        self.pos = end
        if new != old:
            self.replacements[(old, new)] = self.replacements.get((old, new), 0) + 1

    def done(self) -> str:
        self.parts.append(self.src[self.pos:])
        return "".join(self.parts)


def _line_col(text: str, pos: int) -> tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    return line, pos - (text.rfind("\n", 0, pos) + 1) + 1


class PromptTranslator:
    """Both directions for one project. Construct with a ``Project``; nothing is written."""

    def __init__(self, project):
        self.project = project
        vault = project.vault
        if not vault.exists:
            from .project import DoppelError
            raise DoppelError("no twin yet - run 'export' first")
        data = vault.data
        # A5 (0.7.0b11): only the names the last export used; a name only in files that are ignored now (an
        # old header) is neither translated nor shown as an example. Vaults from before keep every name.
        active = set(data["active_words"]) if "active_words" in data else None
        self.kinds: dict[str, str] = {w: k for w, k in data.get("kinds", {}).items() if active is None or w in active}
        self.fwd: dict[str, str] = {w: a for w, a in vault.words.items() if active is None or w in active}
        self.dirs: dict[str, str] = dict(vault.dirs)
        # withheld functions: the B_ id, which the twin's stub carries (the function's real name stays here)
        self.withheld: dict[str, str] = {}
        self.withheld_back: dict[str, str] = {}
        names: dict[str, set[str]] = {}
        for bid, meta in data.get("withheld", {}).items():
            sym = str(meta.get("symbol", "")).split("#")[0]
            name = re.split(r"[.:]", sym)[-1] if sym else ""
            if name:
                names.setdefault(name, set()).add(bid)
        for name, bids in names.items():
            if len(bids) == 1:                       # a name withheld in two files: no single id to give
                self.withheld[name] = next(iter(bids))
                self.withheld_back[next(iter(bids))] = name
        # paths: project file -> twin file, as the baseline records them (exact, with every renamed part)
        self.paths = {o: b["twin"] for o, b in vault.baseline.items()}
        self.paths_back = {t: o for o, t in self.paths.items()}
        self.paths_lower = {o.lower(): o for o in self.paths}
        self.twin_dirs = {"/".join(t.split("/")[:i]) for t in self.paths.values()
                          for i in range(1, t.count("/") + 1)}
        self.orig_dirs = {"/".join(o.split("/")[:i]) for o in self.paths for i in range(1, o.count("/") + 1)}
        self.secrets: dict[str, dict] = data.get("secrets", {})
        twin_names = (set(self.fwd.values()) | set(self.dirs.values()) | set(self.secrets)
                      | set(data.get("withheld", {})) | set(data.get("comments", {})) | set(data.get("strings", {})))
        self.twin_names = twin_names
        # twin names from before the project's name space changed -> today's (read back only)
        self.former: dict[str, str] = data.get("former_names") or {}
        # identifiers the twin has under their own names (printf, main, library names): not unknown
        self.kept = set(data.get("twin_idents", [])) - twin_names
        cfg = project.cfg
        self.allow = {w.lower() for w in cfg.get("leak_allow") or []}
        code_names = [w for w, k in self.kinds.items() if k in CODE_KINDS]
        self.parts = name_parts(code_names) - self.allow
        # a keyword of the project's languages (return, while, struct) is never a name part
        langs = {languages.for_path(o) for o in vault.baseline}
        self.parts -= {k.lower() for lang in langs if lang in languages.LANGUAGES
                       for k in languages.LANGUAGES[lang].keywords}
        self.own = project.own_words()      # sensitive_terms and the project name: never "a common English word"
        self.part_example: dict[str, str] = {}
        for w in sorted(code_names, key=len):
            for p in name_words(w):
                self.part_example.setdefault(p, w)
        # phrases: the words of every real name with two words or more ("sample rate" in sample_rate_hz)
        self.phrases: dict[tuple[str, ...], str] = {}
        for w in sorted(code_names, key=len):
            ws = name_words(w)
            if len(ws) < 2:
                continue
            for n in range(2, len(ws) + 1):
                for i in range(len(ws) - n + 1):
                    sub = tuple(ws[i:i + n])
                    if sum(map(len, sub)) >= 8 and any(p not in _COMMON_PARTS for p in sub):
                        self.phrases.setdefault(sub, w)
        self.max_phrase = max((len(k) for k in self.phrases), default=0)
        self._rtr = None

    # -- sensitive terms ------------------------------------------------------------------------------------
    def _terms(self) -> list[tuple[str, re.Pattern]]:
        """(label, pattern). The project folder name is information when it is made of common or technical
        words (0.7.0b10, see Project.generic_project_name): its label then starts with 'the project folder name
        (common words)'."""
        out: list[tuple[str, re.Pattern]] = []
        cfg = self.project.cfg
        for t in cfg.get("sensitive_terms") or []:
            if t and t.lower() not in self.allow:
                # under 4 letters only as a whole word ('ted' must not flag 'tested'), as in check
                rx = re.escape(t) if len(t) >= 4 else rf"(?<![^\W_]){re.escape(t)}(?![^\W_])"
                out.append((f"sensitive term '{t}'", re.compile(rx, re.I)))
        root = self.project.root.name
        if len(root) >= 4 and root.lower() not in self.allow:
            out.append(("the project folder name" + (" (common words)" if self.project.generic_project_name() else ""),
                        re.compile(rf"(?<![A-Za-z0-9]){re.escape(root)}(?![A-Za-z0-9])", re.I)))
        people: list[tuple[str, str]] = []
        with contextlib.suppress(Exception):
            people.append(("the OS user name", getpass.getuser()))
        git_name = self._git_user_name()
        if git_name:
            people.append(("the git user.name", git_name))
            people += [("part of the git user.name", p) for p in git_name.split() if p != git_name]
        for label, who in people:
            if len(who) >= 3 and who.lower() not in self.allow:
                out.append((label, re.compile(rf"(?<![A-Za-z0-9]){re.escape(who)}(?![A-Za-z0-9])", re.I)))
        return out

    def _git_user_name(self) -> str:
        git = _which("git")
        if not git:
            return ""
        with contextlib.suppress(Exception):
            r = subprocess.run([git, "config", "user.name"], cwd=Path.home(), capture_output=True, text=True,
                               timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.stdout.strip() if r.returncode == 0 else ""
        return ""

    # -- secret values --------------------------------------------------------------------------------------
    def _secret_values(self) -> tuple[set[float], set[str]]:
        nums: set[float] = set()
        texts: set[str] = set()
        for meta in self.secrets.values():
            lit = str(meta.get("literal", ""))
            if meta.get("type") == "text":
                m = strhide.LIT_RE.match(lit)
                body = m.group("body") if m else lit
                if len(body) >= 3:
                    texts.add(body)
                continue
            for m in TEXT_NUM_RE.finditer(lit):
                v = num_value(m.group(0))
                if v is not None and v not in (0.0, 1.0):
                    nums.add(v)
        return nums, texts

    # -- to the twin ----------------------------------------------------------------------------------------
    def _path_to_twin(self, token: str) -> tuple[str, bool]:
        """(the twin's spelling of a relative path, True when it names a project file or folder the twin lacks)."""
        sep = "\\" if "\\" in token and "/" not in token else "/"
        lead = re.match(r"(?:\.{1,2}[\\/])*", token).group(0)
        body = token[len(lead):]
        trail = body[-1] if body[-1:] in "\\/" else ""
        body = body.rstrip("\\/")
        rel = SEP_RE.sub("/", body)
        hit = self.paths.get(rel) or self.paths.get(self.paths_lower.get(rel.lower(), ""))
        if hit:
            return lead + hit.replace("/", sep) + trail, False
        out = [self.dirs.get(p) or self._file_name(p, self.fwd) for p in rel.split("/")]
        missing = False
        if rel not in self.orig_dirs:                 # a folder the twin has: not a leak
            with contextlib.suppress(OSError, ValueError):
                missing = self.project.has(rel)       # in the project, but not in the twin
        return lead + sep.join(out) + trail, missing

    @staticmethod
    def _code_context(text: str, start: int, end: int, spans: list[tuple[int, int]]) -> bool:
        if any(a <= start < b for a, b in spans):
            return True
        after, before = text[end:end + 2], text[max(0, start - 2):start]
        if after[:1] in ("(", "[") or after == "->" or (after[:1] == "." and after[1:2].isidentifier()):
            return True
        return before == "->" or (before[-1:] == "." and (before[:1].isalnum() or before[:1] == "_"))

    def _file_name(self, part: str, words: dict[str, str]) -> str:
        stem, dot, ext = part.partition(".")
        if stem in words:
            return words[stem] + dot + ext
        return words.get(part, part)

    def to_twin(self, text: str) -> Translation:
        out = _Out(text)
        warns: list[Warning_] = []

        def warn(kind: str, start: int, end: int, detail: str, severity: str = "warning") -> None:
            line, col = _line_col(text, start)
            warns.append(Warning_(kind, text[start:end], start, end - start, line, col, detail, severity))

        nums, secret_texts = self._secret_values()
        code_spans = [m.span() for m in CODE_SPAN_RE.finditer(text)]
        prose: list[tuple[str, int, int]] = []           # plain words in order, for the phrase check
        for m in TOKEN_RE.finditer(text):
            kind = "rel" if m.lastgroup == "rel1" else m.lastgroup
            start, end = m.span()
            tok = m.group(0)
            if kind in ("abs", "rel"):
                stripped = tok.rstrip(".,;:!?)]}")
                end = start + len(stripped)
                tok = stripped
                if not tok:
                    continue
            if kind == "abs":
                warn("real_path", start, end, "an absolute path: it can name people, folders and repositories")
                prose.clear()
                continue
            if kind == "rel":
                new, missing = self._path_to_twin(tok)
                if missing:
                    warn("real_path", start, end, "a project path the twin does not have (no twin alias)")
                out.put(start, end, new)
                prose.clear()
                continue
            if kind == "num":
                v = num_value(tok)
                if v is not None and v in nums:
                    warn("secret_value", start, end, "equal to the value of a secret constant (K_)")
                prose.clear()
                continue
            # an identifier. A name that is a plain English word (block, key, state) is a name only where the
            # text is code: in backticks or a fence, or next to code punctuation (block[i], ctx.key, key(...)).
            # In prose it stays a word: "encrypt the first block" must not become "encrypt the v_0030 v_0008".
            plain = PLAIN_RE.fullmatch(tok) is not None
            if plain and (tok in self.withheld or tok in self.fwd or tok in self.dirs) \
                    and not self._code_context(text, start, end, code_spans):
                prose.append((tok, start, end))
                self._phrase(prose, warn)
                continue
            if tok in self.withheld:
                out.put(start, end, self.withheld[tok])
                prose.clear()
                continue
            if tok in self.fwd:
                out.put(start, end, self.fwd[tok])
                prose.clear()
                continue
            if tok in self.dirs:
                out.put(start, end, self.dirs[tok])
                prose.clear()
                continue
            if looks_like_identifier(tok):
                prose.clear()
                # the project folder name is reported once, as the project name (below), not as an identifier too
                if not (tok in self.kept or tok in self.twin_names or ALIAS_LIKE_RE.fullmatch(tok)
                        or tok in ALWAYS_KEEP or is_reserved(tok) or tok.lower() == self.project.root.name.lower()):
                    hit = sorted({p for p in name_words(tok) if p in self.parts})
                    warn("unknown_identifier", start, end,
                         "not in the vault: it may be a real name the twin does not cover"
                         + (f" (it has part '{hit[0]}' of real names)" if hit else ""))
                continue
            low = tok.lower()
            if low in self.parts and low not in self.allow:
                ex = self.part_example.get(low, "")
                common = is_common_word(low) and low not in self.own
                warn("name_part", start, end,
                     (f"part of real names (e.g. {ex})" if ex else "part of real names")
                     + ("; a common English word" if common else ""), "info" if common else "warning")
            prose.append((low, start, end))
            self._phrase(prose, warn)
        for term, rx in self._terms():
            for m in rx.finditer(text):
                warn("sensitive_term", m.start(), m.end(), term, "info" if term.endswith("(common words)") else "warning")
        for body in secret_texts:
            for m in re.finditer(re.escape(body), text):
                warn("secret_value", m.start(), m.end(), "equal to a secret text constant (K_)")
        # a credential in the request, by its format; the warning carries only the masked value (the
        # position and length still mark it in the request)
        for h in secretscan.scan(text, self.allow):
            line, col = _line_col(text, h.start)
            warns.append(Warning_("secret", h.shown, h.start, h.end - h.start, line, col,
                                  f"{h.kind}: never send credentials to an AI" if not h.hint else
                                  "a high-entropy value for a password, secret or token name",
                                  "info" if h.hint else "warning"))
        # a phrase ("sample rate") says it once: not again for each of its words
        phrases = [(w.position, w.position + w.length) for w in warns if w.kind == "name_part" and " " in w.text]
        warns = [w for w in warns if not (w.kind == "name_part" and " " not in w.text and any(
            a <= w.position < b for a, b in phrases))]
        warns.sort(key=lambda w: (w.position, WARNING_KINDS.index(w.kind)))
        seen: set[tuple[str, int, int]] = set()
        unique = []
        for w in warns:
            key = (w.kind, w.position, w.length)
            if key not in seen:
                seen.add(key)
                unique.append(w)
        sugg, clear = references.suggest(text, {**self.fwd, **{n: b for n, b in self.withheld.items()}}, self.kinds)
        for c in sugg:
            c.file, c.line = self._locate(c.name)
        return Translation("to-twin", out.done(), out.replacements, unique, sugg, clear)

    def _locate(self, name: str) -> tuple[str, int]:
        """Where a real name is defined (a function's first line), else its first use; ("", 0) when not found.
        Only files that hold the name are parsed."""
        cache = self.__dict__.setdefault("_located", {})
        if name in cache:
            return cache[name]
        first: tuple[str, int] = ("", 0)
        word = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")
        for rel in sorted(self.paths):
            if self.project.left_out(rel):
                continue
            p = self.project.root / rel
            try:
                src = p.read_bytes().decode("utf-8", errors="replace")
            except OSError:
                continue
            m = word.search(src)
            if not m:
                continue
            if not first[0]:
                first = (rel, src.count("\n", 0, m.start()) + 1)
            lang = self.project._mode_for(rel)
            with contextlib.suppress(Exception):
                for fn in ledger.functions(src, lang or ""):
                    if fn.symbol.split(".")[-1].split("::")[-1] == name:
                        cache[name] = (rel, fn.start_line)
                        return cache[name]
        cache[name] = first
        return first

    def _phrase(self, prose: list[tuple[str, int, int]], warn) -> None:
        """The last words of the prose, spelling out a real name's words ("sample rate", "kestrel detect")."""
        if not self.phrases:
            return
        for n in range(min(self.max_phrase, len(prose)), 1, -1):
            seq = tuple(w for w, _, _ in prose[-n:])
            name = self.phrases.get(seq)
            if name:
                # every word common or technical, none the project's own ("return value" from return_value0):
                # information (0.7.0b10); "kestrel detect" stays a warning
                common = all(is_common_word(w) and w not in self.own for w in seq)
                warn("name_part", prose[-n][1], prose[-1][2], f"spells out part of the real name {name}"
                     + ("; common words only" if common else ""), "info" if common else "warning")
                del prose[:]
                return

    # -- back to the original -------------------------------------------------------------------------------
    @property
    def rtr(self):
        if self._rtr is None:
            self._rtr = self.project.reverse_translator()
        return self._rtr

    def current_name(self, tok: str) -> str:
        """A twin name from before the name space changed, as it is called now (else as it is)."""
        return tok if tok in self.twin_names else self.former.get(tok, tok)

    def _path_to_original(self, token: str) -> str:
        sep = "\\" if "\\" in token and "/" not in token else "/"
        lead = re.match(r"(?:\.{1,2}[\\/])*", token).group(0)
        body = token[len(lead):]
        trail = body[-1] if body[-1:] in "\\/" else ""
        body = body.rstrip("\\/")
        rel = SEP_RE.sub("/", body)
        hit = self.paths_back.get(rel)
        if hit:
            return lead + hit.replace("/", sep) + trail
        rtr = self.rtr
        out = []
        for p in rel.split("/"):
            stem, dot, ext = p.partition(".")
            p, stem = self.current_name(p), self.current_name(stem)
            out.append(rtr.dirs.get(p) or rtr.word(stem) + dot + ext)
        return lead + sep.join(out) + trail

    def to_original(self, text: str) -> Translation:
        rtr = self.rtr
        data = self.project.vault.data
        strings: dict[str, str] = data.get("strings", {})
        comments: dict[str, str] = data.get("comments", {})
        out = _Out(text)
        warns: list[Warning_] = []
        # quoted literals with a string id: the original literal, as import restores it in code
        quoted: list[tuple[int, int, str]] = []
        if strings:
            for m in QUOTED_RE.finditer(text):
                if STRING_ID_RE.search(m.group(0)):
                    back = strhide.restore_literal(m.group(0), strings, STRING_ID_RE)
                    if back != m.group(0):
                        quoted.append((m.start(), m.end(), back))
        qi = 0
        for m in TOKEN_RE.finditer(text):
            start, end = m.span()
            while qi < len(quoted) and quoted[qi][1] <= start:
                if quoted[qi][0] >= out.pos:
                    out.put(*quoted[qi])
                qi += 1
            if qi < len(quoted) and quoted[qi][0] < end:
                continue                               # inside a quoted literal restored as a whole
            kind = "rel" if m.lastgroup == "rel1" else m.lastgroup
            tok = m.group(0)
            if kind in ("abs", "rel"):
                tok = tok.rstrip(".,;:!?)]}")
                end = start + len(tok)
                if not tok:
                    continue
                if kind == "rel":
                    out.put(start, end, self._path_to_original(tok))
                continue
            if kind != "id":
                continue
            tok = self.current_name(tok)
            if tok in self.withheld_back:
                out.put(start, end, self.withheld_back[tok])
                continue
            if STRING_ID_RE.fullmatch(tok) and tok in strings:
                out.put(start, end, strings[tok])
                continue
            if COMMENT_ID_RE.fullmatch(tok) and tok in comments:
                out.put(start, end, comment_body(comments[tok]))
                continue
            new = rtr.word(tok)
            if new == tok and tok in rtr.dirs:
                new = rtr.dirs[tok]
            if new != tok:
                out.put(start, end, new)
            elif ALIAS_LIKE_RE.fullmatch(tok) and tok not in self.twin_names:
                line, col = _line_col(text, start)
                warns.append(Warning_("unknown_twin_name", tok, start, len(tok), line, col,
                                      "a name in the twin's style the vault does not know (a new name from the "
                                      "AI?): left as it is"))
        for q in quoted[qi:]:
            if q[0] >= out.pos:
                out.put(*q)
        return Translation("to-original", out.done(), out.replacements, warns)
