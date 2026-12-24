"""No regular expression of the shipped package may get out of hand on an unlucky text.

A pattern such as a repeat inside a repeat can need twice the time for every character more: one line in somebody
else's file then stalls the program. This test collects every pattern of the package; slow_search builds unlucky
texts from the pattern itself and measures how the time grows with the length.

* What counts is the growth between two sizes, not a time, so a slow computer gives the same answer. Clearly more
  than "twice the text, four times the time" (growth 2) fails the test.
* Patterns with a growth near 2 are printed as a list: file, line, the time at the largest size measured and the
  length for 10 seconds. They matter only on very long texts, so one fails the test only when it needs 10 seconds for
  fewer than 10,000 characters, counted on the computer the limit was set on.
* A search in LIMITED only ever gets a short text, because the code cuts it. It is judged by its time at that length
  (at most AT_LIMIT) instead of the 10,000 characters; the growth rule stays. The test reads the code and fails when a
  use of such a search no longer cuts the text as the table says.
* A computer can pause during one measurement. A search with a fault is therefore measured again, alone; it fails the
  test only when every measurement shows a fault. All of them are printed. When the time for this (AGAIN_ALL) is used
  up, a fault that could not be measured again counts.
* Patterns are read from the syntax tree, so those inside a call such as re.sub(...) count too, and from the loaded
  modules, for those in lists. A pattern that cannot be read here is named in NOT_READ, never skipped silently.

What this test cannot see:

* Loops. A slow loop in Python is no pattern; test_long_texts_same_result has the ones that are known.
* Mixed rows. The texts repeat one piece after one start; a pattern that is slow only on two different long rows in one
  text is not found.
* Patterns of bytes inside a list or a dict. They are skipped and not named. One that is written in a call is named.
* A name inside an expression, such as re.compile(part + "x") in a function: it counts as the word ``name``, so what the
  name really holds is not measured. Only a name that stands alone is followed to its values.
* A pattern that is also used under a second name: only the uses under its own name are read.
"""

from __future__ import annotations

import ast
import builtins
import importlib
import re
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "doppelcode"
sys.path.insert(0, str(ROOT))
from tests import doppel_home  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.slow_search import GROWTH, SEARCHES, SQUARE, TOO_SHORT, measure, slower, ten_seconds_at  # noqa: E402

CALLS = SEARCHES + ("compile", "match", "fullmatch")
READS = ("search", "match", "fullmatch", "findall", "finditer")     # the text is the first argument of these
AT_LIMIT = 0.1                  # seconds: the most a search in LIMITED may need for the longest text it can get
AGAIN = 2                       # how often a search with a fault is measured again before the fault counts
AGAIN_ALL = 600                 # seconds: the most all those repeats together may take

# The searches whose text the code cuts, at every use. (file, the name of the compiled pattern or the pattern written in
# the call, the text every use hands over, the most characters that has, why)
LIMITED = [
    ("secretconst.py", "_TABLE_NAME_RE", "src[max(0, start - 200):start]", 200,
     "the name of a table stands just before it"),
    ("lexer.py", r"\\\r?\n", "src[i:i + 3]", 3, "a backslash and a line end"),
    ("lexer.py", r'(?:\$+@?|@\$*)(?=")', "src[i:i + 8]", 8, "the marks before the quote of a C# string"),
]
SAMPLE = "name"                 # stands for a value known only at run time, for example re.escape(name)

# Patterns this test cannot read: they come from a setting or a parameter. {(file, the argument in the source): why}
NOT_READ = {
    ("project.py", "r"): "keep_regex of the project's config",
    ("project.py", r'"".join(r"([A-Za-z_]\w*?)" if is_p else re.escape(x) for is_p, x in slots) + r"\Z"'):
        "built from the project's own macros",
    ("toolchains.py", "pattern"): "two fixed texts, 'error:' and 'error CS' with a number",
}

