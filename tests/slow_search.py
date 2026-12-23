"""Looks for a text on which a regular expression gets out of hand, for test_pattern_speed.

``measure`` builds unlucky texts from each pattern itself (its own repeats, many times over, then a character that
does not fit) and measures how the time grows with the length. It does so in a child process that ends itself when
one text takes too long: this file, started as a program. The parent then names that pattern and goes on with the
next.

The child is a file of its own, and not the test file, so that it loads nothing it does not need: it gets the
patterns as text, imports nothing of the package and makes no temporary per-user folder.

Limit: each text repeats one piece after one start, so a pattern that is slow only on two different long rows in one
text is not found. test_pattern_speed lists what else is not seen.
"""

from __future__ import annotations

import faulthandler
import itertools
import json
import math
import re
import re._constants as op
import re._parser as parser
import subprocess
import sys
import time
from pathlib import Path

SEARCHES = ("search", "sub", "subn", "findall", "finditer", "split")
GROWTH = 2.5                    # 2 is "twice the text, four times the time"; 3 is cubic, more is exponential
SQUARE = 1.5                    # from here to GROWTH a pattern is on the printed list
STEEP = 5                       # exponential: longer texts are tried in small steps
TOO_SHORT = 10_000              # characters: a pattern that needs 10 seconds for a shorter text fails the test too
NOTICE = 0.002                  # seconds: below this a time says nothing; above it a pattern is looked at more closely
ENOUGH = 0.1                    # seconds: growth is judged on times this long only (shorter ones mislead)
ONE_TEXT = 5                    # seconds: the child ends itself
SIZES = (5, 8, 11, 14, 17, 20, 23, 26, 30, 35, 41)
LONGEST = 500                   # characters, for the last size of the search
LARGEST = 4000                  # characters, for the printed list


# ------------------------------------------------------------------------------------- unlucky texts
def _fits(items, char: str) -> bool:
    kinds = {op.CATEGORY_DIGIT: r"\d", op.CATEGORY_NOT_DIGIT: r"\D", op.CATEGORY_SPACE: r"\s",
             op.CATEGORY_NOT_SPACE: r"\S", op.CATEGORY_WORD: r"\w", op.CATEGORY_NOT_WORD: r"\W"}
    no, yes = False, False
    for kind, value in items:
        if kind is op.NEGATE:
            no = True
        elif kind is op.LITERAL:
            yes |= ord(char) == value
        elif kind is op.RANGE:
            yes |= value[0] <= ord(char) <= value[1]
        elif kind is op.CATEGORY:
            yes |= re.match(kinds[value], char) is not None
    return yes != no


def _characters(items) -> list[str]:
    """One character of each kind that a character class accepts: a letter, a digit, a space, a mark."""
    out = []
    for group in ("aAfx", "01", " \t\n", "-./_:=\\\"'<>#*+,;(){}[]`~!%&@$^|?"):
        out += [c for c in group if _fits(items, c)][:1]
    return out or [chr(v if k is op.LITERAL else v[0]) for k, v in items if k in (op.LITERAL, op.RANGE)][:1]


def _one(node) -> list[str]:
    """A few texts for one part of a pattern, the shortest first."""
    kind, value = node
    if kind is op.LITERAL:
        return [chr(value)]
    if kind is op.NOT_LITERAL:
        return _characters([(op.NEGATE, None), (op.LITERAL, value)])
    if kind is op.ANY:
        return ["a", " "]
    if kind is op.IN:
        return _characters(value) or [""]
    if kind is op.BRANCH:
        return _some(itertools.chain.from_iterable(_several(b)[:3] for b in value[1]), 6)
    if kind is op.SUBPATTERN:
        return _several(value[3])
    if kind is op.ATOMIC_GROUP:
        return _several(value)
    if kind in (op.MAX_REPEAT, op.MIN_REPEAT, op.POSSESSIVE_REPEAT):
        least, _most, body = value
        return ([""] if least == 0 else []) + [t * max(least, 1) for t in _several(body)]
    return [""]                             # a place (^, \b), a look ahead or behind, a reference


