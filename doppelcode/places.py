"""The rules about a folder name that stands in a file: a setting, a record, a set of projects.

The name is compared as text first (``local_text``), then each part is looked at from the start (``recorded``). On
Windows a link on the way is read and its text compared by the same rule; it is not followed before that. What does
not fit the rules is refused (``NotHere``). This module imports nothing from the package.
"""

from __future__ import annotations

import os
import re
import stat
import unicodedata
from pathlib import Path

WINDOWS = os.name == "nt"
MAX_LINKS = 40
STATE_FOLDERS = (".doppel", ".cobf", ".doppel.bak")
LEAVE_OUT_LINKS_OUTSIDE = True      # the switch in _link_in_project
LINK_AWAY = "a link to a place that is not on this computer, or that cannot be told: not followed, not exported"
LINK_OUTSIDE = "a link to a place outside the project, or that cannot be told: not followed, not exported"
LINK_NOWHERE = "a link that Windows cannot follow: not opened"
LINK_TO_NOTHING = "a link to nothing: not followed"
LINKS = (LINK_AWAY, LINK_OUTSIDE, LINK_NOWHERE, LINK_TO_NOTHING)
_LINK_BIT = 0x20000000              # in a reparse tag: the entry stands for another place
_NOT_FOR_WINDOWS = 0xA000001D       # the tag of a link another system on this computer made: Windows never follows it
_VOLUME = "\\\\?\\volume{"          # a disk of this computer that has no letter
_CLOSED = (5, 32, 1920, 1921)       # Windows: access denied, in use, not to be opened, a link that cannot be read


def without_breaks(text: object) -> str:
    """The first half of ``one_line``, for a file that keeps a byte that is not UTF-8. Not for printing."""
    return "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in str(text))


def one_line(text: object) -> str:
    """A message with a name from a project in it, as one line that can be printed: a control character or a line
    separator becomes a blank, so a name cannot add a line, and half of a character pair becomes ``\\udc80``."""
    return without_breaks(text).encode("utf-8", "backslashreplace").decode("utf-8")


# the signs that a printed command may hold
_PLAIN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/:" + "\\" * (os.name == "nt"))


def plain_word(text) -> str | None:
    """``text`` as one word of a command for copying, in double quotes when it has a blank. None when it is not plain:
    then no command is printed with it."""
    text = str(text)
    if not text or text.startswith("-") or text.endswith("\\") or not _PLAIN.issuperset(text.replace(" ", "")):
        return None
    return f'"{text}"' if " " in text else text


def in_command(path, word: str) -> str:
    """A path for a printed command, or ``word`` in its place (``plain_word``); always in double quotes."""
    return f'"{path if plain_word(path) else word}"'


def after_command(path, word: str, what: str = "your project", dot: bool = True) -> str:
    """The lines after a command that holds ``word`` (``in_command``): the path it stands for, and how to write the
    command without that path; "" when the path itself stands there. ``dot``: the command takes a dot for it."""
    if plain_word(path):
        return ""
    way = f", or stand in the project folder and write a dot (.) in place of {word}" if dot else ""
    return (f"\n  {word} stands for the path of {what}: {one_line(path)}"
            f"\n  Do not copy this path into the command. Write the folder as in your own command{way}.")


class NotHere(ValueError):
    """The name is not one of a place on this computer, or that cannot be told."""


class LeadsNowhere(NotHere):
    """A link Windows cannot follow. No setting or record can use it; among files it counts as a link to nothing."""


def local_text(text: str, windows: bool = WINDOWS) -> bool:
    """An absolute name on this computer, by its text alone. Windows: a drive letter, a colon and a slash."""
    if "\0" in text:
        return False
    if not windows:
        return text.startswith("/") and not text.startswith("//")
    return re.match(r"[A-Za-z]:\\", text.replace("/", "\\")) is not None


