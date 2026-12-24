"""Compiler discovery and system-header identifier harvesting."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from . import lexer, places
from .trust import which as _which      # b13: the search path only, never the current folder

_FALLBACK_COMPILERS = [
    r"C:\msys64\mingw64\bin\gcc.exe",
    r"C:\msys64\ucrt64\bin\gcc.exe",
    r"C:\msys64\clang64\bin\clang.exe",
    r"C:\Program Files\LLVM\bin\clang.exe",
]


def find_compiler(configured: str | None = None) -> str | None:
    if configured:
        return configured if Path(configured).is_file() else None    # b13: an absolute path (trust.py)
    for name in ("gcc", "clang", "cc"):
        found = _which(name)
        if found:
            return found
    for cand in _FALLBACK_COMPILERS:
        if Path(cand).exists():
            return cand
    return None


def find_cxx_compiler(configured: str | None, c_compiler: str | None) -> str | None:
    """g++ / clang++: configured, next to the C compiler, or on PATH."""
    if configured:
        return find_compiler(configured)
    if c_compiler:
        p = Path(c_compiler)
        for name in ("g++", "clang++", "c++"):
            cand = p.with_name(name + p.suffix)
            if cand.exists():
                return str(cand)
    for name in ("g++", "clang++", "c++"):
        found = _which(name)
        if found:
            return found
    return None


def compiler_env(compiler: str) -> dict:
    """Environment with the compiler's own bin dir first (a compiler whose DLLs sit next to it needs this)."""
    env = dict(os.environ)
    bindir = str(Path(compiler).resolve().parent)
    env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    return env


def system_include_dirs(compiler: str, language: str = "c") -> list[Path]:
    """Ask the compiler for its #include <...> search list (language "c" or "c++")."""
    try:
        proc = subprocess.run(
            [compiler, "-x" + language, "-E", "-v", "-"],
            input="", capture_output=True, text=True, timeout=30, env=compiler_env(compiler),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no console flash under pythonw
        )
    except (OSError, subprocess.SubprocessError):
        return []
    dirs: list[Path] = []
    inside = False
    for line in proc.stderr.splitlines():
        if line.startswith("#include <...> search starts here"):
            inside = True
            continue
        if line.startswith("End of search list"):
            break
        if inside:
            p = Path(line.strip().replace(" (framework directory)", ""))
            if p.is_dir():
                dirs.append(p.resolve())
    return dirs


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def harvest(header_names: set[str], include_dirs: list[Path], max_files: int = 2000) -> tuple[set[str], set[str]]:
    """Resolve the given <header> names and collect all identifiers, recursively.

    Returns (identifiers, unresolved header names). A full path that is not one on this computer is not looked up: it
    counts as not found.
    """
    idents: set[str] = set()
    unresolved: set[str] = set()
    seen: set[Path] = set()
    queue: list[tuple[str, Path | None, bool]] = [(h, None, True) for h in sorted(header_names)]

    while queue and len(seen) < max_files:
        name, rel_dir, top = queue.pop()
        candidates = ([rel_dir / name] if rel_dir else []) + [d / name for d in include_dirs]
        if places.replaces_folder(name):                    # a full path: judged before it is looked up
            candidates = [p for c in dict.fromkeys(candidates) if (p := places.on_this_computer(c))]
        elif ".." in name:              # it can leave the header folder; that folder itself can be anywhere
            candidates = [p for c in candidates
                          if (p := places.on_this_computer(c) if places.local_text(str(c)) else c)]
        path = next((c for c in candidates if c.is_file()), None)
        if path is None:
            if top:  # nested misses are usually inside #if branches for other platforms
                unresolved.add(name)
            continue
        path = path.resolve()
        if path in seen:
            continue
        seen.add(path)
        for tok in lexer.tokenize(_read(path)):
            if tok.kind == lexer.IDENT:
                idents.add(tok.text)
            elif tok.kind == lexer.HEADER:
                inner = tok.text[1:-1].strip()
                queue.append((inner, path.parent if tok.text[0] == "\"" else None, False))
    return idents, unresolved