def _some(texts, most: int) -> list[str]:
    return list(itertools.islice(dict.fromkeys(texts), most))


def _several(nodes) -> list[str]:
    """Texts for parts in a row: each part at its shortest, then one part at a time in its other forms."""
    parts = [_one(n) for n in nodes]
    first = [p[0] for p in parts]
    out = ["".join(first), "".join(p[-1] for p in parts)]
    for i, p in enumerate(parts):
        out += ["".join([*first[:i], other, *first[i + 1:]]) for other in p[1:]]
    return _some(out, 14)


def _inside(node) -> list:
    kind, value = node
    if kind is op.BRANCH:
        return list(value[1])
    if kind is op.SUBPATTERN:
        return [value[3]]
    if kind is op.ATOMIC_GROUP:
        return [value]
    if kind in (op.MAX_REPEAT, op.MIN_REPEAT, op.POSSESSIVE_REPEAT):
        return [value[2]]
    if kind in (op.ASSERT, op.ASSERT_NOT):
        return [value[1]]
    return []


def unlucky(pattern: str, flags: int) -> list[tuple[str, str]]:
    """(what stands before, what is repeated), from the parts of the pattern."""
    out: dict[tuple[str, str], None] = {}

    def walk(nodes, before: str) -> None:
        nodes = list(nodes)
        starts = [before]
        for n in nodes:
            starts.append(starts[-1] + _one(n)[0])
        for i in range(len(nodes)):
            for width in (1, 2, 3, len(nodes)):
                if i + width <= len(nodes):
                    for text in _several(nodes[i:i + width]):
                        if text:
                            out[("", text)] = None
                            out[(starts[i], text)] = None
            for body in _inside(nodes[i]):
                walk(body, starts[i])

    walk(parser.parse(pattern, flags), "")
    return list(out)


# ------------------------------------------------------------------------------------------ measuring
def seconds(rx: re.Pattern, how: str, text: str, times: int = 1) -> float:
    best = math.inf
    for _ in range(times):
        start = time.perf_counter()
        if how == "search":
            for _m in rx.finditer(text):
                pass
        else:
            getattr(rx, how)(text)
        best = min(best, time.perf_counter() - start)
        if best > ENOUGH:                   # long enough to compare: no need to repeat it
            break
    return best


def _compare(rx: re.Pattern, how: str, long: str, short: str) -> tuple[float, float]:
    """(growth, seconds of the long text)"""
    a, b = seconds(rx, how, long, 3), seconds(rx, how, short, 3)
    return math.log(max(a, 1e-7) / max(b, 1e-7)) / math.log(len(long) / len(short)), a


