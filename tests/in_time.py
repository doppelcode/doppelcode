"""Runs one function, or one whole command, of the package in a child process with a time limit.

A text that makes a search run for hours must fail a test, not hang the test run: a regular expression cannot be
stopped from inside Python. ``call`` and ``command`` return None when the child did not end in time.
The limits are wide on purpose: such a search either ends in milliseconds or not at all, so a slow computer changes
nothing.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALL_LIMIT = 20         # seconds, the start of Python included
COMMAND_LIMIT = 40


def _run(args: list[str], text: str, limit: float) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run([sys.executable, *args], input=text.encode("utf-8"), capture_output=True, cwd=ROOT,
                              timeout=limit)
    except subprocess.TimeoutExpired:           # subprocess.run has ended the child
        return None


def call(module: str, function: str, *args, limit: float = CALL_LIMIT):
    """[result] of doppelcode.<module>.<function>(*args), as JSON has it; None when it did not end in time."""
    p = _run([str(Path(__file__).resolve())], json.dumps([module, function, args]), limit)
    if p is None:
        return None
    if p.returncode != 0:
        raise AssertionError(p.stderr.decode("utf-8", errors="replace"))
    return json.loads(p.stdout)


def command(*args, limit: float = COMMAND_LIMIT) -> tuple[int, str] | None:
    """(exit code, output) of the command line; None when it did not end in time."""
    p = _run(["-m", "doppelcode", *map(str, args)], "", limit)
    return None if p is None else (p.returncode, (p.stdout + p.stderr).decode("utf-8", errors="replace"))


def _child() -> None:
    sys.path.insert(0, str(ROOT))
    module, function, args = json.loads(sys.stdin.buffer.read())
    found = importlib.import_module("doppelcode." + module)
    for name in function.split("."):            # also a method of a compiled pattern: "_WORD_RE.findall"
        found = getattr(found, name)
    print(json.dumps([found(*args)], default=vars))


if __name__ == "__main__":
    _child()
