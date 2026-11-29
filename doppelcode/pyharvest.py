"""Public names of the external Python modules a project imports - read from their source files,
never by importing (running) them, so a third-party package cannot execute code during an export.

harvest({"os", "json", "numpy.linalg"}, project_modules) -> (names, unresolved modules)

Only the public API is collected (module-level names, classes, methods, class attributes, attributes
set on self), not parameters or local variables (keyword arguments to library calls are protected by
the call rule in project.build_mapping): a library's local
named "text" must not stop the project's own "text" from being hidden.
Built-in modules compiled into the interpreter (sys, math, ...) have no source: dir() is used, which
runs no third-party code. Frozen stdlib modules (os, ...) are read from the stdlib folder; extension
modules (.pyd / .so) are not imported, their .pyi stub is read when present.
"""

from __future__ import annotations

import ast

from . import pyparse
import importlib.machinery
import importlib.util
import sys
import sysconfig
from pathlib import Path

_MAX_FILES = 400
_MAX_BYTES = 20_000_000


def _module_files(top: str) -> list[Path]:
    try:
        spec = importlib.util.find_spec(top)            # top-level only: does not import anything
    except (ImportError, ValueError, AttributeError):
        spec = None
    files: list[Path] = []
    if spec is not None and spec.submodule_search_locations:
        for loc in spec.submodule_search_locations:
            for p in sorted(Path(loc).rglob("*.py*")):
                if p.suffix in (".py", ".pyi") and not any("test" in part.lower() for part in p.parts[-3:-1]):
                    files.append(p)
                if len(files) >= _MAX_FILES:
                    return files
        return files
    if spec is not None and spec.origin and spec.origin.endswith((".py", ".pyi")):
        return [Path(spec.origin)]
    if spec is not None and spec.origin and spec.origin.endswith(tuple(importlib.machinery.EXTENSION_SUFFIXES)):
        stub = Path(spec.origin)
        stub = stub.with_name(stub.name.split(".")[0] + ".pyi")
        return [stub] if stub.is_file() else []
    stdlib = Path(sysconfig.get_paths()["stdlib"])           # frozen modules (os, ...) have a source here
    for cand in (stdlib / f"{top}.py", stdlib / top / "__init__.py"):
        if cand.is_file():
            return [cand] if cand.name != "__init__.py" else sorted(cand.parent.rglob("*.py"))[:_MAX_FILES]
    return []


def public_names(src: str) -> set[str]:
    """API names of a module source: not the locals inside its functions."""
    try:
        tree = pyparse.parse(src)
    except (SyntaxError, ValueError):
        return set()
    names: set[str] = set()

    def scope(body: list, in_class: bool) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(node.name)
                for sub in ast.walk(node):         # self.attr = ... inside methods
                    if isinstance(sub, ast.Attribute) and isinstance(sub.ctx, ast.Store):
                        names.add(sub.attr)
            elif isinstance(node, ast.ClassDef):
                names.add(node.name)
                scope(node.body, True)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    for sub in ast.walk(t):
                        if isinstance(sub, ast.Name):
                            names.add(sub.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                scope(getattr(node, "body", []) + getattr(node, "orelse", []) + getattr(node, "finalbody", [])
                      + [h for hnd in getattr(node, "handlers", []) for h in hnd.body], in_class)

    scope(tree.body, False)
    # private library internals (_helper) cannot be what the project calls; dunders stay
    return {n for n in names if not n.startswith("_") or (n.startswith("__") and n.endswith("__"))}


def harvest(modules: set[str], project_modules: set[str]) -> tuple[set[str], set[str]]:
    names: set[str] = set()
    unresolved: set[str] = set()
    for mod in sorted(modules):
        top = mod.split(".")[0]
        if not top or top in project_modules:
            continue
        names.update(mod.split("."))
        if top in sys.builtin_module_names:
            try:
                names.update(dir(__import__(top)))
            except ImportError:
                unresolved.add(top)
            continue
        files = _module_files(top)
        if not files:
            unresolved.add(top)
            continue
        size = 0
        for path in files:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            size += len(data)
            if size > _MAX_BYTES:
                break
            names.update(public_names(data.decode("utf-8", "replace")))
    return names, unresolved
