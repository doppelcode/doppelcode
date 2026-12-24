"""Shows which folder names the package looks up on the disk.

Inside ``watch(name)`` every way to the disk is replaced: a path that holds ``name`` is written down and stops the
test, it never reaches the system; every other path goes on as always. No program is started either.
``checked_name()`` first tries every way with a folder of its own, so that a new Python version that takes another way
is noticed there; only then it gives out the name the tests use.
"""

from __future__ import annotations

import contextlib
import glob
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

NAME = "example-host"
_OS = ("stat", "lstat", "open", "scandir", "listdir", "mkdir", "makedirs", "readlink", "replace", "rename", "remove",
       "unlink", "rmdir", "utime", "chmod", "access", "walk", "chdir", "link", "symlink", "startfile")
_PATH = ("realpath", "exists", "lexists", "isfile", "isdir", "islink", "ismount", "isjunction", "samefile", "getsize",
         "getmtime")
_checked = False


class LookedUp(BaseException):
    """Not an Exception, so that no handler of the package hides it."""


class Said(io.TextIOWrapper):
    """Takes what a command prints. Like the real output it has a ``buffer``: some commands write bytes there."""

    def __init__(self):
        super().__init__(io.BytesIO(), encoding="utf-8", errors="backslashreplace", newline="", write_through=True)

    def getvalue(self) -> str:
        self.flush()
        return self.buffer.getvalue().decode("utf-8")


def _text(value) -> str:
    try:
        value = os.fspath(value)
    except TypeError:
        return ""                                   # a file number, a flag
    return (os.fsdecode(value)).replace("\\", "/").lower()


@contextlib.contextmanager
def watch(name: str):
    """Yields the list of the calls that were stopped, "function: path"."""
    seen: list[str] = []
    want = name.replace("\\", "/").lower()

    def guarded(label: str, real):
        def call(*args, **kwargs):
            for value in (*args, *kwargs.values()):
                if want in _text(value):
                    seen.append(f"{label}: {value}")
                    raise LookedUp(seen[-1])
            return real(*args, **kwargs)
        return call

    def no_program(*args, **_kwargs):
        raise FileNotFoundError("no program is started in this test")

    places = [(os, n) for n in _OS] + [(os.path, n) for n in _PATH] + [
        (io, "open"), (shutil, "copy2"), (shutil, "copyfile"), (shutil, "copytree"), (shutil, "rmtree"),
        (glob, "glob"), (glob, "iglob")]
    globber = getattr(glob, "_StringGlobber", None)     # newer versions keep the functions here for Path.rglob
    places += [(globber, n) for n in ("lexists", "scandir", "stat") if globber is not None and hasattr(globber, n)]
    with contextlib.ExitStack() as stack:
        for owner, n in places:
            if hasattr(owner, n):
                new = guarded(n, getattr(owner, n))
                stack.enter_context(mock.patch.object(owner, n, staticmethod(new) if owner is globber else new))
        stack.enter_context(mock.patch("builtins.open", guarded("open", open)))
        stack.enter_context(mock.patch.object(subprocess, "run", no_program))
        stack.enter_context(mock.patch.object(subprocess, "Popen", no_program))
        yield seen


def _ways(folder: Path) -> dict:
    """Every way the package takes to a file or a folder."""
    file = folder / "file.txt"
    return {
        "resolve": folder.resolve, "exists": folder.exists, "is_dir": folder.is_dir, "is_file": file.is_file,
        "is_symlink": file.is_symlink, "stat": file.stat, "lstat": file.lstat, "iterdir": lambda: list(folder.iterdir()),
        "rglob": lambda: list(folder.rglob("*")), "glob": lambda: list(folder.glob("*")),
        "read_text": file.read_text, "read_bytes": file.read_bytes, "write_text": lambda: file.write_text("x"),
        "write_bytes": lambda: file.write_bytes(b"x"), "path open": lambda: file.open("rb"),
        "mkdir": lambda: (folder / "new").mkdir(), "mkdir parents": lambda: (folder / "n" / "m").mkdir(parents=True),
        "unlink": file.unlink, "path replace": lambda: file.replace(folder / "other.txt"),
        "touch": lambda: (folder / "new.txt").touch(), "open": lambda: open(file, "rb"),
        "realpath": lambda: os.path.realpath(folder), "isfile": lambda: os.path.isfile(file),
        "isdir": lambda: os.path.isdir(folder), "lexists": lambda: os.path.lexists(file),
        "samefile": lambda: os.path.samefile(file, file), "walk": lambda: list(os.walk(folder)),
        "scandir": lambda: list(os.scandir(folder)), "listdir": lambda: os.listdir(folder),
        "copy2": lambda: shutil.copy2(file, folder / "copy.txt"), "rmtree": lambda: shutil.rmtree(folder),
    }


def missed_ways() -> list[str]:
    """The ways that reach the disk although they are watched; tried with a folder made here."""
    made = Path(tempfile.mkdtemp(prefix="doppel_looked_")).resolve()
    try:
        folder = made / "watched-folder"
        folder.mkdir()
        (folder / "file.txt").write_text("x", encoding="utf-8")
        missed = []
        for label, way in _ways(folder).items():
            with watch("watched-folder"):
                try:
                    way()
                except LookedUp:
                    continue
            missed.append(label)
        return missed
    finally:
        shutil.rmtree(made, ignore_errors=True)


def checked_name() -> str:
    """The name for the tests, once every way is known to be watched here."""
    global _checked
    if not _checked:
        missed = missed_ways()
        if missed:
            raise AssertionError(f"not watched on this Python: {', '.join(missed)}")
        _checked = True
    return NAME


def other_places(rest: str) -> list[str]:
    """Folder names with the checked name in them, in the spellings a file can hold on this system."""
    texts = [f"//{checked_name()}/share/{rest}"]
    if os.name == "nt":
        texts += [f"{lead}{NAME}\\share\\{rest}" for lead in ("\\\\", "\\/", "/\\")]
    return texts
