"""Loose references in a request: "optimize the rms calculation function" names
calculate_rms without writing it. The real names of the vault are split into words (calculate_rms -> calculate,
rms; KestrelDetect -> kestrel, detect; crc32_update -> crc, 32, update), the request's words are matched against
them, and the candidates are ranked: more matched words first, then exact words over partial ones ("calculation"
for "calculate"). Local and deterministic: no network, no model."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# words of a request that say what kind of thing is meant, or how to treat it: never matched against name words
STOP_WORDS = frozenset("""
a an the this that these those of in on at to for from with by and or but not no is are was be been it its
please pls plz can could would should will you me my our we i us let lets
function functions func method methods routine procedure class classes struct type variable var field member macro
constant file files code module part one ones thing logic implementation
optimize optimise improve fix refactor rewrite change update review explain check test add remove make use speed up
faster slower better clean simplify document comment rename move handle
""".split())

WORD_RE = re.compile(r"[A-Za-z]+|\d+")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
MIN_PREFIX = 5            # "calcul" ~ "calculate"; "detect" is a prefix of "detection"


def name_words(name: str) -> list[str]:
    """calculate_rms -> [calculate, rms]; KestrelDetect -> [kestrel, detect]; crc32_update -> [crc, 32, update]."""
    out: list[str] = []
    for part in re.split(r"[_\W]+", name):
        out += [w.lower() for w in _CAMEL_RE.findall(part)]
    return [w for w in out if w]


def _identifier_like(w: str) -> bool:
    """calculate_rms, KestrelDetect, crc32: a name, not a word of prose."""
    return "_" in w or any(c.isdigit() for c in w) or re.search(r"[a-z][A-Z]", w) is not None


def _partial(a: str, b: str) -> bool:
    """Two different words of one stem: one a prefix of the other (4+ letters), or a common prefix of 5+ letters."""
    if a == b:
        return False
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 4 and long_.startswith(short):
        return True
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= MIN_PREFIX


@dataclass
class Candidate:
    name: str                       # the real name
    twin: str                       # its twin name
    kind: str = ""                  # func, var, type, macro (the vault's kinds)
    words: list[str] = field(default_factory=list)
    matched: int = 0
    exact: int = 0
    file: str = ""                  # where it is defined, when known (project path)
    line: int = 0

    @property
    def score(self) -> tuple[int, int, float]:
        return (self.matched, self.exact, self.matched / max(len(self.words), 1))

    def to_json(self) -> dict:
        return {"name": self.name, "twin": self.twin, "kind": self.kind, "file": self.file, "line": self.line,
                "matched": self.matched, "exact": self.exact, "words": self.words}


def suggest(text: str, names: dict[str, str], kinds: dict[str, str] | None = None, limit: int = 5) -> \
        tuple[list[Candidate], bool]:
    """The candidates for ``text`` (best first, at most ``limit``) and whether the first one is a clear pick.
    ``names``: real name -> twin name. A name written as it is in the request is no candidate (translate replaces it
    already). Nothing is suggested from one word that is only partly matched."""
    kinds = kinds or {}
    # a name written as it is gives no words ("explain calculate_rms" must not suggest rms_window); a name that is a
    # plain word ("block", a parameter) is still a word of the request
    present = {w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text) if w in names and _identifier_like(w)}
    loose = re.sub(r"[A-Za-z_][A-Za-z0-9_]*", lambda m: " " if m.group(0) in present else m.group(0), text)
    req = [w.lower() for w in WORD_RE.findall(loose)]
    req_words = [w for w in req if w not in STOP_WORDS and len(w) >= 2]
    if not req_words:
        return [], False
    out: list[Candidate] = []
    for real, twin in names.items():
        if real in present:
            continue
        words = name_words(real)
        if not words:
            continue
        matched = exact = 0
        exact_long = False
        for w in words:
            if w in req_words:
                matched += 1
                exact += 1
                exact_long = exact_long or len(w) >= 3
            elif len(w) >= 3 and any(_partial(w, r) for r in req_words if len(r) >= 3):
                matched += 1
        # two words, or one word of 3+ letters written exactly ("the rms function": calculate_rms, rms_window);
        # a single partial match ("calculation" alone) is too weak
        if matched >= 2 or exact_long:
            out.append(Candidate(real, twin, kinds.get(real, ""), words, matched, exact))
    if not out:
        return [], False
    # functions first on a tie (requests talk about functions most), then shorter names, then by name
    out.sort(key=lambda c: (-c.score[0], -c.score[1], -c.score[2], c.kind != "func", len(c.words), c.name))
    best = out[0]
    clear = len(out) == 1 or out[1].score[:2] < best.score[:2]
    if clear:
        return [best], True
    return [c for c in out if c.score[:2] == best.score[:2]][:limit], False