def local_name(text: str) -> bool:
    """``local_text`` for a name that can start with "~". The user's own home folder is fine wherever it is."""
    return text == "~" or text.startswith(("~/", "~\\")) or local_text(os.path.expanduser(text))


def recorded(text: str, base: Path | None = None) -> Path:
    """The folder or file a stored name means. ``base``: where a relative name starts (without it, a relative name is
    refused). Raises NotHere. The caller uses the answer, not the text again: the answer is what was judged."""
    if not isinstance(text, str) or not text or "\0" in text:
        raise NotHere("not a name")
    if base is not None and not _starts_at_a_root(text):
        path = Path(os.path.normpath(os.path.join(base, text)))
    elif local_name(text):
        path = Path(os.path.expanduser(text))
    else:
        raise NotHere("not an absolute name on this computer")
    if WINDOWS:
        path = Path(os.path.normpath(path))                 # ".." goes first, as Windows reads it: see _walk
        _walk(path)
    return path


def replaces_folder(name: str) -> bool:
    """Joined to a folder, the name does not start there: it begins with a slash of any kind, or holds a colon (a
    drive). One rule for the header names in source files, on every system; ".." is not judged here."""
    return name.startswith(("/", "\\")) or ":" in name


def on_this_computer(path: Path) -> Path | None:
    """An absolute name: judged by its text first, then on Windows by the links on the way. The name to use, or None."""
    if not local_text(str(path)):
        return None
    try:
        if WINDOWS:
            path = Path(os.path.normpath(path))
            _walk(path)
    except NotHere:
        return None
    return path


def _starts_at_a_root(text: str) -> bool:
    return bool(os.path.splitdrive(text)[0]) or text[:1] in ("/", "\\") or text.startswith("~")


def in_state_folder(rel: str) -> bool:
    """A file of the project (its name with "/") that is a state folder or lies in one, at any depth, also when it is
    written with capital letters, on every system."""
    return any(part.lower() in STATE_FOLDERS for part in rel.split("/"))


def state_folder(root: Path) -> None:
    """The state folders of the (resolved) project ``root`` are no links and hold none, at any depth. Raises NotHere,
    with a text for the user."""
    for name in STATE_FOLDERS:
        top = Path(root) / name
        try:
            kind = look(top)
        except NotHere as e:
            raise NotHere(f"{name} in the project folder cannot be looked at: another program uses it, or you have no "
                          "right to read it") from e
        todo = [(top, name, kind)]
        while todo:
            place, shown, kind = todo.pop()
            if kind == "link":
                raise NotHere(f"{shown} is a link, and DoppelCode uses no links in this folder. Delete the link; if "
                              "you made it yourself, put the folder or the file itself there")
            if kind == "folder":
                todo += [(place / entry, f"{shown}/{entry}", kind_of(st)) for entry, st in entries(place)]


def project_files(root: Path, twin: Path | None = None,
                  walk_outside: bool = False) -> tuple[list[Path], dict[Path, str]]:
    """Every file below the (resolved) project folder, in no order, and the links that are left out, each with the
    reason. A link is judged before anything behind it is looked at. The twin's links are judged with it too.

    What a link inside the project gives is what ``Path.rglob`` gave: a link to a file is a file of the project; a
    Windows folder link (a junction) is walked; a symbolic link to a folder is not. A folder link back to a folder on
    the way is not walked again: its files are there already. ``twin`` is passed over. ``walk_outside``: links to
    other places on this computer too, to find every link behind them that leads away from it (for the twin)."""
    files: list[Path] = []
    left: dict[Path, str] = {}
    # a folder as it is named, the place it stands for, and the places on the way to it
    todo = [(root, root, (os.path.normcase(root),))]
    while todo:
        folder, place, way = todo.pop()
        for name, st in entries(folder):
            path, behind = folder / name, place / name
            if path == twin:
                continue
            if kind_of(st) == "link":
                behind, why = _link_in_project(behind, root, walk_outside)  # starts at the place its folder stands for
                if why:
                    left[path] = why
                    continue
                if behind is None:                              # to nothing
                    continue
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                    if os.path.isfile(path):
                        files.append(path)
                    continue
            if stat.S_ISDIR(st.st_mode):
                here = os.path.normcase(behind)
                if here not in way:
                    todo.append((path, behind, (*way, here)))
            elif stat.S_ISREG(st.st_mode):
                files.append(path)
    return files, left


