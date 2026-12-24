"""Is a file of the project in git's file list? The list is read here, only to look for one name.

The answer is yes, no or None (it cannot be told). No is given only when the whole list was read and is in order, or
when there is no repository or no list yet. Nothing is written.
"""

from __future__ import annotations

import hashlib
import os
import stat
import sys
import unicodedata
from pathlib import Path

from . import places

MAX_LIST, MAX_NAME, MAX_RECORD = 64_000_000, 4096, 4096


def in_git(root: Path, name: str) -> bool | None:
    """Whether git tracks ``name`` (with "/", below ``root``). ``root`` is a resolved folder."""
    root = Path(root)
    try:
        for top in (root, *root.parents):
            store = _store(top)
            if store is None:
                continue
            place = store / "index"
            if places.look(place) == "nothing":
                return False                            # a new repository: nothing was added yet
            data = _read_file(place, MAX_LIST)
            full = "/".join((*root.relative_to(top).parts, name))
            same = os.name == "nt" or sys.platform == "darwin"      # disks where a.py and A.py are one file
            answers = {listed(data, os.fsencode(n), any_case=same) for n in _spellings(full)}
            return True if True in answers else None if None in answers else False
    except (OSError, ValueError):                       # places.NotHere is a ValueError
        return None
    return False


def _spellings(name: str) -> set[str]:
    """macOS keeps letters with accents in two forms, and git's list can hold the other one."""
    if sys.platform != "darwin":
        return {name}
    return {name, unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)}


def _store(top: Path) -> Path | None:
    """The folder with the file list of a repository that starts at ``top``; None: none starts here. Raises
    ValueError when that cannot be told."""
    git = top / ".git"
    kind = places.look(git)
    if kind == "nothing":
        return None
    if kind == "folder":
        there = [places.look(git / part) != "nothing" for part in ("HEAD", "objects", "refs")]
        if not there[0]:
            return None                                 # git goes on with the folder above, too
        if all(there):
            return git
        raise ValueError("a part of the repository is missing")
    if kind == "link":
        raise ValueError("a link")
    text = _read_file(git, MAX_RECORD)                  # a second working folder, a submodule
    start = b"gitdir: "
    where = os.fsdecode(text[len(start):].rstrip(b"\r\n"))
    if not text.startswith(start) or where.startswith("~"):
        raise ValueError("not a record of a repository")
    store = places.recorded(where, base=top)
    if places.look(store / "HEAD") == "nothing":
        raise ValueError("the repository is not there")
    return store


def _read_file(path: Path, limit: int) -> bytes:
    if places.look(path) != "file":
        raise ValueError("not a file")
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
        raise ValueError("not a file that is read here")
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("too large")
    return data


def listed(data: bytes, name: bytes, any_case: bool = False) -> bool | None:
    """Whether the file list ``data`` holds this path. None: it cannot be told. ``any_case``: the disk takes capital
    and small letters for the same, so a path in other letters (a to z) gives no answer."""
    if len(data) > MAX_LIST or data[:4] != b"DIRC" or len(data) < 32:
        return None
    if hashlib.sha256(data[:-32]).digest() == data[-32:]:
        return _walk(data, name, 32, any_case)
    if hashlib.sha1(data[:-20], usedforsecurity=False).digest() == data[-20:]:
        return _walk(data, name, 20, any_case)
    if any(data[-20:]):                                 # damaged
        return None
    answers = {_walk(data, name, n, any_case) for n in (20, 32)} - {None}   # git can leave the check sum out: zeros
    return answers.pop() if len(answers) == 1 else None


def _walk(data: bytes, name: bytes, hash_len: int, any_case: bool) -> bool | None:
    """The entries, then the extensions, exactly to the end of the list."""
    version, count = int.from_bytes(data[4:8], "big"), int.from_bytes(data[8:12], "big")
    end, at, path, found, alike, small = len(data) - hash_len, 12, b"", False, False, name.lower()
    if version not in (2, 3, 4):
        return None
    for _ in range(count):
        start, at = at, at + 40 + hash_len + 2          # times and numbers, the object's name, the flags
        if at > end:
            return None
        flags = int.from_bytes(data[at - 2:at], "big")
        if flags & 0x4000:                              # two more bytes of flags
            if version == 2:
                return None
            at += 2
        if version == 4:                                # the path starts like the one before: how much to take off it
            if at >= end:
                return None
            byte = data[at]
            at, cut = at + 1, byte & 127
            while byte & 128:
                if cut > MAX_NAME or at >= end:
                    return None
                byte = data[at]
                at, cut = at + 1, ((cut + 1) << 7) | (byte & 127)
            if cut > len(path):
                return None
            path = path[:len(path) - cut]
        else:
            path = b""
        stop = data.find(b"\0", at, min(end, at + MAX_NAME + 1))
        if stop < 0:
            return None
        path += data[at:stop]
        if not path or len(path) > MAX_NAME or min(len(path), 0xFFF) != flags & 0xFFF:
            return None
        at = stop + 1 if version == 4 else start + ((stop - start + 8) & ~7)
        found = found or path == name
        if path.endswith(b"/") and name.startswith(path):
            return None                                 # a folder stands for its files
        if any_case and not alike:
            low = path.lower()
            alike = low == small or (low.endswith(b"/") and small.startswith(low))
    while at < end:
        mark, size = data[at:at + 4], int.from_bytes(data[at + 4:at + 8], "big")
        if not mark[:1].isupper() and mark != b"sdir":
            return None                                 # "link": the list is split. Others: git refuses them too
        at += 8 + size
    if at != end or (alike and not found):
        return None
    return found