# The three faults this test was written for, as they were. The search must find them.
FAULTS = [
    (r"(?:[A-Za-z]:)?(?:\.{1,2}|[\w.\-]+)?(?:(?:/|\\\\)+(?:\.{1,2}|[\w.\-]+)?)*", 0, ["fullmatch"]),
    (r"(?:\w+\s*(?:<[^<>]*>)?\s*::\s*)+$", 0, ["search"]),
    (r"(?i)\b([\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|auth[_-]?key|access[_-]?key|"
     r"private[_-]?key)[\w.-]*)[\"']?\s*[:=]\s*[\"']([^\s\"']{12,})[\"']", 0, ["search"]),
]


def _how(method: str) -> str:
    return "search" if method in SEARCHES else method


def _objects(value, depth: int = 0):
    """The compiled patterns in a module's variable: itself, or inside lists and dicts."""
    if isinstance(value, re.Pattern):
        yield value
    elif depth < 4 and isinstance(value, dict):
        for v in value.values():
            yield from _objects(v, depth + 1)
    elif depth < 4 and isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            yield from _objects(v, depth + 1)


def _value(node: ast.expr, module):
    """The value of an expression; a name known only at run time counts as SAMPLE. Raises when that is not enough."""
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    space = dict(vars(module))
    space.update({n: SAMPLE for n in names if n not in space and not hasattr(builtins, n)})
    return eval(compile(ast.Expression(node), "<pattern>", "eval"), space)


def _texts_of(node: ast.expr, module, scope: ast.AST) -> list[str] | None:
    """Every text a pattern argument can be, or None when it cannot be read."""
    if isinstance(node, ast.IfExp):
        parts = [_texts_of(n, module, scope) for n in (node.body, node.orelse)]
        return None if None in parts else parts[0] + parts[1]
    if isinstance(node, ast.Name) and not hasattr(module, node.id):
        given = [n.value for n in ast.walk(scope) if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == node.id for t in n.targets)]
        parts = [_texts_of(v, module, scope) for v in given]
        return None if not parts or None in parts else [t for p in parts for t in p]
    try:
        value = _value(node, module)
    except Exception:
        return None
    value = getattr(value, "pattern", value)
    return [value] if isinstance(value, str) else None


def _trees() -> dict[str, ast.Module]:
    return {p.name: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(PACKAGE.glob("*.py"))
            if p.name != "__main__.py"}


def _cut_to(node: ast.expr) -> int | None:
    """The most characters of ``s[i:i + N]`` or ``s[max(0, i - N):i]``; None for anything else."""
    if not (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and node.slice.step is None):
        return None
    low, high = node.slice.lower, node.slice.upper
    if low is None or high is None:
        return None

    def number(part: ast.expr, op: type, start: ast.expr) -> int | None:
        if isinstance(part, ast.BinOp) and isinstance(part.op, op) and ast.dump(part.left) == ast.dump(start) \
                and isinstance(part.right, ast.Constant) and type(part.right.value) is int:
            return part.right.value
        return None

    if isinstance(low, ast.Call) and isinstance(low.func, ast.Name) and low.func.id == "max" and len(low.args) == 2 \
            and isinstance(low.args[0], ast.Constant) and low.args[0].value == 0:
        return number(low.args[1], ast.Sub, high)
    return number(high, ast.Add, low)


