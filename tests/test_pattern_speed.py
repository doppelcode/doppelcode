"""No regular expression of the shipped package may get out of hand on an unlucky text.

A pattern such as a repeat inside a repeat can need twice the time for every character more: one line in somebody
else's file then stalls the program. This test collects every pattern of the package; slow_search builds unlucky
texts from the pattern itself and measures how the time grows with the length.

* What counts is the growth between two sizes, not a time, so a slow computer gives the same answer. Clearly more
  than "twice the text, four times the time" (growth 2) fails the test.
* Patterns with a growth near 2 are printed as a list: file, line, the time at the largest size measured and the
  length for 10 seconds. They matter only on very long texts, so one fails the test only when it needs 10 seconds for
  fewer than 10,000 characters, counted on the computer the limit was set on.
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
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "doppelcode"
sys.path.insert(0, str(ROOT))
from tests import doppel_home  # noqa: E402,F401  (the run's temporary per-user folder)
from tests.slow_search import GROWTH, SEARCHES, TOO_SHORT, measure, slower, ten_seconds_at  # noqa: E402

CALLS = SEARCHES + ("compile", "match", "fullmatch")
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


def collect() -> tuple[list[dict], set[tuple[str, str]]]:
    """(patterns: file, line, pattern, flags, how it is used), and the ones that cannot be read."""
    trees = {p.name: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(PACKAGE.glob("*.py"))
             if p.name != "__main__.py"}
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
        found = measure([[p["pattern"], p["flags"], p["how"]] for p in patterns])
        self.assertEqual(len(found), len(patterns))
        scale = slower()
        ten = {i: ten_seconds_at(got, scale) for i, got in found.items() if got["growth"] > 0}
        lines = {i: f"  doppelcode/{patterns[i]['file']}:{patterns[i]['line']}  {found[i]['how']}  growth "
                    f"{found[i]['growth']:.1f}  {found[i]['seconds'] * 1000:.0f} ms at {found[i]['length']} characters, "
                    f"10 s at about {ten[i]:.0f}  {patterns[i]['pattern'][:60]!a}"
                 for i in sorted(ten, key=ten.get)}
        bad = [line for i, line in lines.items() if found[i]["growth"] > GROWTH]
        short = [line for i, line in lines.items() if line not in bad and ten[i] < TOO_SHORT]
        square = [line for line in lines.values() if line not in bad]
        print("\n".join(["", f"{len(patterns)} patterns; {len(bad)} get out of hand:", *bad,
                         f"{len(square)} need about four times the time for twice the text:", *square]))
        self.assertEqual(len(bad), 0, "\n".join(["patterns that get out of hand:", *bad]))
        self.assertEqual(len(short), 0, "\n".join([f"10 seconds for fewer than {TOO_SHORT} characters:", *short]))


if __name__ == "__main__":
    unittest.main()