def _link_in_project(link: Path, root: Path, walk_outside: bool = False) -> tuple[Path | None, str]:
    """The place a link among the project's files leads to (None: to nothing), and why it is left out ("": it is not).
    Outside Windows a name does not tell whether the place is on this computer: there no link is left out for that."""
    why = ""
    try:
        start = link_start(link) if WINDOWS else None
        place = _walk(start) if start is not None else link if WINDOWS else Path(os.path.realpath(link))
    except LeadsNowhere:
        start, place, why = None, None, LINK_NOWHERE
    except NotHere:
        return None, LINK_AWAY
    # Links to places on this computer but outside the project: this is the only place that decides about them.
    # With the switch on they are left out and named, and import writes nothing through them. With the switch off they
    # are followed. A link to nothing brings nothing in, so it is no failure, but import writes nothing through it
    # either: nobody knows where a new file would go. What cannot be told counts as outside.
    if LEAVE_OUT_LINKS_OUTSIDE and not walk_outside and not why:
        if WINDOWS and start is None:                           # a mounted disk
            return None, LINK_OUTSIDE
        if (place is None or not WINDOWS) and _to_nothing(link):
            return None, LINK_TO_NOTHING
        if place is None or not _below(place, root):
            return None, LINK_OUTSIDE
    return place, why


def _to_nothing(link: Path) -> bool:
    """True only when the system says that there is no such file or folder. ``link`` is judged already."""
    try:
        os.stat(link)
    except (FileNotFoundError, NotADirectoryError) as e:
        return getattr(e, "winerror", None) in (None, 2, 3)     # others: a disk or a computer that does not answer
    except OSError:
        pass
    return False


def outside_file(link: Path) -> str:
    """What a link that got LINK_OUTSIDE leads to: "file", "program" (a file the system may start), or "": a folder, a
    disk, something else, or it cannot be told. The file is not opened. On Windows each step is judged once more before
    the system follows the link."""
    try:
        link = Path(os.path.realpath(link.parent)) / link.name      # its folder is in the project, and judged
        if WINDOWS:
            start = link_start(link)
            if start is None or _walk(start) is None:
                return ""
        st = os.stat(link)
    except (NotHere, OSError):
        return ""
    if not stat.S_ISREG(st.st_mode):
        return ""
    return "program" if st.st_mode & 0o111 else "file"


def _below(place: Path, root: Path) -> bool:
    """Compared by the real names: a drive made for a folder and a short name count as what they stand for. ``place``
    is judged already."""
    place, root = (Path(os.path.normcase(os.path.realpath(p))) for p in (place, root))
    return place == root or root in place.parents


def left_out(root: Path, rel: str, known: dict[str, tuple[Path | None, str]]) -> str:
    """Why a file of the project that is known by its name (from the vault, from the twin) is not opened; "": it is.
    Each part of the name is judged from the project folder on, like an entry of a scan. ``known`` keeps the answers:
    what each part stands for (None: nothing is there), and why it is not followed."""
    text = rel.replace("\\", "/") if WINDOWS else rel
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if text.startswith("/") or ".." in parts or (WINDOWS and ":" in text):
        return "its name leaves the project"
    place: Path | None = root
    named = ""
    for part in parts:
        named += "/" + part
        if named not in known:
            known[named] = _part(place / part, root)
        place, why = known[named]
        if why or place is None:
            return why
    return ""


def _part(entry: Path, root: Path) -> tuple[Path | None, str]:
    try:
        kind = look(entry)
    except NotHere:
        return None, "it cannot be looked at"
    if kind == "link":
        return _link_in_project(entry, root)
    return (None if kind == "nothing" else entry), ""