def limit_faults(trees: dict[str, ast.Module], file: str, what: str, text: str, limit: int) -> list[str]:
    """Why an entry of LIMITED does not hold in this code; empty when every use hands over ``text``."""
    named = what.isidentifier()
    wanted = ast.parse(text, mode="eval").body
    if _cut_to(wanted) != limit:
        return [f"{file} {what!a}: {text} does not cut to {limit} characters"]
    allowed: set[int] = set()               # the places where the search may stand
    uses = 0
    for name, tree in trees.items():
        if named and name == file:
            for n in tree.body:
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.Call) \
                        and ast.unparse(n.value.func) == "re.compile":
                    allowed.add(id(n.targets[0]))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in READS
                    and not n.keywords and len(n.args) == (1 if named else 2)
                    and ast.dump(n.args[-1]) == ast.dump(wanted)):
                continue
            if named:
                here = n.func.value
            elif name == file and ast.unparse(n.func.value) == "re":
                here = n.args[0]
            else:
                continue
            allowed.add(id(here))
            uses += getattr(here, "id", getattr(here, "attr", getattr(here, "value", None))) == what
    faults = [] if uses else [f"{file} {what!a}: no use that hands over {text}"]
    for name, tree in trees.items():
        for n in ast.walk(tree):
            if named:           # any other mention: another text, an import, a second name, the name as a text
                found = (isinstance(n, ast.Name) and n.id == what) or (isinstance(n, ast.Attribute) and n.attr == what) \
                    or (isinstance(n, ast.alias) and what in (n.name, n.asname)) \
                    or (isinstance(n, ast.Constant) and n.value == what)
            else:
                found = isinstance(n, ast.Constant) and n.value == what
            if found and id(n) not in allowed:
                faults.append(f"{file} {what!a}: {name}:{getattr(n, 'lineno', '?')} uses it in another way")
    return faults


def limits(patterns: list[dict]) -> tuple[dict[int, int], list[str]]:
    """(number of a pattern -> its limit, what is wrong with LIMITED)."""
    trees, out, faults = _trees(), {}, []
    for file, what, text, limit, _why in LIMITED:
        pattern = what
        if what.isidentifier():
            compiled = getattr(importlib.import_module("doppelcode." + file[:-3]), what, None)
            pattern = getattr(compiled, "pattern", None)
        here = [i for i, p in enumerate(patterns) if p["file"] == file and p["pattern"] == pattern]
        if len(here) != 1:
            faults.append(f"{file} {what!a}: {len(here)} patterns of the package fit this entry, not one")
        out.update({i: limit for i in here})
        faults += limit_faults(trees, file, what, text, limit)
    return out, faults


def at_limit(got: dict, scale: float, limit: int) -> float | None:
    """Seconds for a text of ``limit`` characters on the computer the limits were set on, from the measured time,
    length and growth. None when the growth was not measured well: then the search is judged as an unlimited one."""
    if not SQUARE < got["growth"] <= GROWTH:
        return None
    return got["seconds"] / scale * (limit / got["length"]) ** got["growth"]


def verdict(got: dict, scale: float, limit: int | None = None) -> str:
    """What is wrong with a measured search: "" nothing, "bad" its growth, "short" 10 seconds on a short text,
    "slow" too much time at its limit."""
    if got["growth"] > GROWTH:
        return "bad"
    if got["growth"] <= 0:
        return ""
    took = None if limit is None else at_limit(got, scale, limit)
    if took is not None:
        return "slow" if took > AT_LIMIT else ""
    return "short" if ten_seconds_at(got, scale) < TOO_SHORT else ""


def confirmed(jobs: list, found: dict, scale: float, limit: dict, again, clock,
              timer=time.monotonic) -> tuple[dict, list, set]:
    """(number -> verdict, the measurements of those measured again as (number, got, scale, verdict), the numbers for
    which the time ran out).

    A search with a verdict is measured again, alone, with the computer's speed taken right with it, at most AGAIN
    more times. The verdict stays only when no measurement is fine. All these repeats together get AGAIN_ALL seconds;
    a search that could not be measured again after that keeps its verdict."""
    says = {i: verdict(found[i], scale, limit.get(i)) for i in found}
    seen, cut, spent = [], set(), 0.0
    for i in sorted(found):
        if not says[i]:
            continue
        seen.append((i, found[i], scale, says[i]))
        for _ in range(AGAIN):
            if spent >= AGAIN_ALL:
                cut.add(i)
                break
            start = timer()
            got, now = again([jobs[i]])[0], clock()
            spent += timer() - start
            says[i] = verdict(got, now, limit.get(i))
            seen.append((i, got, now, says[i]))
            if not says[i]:
                break
    return says, seen, cut