def look(pattern: str, flags: int, how: list[str]) -> dict:
    """The worst text found: {"growth", "seconds", "length", "how", "text"}; growth 0 when none is worth a look."""
    def row(growth: float, took: float, length: int, way: str, *text: str) -> dict:
        return {"growth": growth, "seconds": took, "length": length, "how": way, "text": text}

    def sure(n: int, steep: bool, way: str, before: str, part: str, after: str) -> dict:
        """Growth is judged here only: on times of ENOUGH and more. Longer and longer texts until the shorter of two
        takes that long; for a steep one (exponential) in small steps, until the longer does."""
        while True:
            faulthandler.dump_traceback_later(ONE_TEXT, exit=True)
            text = before + part * n + after
            took = seconds(rx, way, text)
            if took >= ENOUGH:
                other = before + part * (n // 2 if steep else n * 2) + after
                took_other = seconds(rx, way, other)
                short, long = sorted([(len(text), took), (len(other), took_other)])
                growth = math.log(long[1] / max(short[1], 1e-7)) / math.log(long[0] / short[0])
                return row(growth, long[1], long[0], way, before, part, after)
            n += max(1, n // 8) if steep else n

    rx = re.compile(pattern, flags)
    worst: list[tuple[float, str, str, str, str]] = []
    doubt: list[tuple] = []
    for before, part in unlucky(pattern, flags):
        last = LONGEST // len(part)
        for way in how:
            for after in ("!", "\n", ""):
                faulthandler.dump_traceback_later(ONE_TEXT, exit=True)
                took, text = 0.0, "x"
                for n in (*SIZES, *([last] if last > SIZES[-1] else [])):
                    if n * len(part) > 2 * LONGEST and n > 23:
                        break
                    text = before + part * n + after
                    took = seconds(rx, way, text)
                    if took > NOTICE:
                        growth, again = _compare(rx, way, text, before + part * (n // 2) + after)
                        if again > NOTICE and growth > STEEP:
                            got = sure(n, True, way, before, part, after)
                            if got["growth"] > GROWTH:
                                return got
                        elif again > NOTICE and growth > GROWTH:
                            doubt.append((again / len(text) ** 2, n, False, way, before, part, after))
                            break
                worst.append((took / len(text), way, before, part, after))
    out = row(0.0, 0.0, 0, "")
    # the slowest for their length: a cubic one is far slower than a quadratic one there
    for _, *case in sorted(doubt, reverse=True)[:3]:
        got = sure(*case)
        if got["growth"] > GROWTH:
            return got
        out = max(out, got, key=lambda r: r["growth"])
    if out["growth"] > SQUARE:
        return out
    for _, way, before, part, after in sorted(worst, reverse=True)[:2]:
        for size in (LARGEST // 4, LARGEST // 2, LARGEST):
            faulthandler.dump_traceback_later(ONE_TEXT, exit=True)
            n = max(size // len(part), 2)
            growth, took = _compare(rx, way, before + part * n + after, before + part * (n // 2) + after)
            if took > ENOUGH / 3 or size == LARGEST:
                length = len(before) + n * len(part) + len(after)
                if took > NOTICE and growth > SQUARE:
                    got = row(growth, took, length, way, before, part, after)
                    if growth > GROWTH or ten_seconds_at(got) < 3 * TOO_SHORT:      # near a limit: measure longer
                        got = sure(n, False, way, before, part, after)
                    out = max(out, got, key=lambda r: r["growth"])
                break
    return out


def ten_seconds_at(got: dict, slower: float = 1.0) -> float:
    """The length at which a quadratic pattern needs 10 seconds; ``slower``: this computer against the usual one."""
    return got["length"] * math.sqrt(10 * slower / max(got["seconds"], 1e-7))


def slower() -> float:
    """How much slower than the computer these limits were set on. It needed 0.37 seconds for this text."""
    return seconds(re.compile(r"[uUlLfF]+$"), "search", "f" * 8000 + "!", 3) / 0.37


def _child() -> None:
    jobs = json.loads(sys.stdin.buffer.read())
    for i, (pattern, flags, how) in jobs:
        print(json.dumps([i, None]), flush=True)
        print(json.dumps([i, look(pattern, flags, how)]), flush=True)
    faulthandler.cancel_dump_traceback_later()


def measure(jobs: list) -> dict[int, dict]:
    """Number of the job -> what ``look`` says. A child that ended itself is started again after that job."""
    todo, out = list(enumerate(jobs)), {}
    while todo:
        p = subprocess.run([sys.executable, str(Path(__file__).resolve())], capture_output=True,
                           input=json.dumps(todo).encode("utf-8"), timeout=600)
        lines = [json.loads(x) for x in p.stdout.decode("utf-8").splitlines()]
        out.update({i: got for i, got in lines if got is not None})
        if p.returncode == 0:
            break
        if not lines or lines[-1][1] is not None or b"Timeout" not in p.stderr:
            raise AssertionError("the child failed: " + p.stderr.decode("utf-8", errors="replace")[-2000:])
        at = lines[-1][0]
        out[at] = {"growth": 99.0, "seconds": ONE_TEXT, "length": 0, "how": "ended after the limit", "text": []}
        todo = [t for t in todo if t[0] > at]
    return out


if __name__ == "__main__":
    _child()