def below(folder: Path) -> list[tuple[Path, str]]:
    """Every entry below ``folder`` with its kind, sorted. A link is one of them, and nothing looks behind it: the same
    on every Python version, also for a link to nothing."""
    found, todo = [], [folder]
    while todo:
        here = todo.pop()
        for name, st in entries(here):
            kind = kind_of(st)
            found.append((here / name, kind))
            if kind == "folder":
                todo.append(here / name)
    return sorted(found)


def entries(folder: Path) -> list[tuple[str, os.stat_result]]:
    """The names in the folder, each with the entry's own data (``kind_of`` says what it is). Empty when it cannot be
    listed: the command that needs it says so."""
    found: list[tuple[str, os.stat_result]] = []
    try:
        with os.scandir(folder) as names:
            for e in names:
                try:
                    found.append((e.name, e.stat(follow_symlinks=False)))
                except OSError:                         # gone meanwhile: a temporary file of another command
                    continue
    except OSError:
        pass
    return found


def _walk(path: Path) -> Path | None:
    """Looks at each part of an absolute Windows path, links included, and stops at the first that is not there
    (None). Else the place with the links replaced. No ".." in it: Windows takes it out of the text before it follows a
    link, so ``path`` and what a link says come here without it (``normpath``)."""
    here, todo, links = Path(path.anchor), list(reversed(path.parts[1:])), 0
    while todo:
        here = here / todo.pop()
        kind = look(here)
        if kind == "nothing":
            return None
        if kind != "link":
            continue
        links += 1
        if links > MAX_LINKS:
            raise NotHere("too many links")
        start = link_start(here)
        if start is not None:
            here = Path(start.anchor)
            todo += reversed(start.parts[1:])
    return here


def link_start(link: Path) -> Path | None:
    """Where the link leads, one step, by its text. None: to a disk without a letter, so nothing to compare."""
    try:
        nowhere = _reparse_tag(os.lstat(link)) == _NOT_FOR_WINDOWS
    except OSError as e:
        raise NotHere("a link that cannot be looked at") from e
    if nowhere:
        raise LeadsNowhere("a link that Windows cannot follow")
    says = _link_text(link).replace("/", "\\")
    if says.lower().startswith(_VOLUME):
        return None
    if says.startswith("\\\\?\\"):
        says = says[4:]
        if not local_text(says, windows=True):
            raise NotHere("a link to another place")
    if local_text(says, windows=True):
        return Path(os.path.normpath(says))
    if not says or says.startswith("\\\\") or any(c in says for c in ":?\0"):
        raise NotHere("a link to another place")
    return Path(os.path.normpath(os.path.join(link.parent, says)))      # below its folder, or from the drive's start


def look(path: Path) -> str:
    """"nothing", "folder", "link" or "file"; the entry itself, never where it leads."""
    try:
        st = os.lstat(path)
    except OSError as e:
        number = getattr(e, "winerror", None)               # None: another system
        if number in _CLOSED or (number is None and isinstance(e, PermissionError)):
            raise NotHere("a part of the name cannot be looked at") from e
        return "nothing"
    return kind_of(st)


def _reparse_tag(st: os.stat_result) -> int:
    """The number Windows gives to the kind of a link; 0: none, or another system."""
    return getattr(st, "st_reparse_tag", 0)


def kind_of(st: os.stat_result) -> str:
    tag = _reparse_tag(st)
    if stat.S_ISLNK(st.st_mode) or tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003) or tag & _LINK_BIT:
        return "link"
    return "folder" if stat.S_ISDIR(st.st_mode) else "file"


def _link_text(link: Path) -> str:
    try:
        return os.readlink(link)
    except (OSError, ValueError) as e:                  # also a kind of link that Windows cannot read
        raise NotHere("a link that cannot be read") from e