def collect() -> tuple[list[dict], set[tuple[str, str]]]:
    """(patterns: file, line, pattern, flags, how it is used), and the ones that cannot be read."""
    trees = _trees()
    used: dict[str, set[str]] = {}          # name of a compiled pattern -> how the package uses it
    for tree in trees.values():
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and n.attr in CALLS and n.attr != "compile" \
                    and isinstance(n.value, (ast.Name, ast.Attribute)):
                used.setdefault(getattr(n.value, "id", getattr(n.value, "attr", "")), set()).add(_how(n.attr))
    found: dict[tuple, dict] = {}
    not_read: set[tuple[str, str]] = set()

    def add(file: str, line: int, pattern: str, flags: int, how) -> None:
        one = found.setdefault((file, line, pattern, flags),
                               {"file": file, "line": line, "pattern": pattern, "flags": flags, "how": []})
        one["how"] = sorted({*one["how"], *how})

    for file, tree in trees.items():
        module = importlib.import_module("doppelcode" if file == "__init__.py" else "doppelcode." + file[:-3])
        names = {"re"}
        scopes: dict[ast.AST, ast.AST] = {}
        targets: dict[ast.AST, str] = {}
        for n in ast.walk(tree):            # outer functions come first, so the innermost one stays
            if isinstance(n, ast.Import):
                names |= {a.asname for a in n.names if a.name == "re" and a.asname}
            if isinstance(n, ast.ImportFrom) and n.module == "re":
                not_read.add((file, "from re import"))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.update({c: n for c in ast.walk(n)})
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
                targets[n.value] = n.targets[0].id
        in_lists = []                       # compiled from a loop variable of the module
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CALLS
                    and isinstance(n.func.value, ast.Name) and n.func.value.id in names):
                continue
            method = n.func.attr
            position = {"compile": 1, "sub": 4, "subn": 4, "split": 3}.get(method, 2)
            flags = next((k.value for k in n.keywords if k.arg == "flags"),
                         n.args[position] if len(n.args) > position else None)
            texts = _texts_of(n.args[0], module, scopes.get(n, tree))
            if texts is None:
                if n not in scopes and method == "compile":
                    in_lists.append(n)      # read from the loaded module below
                else:
                    not_read.add((file, ast.unparse(n.args[0])))
                continue
            how = used.get(targets.get(n, ""), {"search", "fullmatch"}) if method == "compile" else {_how(method)}
            for text in texts:
                add(file, n.lineno, text, int(_value(flags, module)) if flags is not None else 0, how)
        have = {(p["file"], p["pattern"]) for p in found.values()}
        for n in tree.body:
            inner = {id(c) for c in ast.walk(n)}
            here = [c for c in in_lists if id(c) in inner]
            new = 0
            for name in [t.id for t in getattr(n, "targets", []) if isinstance(t, ast.Name)]:
                for rx in _objects(vars(module).get(name)):
                    if isinstance(rx.pattern, str) and (file, rx.pattern) not in have:
                        add(file, n.lineno, rx.pattern, rx.flags & ~re.UNICODE, {"search", "fullmatch"})
                        new += 1
            if not new:
                not_read |= {(file, ast.unparse(c.args[0])) for c in here}
    return list(found.values()), not_read


class PatternSpeedTests(unittest.TestCase):
    def test_the_search_finds_the_known_faults(self):
        found = measure([list(f) for f in FAULTS])
        self.assertEqual([i for i in sorted(found) if found[i]["growth"] > GROWTH], [0, 1, 2], found)

    def test_a_known_fault_is_found_with_and_without_a_limit(self):
        got = measure([list(FAULTS[1])])[0]
        self.assertEqual([verdict(got, 1.0), verdict(got, 1.0, 200)], ["bad", "bad"], got)

    def test_the_verdict_on_fixed_numbers(self):
        def got(seconds: float, length: int, growth: float = 2.0) -> dict:
            return {"seconds": seconds, "length": length, "growth": growth}

        near = got(10 * (4000 / 9709) ** 2, 4000)           # 10 seconds at 9709 characters
        self.assertEqual(verdict(near, 1.0), "short")
        self.assertEqual(verdict(near, 1.0, 200), "")
        self.assertAlmostEqual(at_limit(near, 1.0, 200), 0.00424, places=5)
        self.assertEqual(verdict(got(3.0, 200), 1.0, 200), "slow")          # seconds at its limit
        self.assertEqual(verdict(got(3.0, 200, 1.0), 1.0, 200), "short")    # growth not clear: as without a limit
        self.assertEqual(verdict(got(3.0, 200, 3.0), 1.0, 200), "bad")

    def test_only_a_fault_in_every_measurement_counts(self):
        stall = {"seconds": 5.0, "length": 0, "growth": 99.0}           # as a child that ended itself
        fine = {"seconds": 0.1, "length": 4000, "growth": 2.0}

        def run(*measurements: dict) -> tuple[str, int]:
            later = iter(measurements[1:])
            says, seen, _ = confirmed([["x", 0, ["search"]]], {0: measurements[0]}, 1.0, {},
                                   lambda _jobs: {0: next(later)}, lambda: 1.0)
            return says[0], len(seen)

        self.assertEqual(run(fine), ("", 0))
        self.assertEqual(run(stall, fine), ("", 2))
        self.assertEqual(run(stall, stall, fine), ("", 3))
        self.assertEqual(run(stall, stall, stall), ("bad", 3))

    def test_a_known_fault_stays_a_fault_when_measured_again(self):
        jobs = [list(FAULTS[1])]
        says, seen, _ = confirmed(jobs, measure(jobs), slower(), {}, measure, slower)
        self.assertEqual((says[0], len(seen)), ("bad", 1 + AGAIN), seen)

    def test_a_fault_that_cannot_be_measured_again_counts(self):
        stall = {"seconds": 5.0, "length": 0, "growth": 99.0}
        fine = {"seconds": 0.1, "length": 4000, "growth": 2.0}
        jobs = [["x", 0, ["search"]], ["y", 0, ["search"]]]

        def run(got: dict, cost: float) -> tuple[dict, int, set]:
            clock = [0.0]                   # invented seconds: each repeat takes ``cost`` of them

            def again(_jobs: list) -> dict:
                clock[0] += cost
                return {0: got}

            says, seen, cut = confirmed(jobs, {0: stall, 1: stall}, 1.0, {}, again, lambda: 1.0, lambda: clock[0])
            return says, len(seen), cut

        self.assertEqual(run(fine, AGAIN_ALL + 1), ({0: "", 1: "bad"}, 3, {1}))     # the second is never repeated
        self.assertEqual(run(stall, AGAIN_ALL), ({0: "bad", 1: "bad"}, 3, {0, 1}))  # cut after one repeat
        self.assertEqual(run(fine, 1.0), ({0: "", 1: ""}, 4, set()))

    def test_the_time_for_repeats_is_not_touched_without_a_fault(self):
        def never(*_args):
            self.fail("nothing to measure again")

        fine = {"seconds": 0.1, "length": 4000, "growth": 2.0}
        says, seen, cut = confirmed([["x", 0, ["search"]]], {0: fine}, 1.0, {}, never, never, never)
        self.assertEqual((says, seen, cut), ({0: ""}, [], set()))

    def test_a_limit_that_the_code_no_longer_has_is_found(self):
        def faults(code: str, what: str = "_RE") -> list[str]:
            return limit_faults({"a.py": ast.parse(code)}, "a.py", what, "s[i:i + 8]", 8)

        named = "_RE = re.compile('x+')\n_RE.search(s[i:i + 8])\n"
        inline = "re.match('x+', s[i:i + 8])\n"
        self.assertEqual(faults(named), [])
        self.assertEqual(faults(inline, "x+"), [])
        for more in ("_RE.search(s)", "_RE.search(s[i:i + 9])", "other = _RE", "from a import _RE as other",
                     "getattr(a, '_RE')"):
            self.assertTrue(faults(named + more), more)
        for more in ("re.match('x+', s)", "re.compile('x+')"):
            self.assertTrue(faults(inline + more, "x+"), more)
        self.assertTrue(faults("_RE = re.compile('x+')\n_RE.search(s)\n"))
        self.assertTrue(faults("_RE = re.compile('x+')\n"))
        self.assertTrue(limit_faults({"a.py": ast.parse(named)}, "a.py", "_RE", "s[i:i + 8]", 9))

    def test_every_pattern_is_read(self):
        patterns, not_read = collect()
        self.assertEqual(not_read, {(file, ast.unparse(ast.parse(text, mode="eval"))) for file, text in NOT_READ})
        self.assertGreater(len(patterns), 150)
        text = (PACKAGE / "strhide.py").read_text(encoding="utf-8").splitlines()
        inline = [p for p in patterns if p["file"] == "strhide.py" and "re.fullmatch(r\"__" in text[p["line"] - 1]]
        self.assertEqual(len(inline), 1)            # a pattern inside a call is there, with its line
        self.assertTrue(any(p["file"] == "languages.py" for p in patterns))      # and those in a list

    def test_no_pattern_gets_out_of_hand(self):
        patterns, _ = collect()
        limit, faults = limits(patterns)
        self.assertEqual(faults, [], "\n".join(["LIMITED does not fit the code:", *faults]))
        jobs = [[p["pattern"], p["flags"], p["how"]] for p in patterns]
        found = measure(jobs)
        self.assertEqual(len(found), len(patterns))
        scale = slower()
        ten = {i: ten_seconds_at(got, scale) for i, got in found.items() if got["growth"] > 0}
        lines = {i: f"  doppelcode/{patterns[i]['file']}:{patterns[i]['line']}  {found[i]['how']}  growth "
                    f"{found[i]['growth']:.1f}  {found[i]['seconds'] * 1000:.0f} ms at {found[i]['length']} characters, "
                    f"10 s at about {ten[i]:.0f}  {patterns[i]['pattern'][:60]!a}"
                 for i in sorted(ten, key=ten.get)}
        for i in set(limit) & set(lines):
            took = at_limit(found[i], scale, limit[i])
            lines[i] += f"  [cut to {limit[i]}" + ("]" if took is None else f": {took * 1000:.2f} ms there]")
        says, seen, cut = confirmed(jobs, found, scale, limit, measure, slower)
        for i in cut:
            lines[i] += "  not measured again, time used up"
            print(lines[i])
        for i, got, now, said in seen:
            print(f"measured {sum(s[0] == i for s in seen)} times: doppelcode/{patterns[i]['file']}:"
                  f"{patterns[i]['line']}  growth {got['growth']:.1f}, {got['seconds'] * 1000:.0f} ms at "
                  f"{got['length']} characters, computer {now:.2f}: {said or 'fine'}")
        bad = [line for i, line in lines.items() if says[i] == "bad"]
        short = [line for i, line in lines.items() if says[i] == "short"]
        slow = [line for i, line in lines.items() if says[i] == "slow"]
        square = [line for line in lines.values() if line not in bad]
        print("\n".join(["", f"{len(patterns)} patterns; {len(bad)} get out of hand:", *bad,
                         f"{len(square)} need about four times the time for twice the text:", *square]))
        self.assertEqual(len(bad), 0, "\n".join(["patterns that get out of hand:", *bad]))
        self.assertEqual(len(short), 0, "\n".join([f"10 seconds for fewer than {TOO_SHORT} characters:", *short]))
        self.assertEqual(len(slow), 0, "\n".join([f"more than {AT_LIMIT} s for the longest text they get:", *slow]))


if __name__ == "__main__":
    unittest.main()
