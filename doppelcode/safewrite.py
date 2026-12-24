"""Writing a file in one step: the content goes to a temporary file, which then takes the file's place.

The temporary file has a name of this write's own (two commands at once never share one), and on Windows the rename
is tried again for a short time while another process (a virus scanner, the indexer, another command) holds the file
open. When the write fails, the temporary file is removed and the old file stays as it was."""

from __future__ import annotations

import errno
import os
import secrets
import stat
import time
from pathlib import Path

TRIES = 40
WAIT = 0.025                                   # seconds between two tries: about one second in all


def _put(tmp: Path, path: Path, write) -> None:
    """``write`` fills the temporary file; then it takes the place of ``path``."""
    try:
        write(tmp)
        for attempt in range(TRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if os.name != "nt" or attempt == TRIES - 1:
                    raise
                time.sleep(WAIT)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def write_text(path: Path, text: str, private: bool = False) -> None:
    """``private``: only the user can read the file (Linux and macOS)."""
    path = Path(path)

    def write(tmp: Path) -> None:
        tmp.write_text(text, encoding="utf-8")
        if private and os.name != "nt":
            os.chmod(tmp, 0o600)
    _put(path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"), path, write)


def write_new(path: Path, data: bytes) -> None:
    """``data`` as a new file at ``path``. A file that is there is replaced, never written into: when it is a link, the
    file it leads to keeps its content. A write-protected file is refused, as when it is written into."""
    path = Path(path)
    mode = None
    if path.exists():
        if not os.access(path, os.W_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        mode = stat.S_IMODE(os.stat(path).st_mode)

    def write(tmp: Path) -> None:
        with open(tmp, "xb") as f:                          # never a file or a link that is there already
            f.write(data)
        if mode is not None and os.name != "nt":
            os.chmod(tmp, mode)                             # a script stays executable
    # a short name: a long one next to a file with a long name would not fit
    _put(path.with_name(f"{secrets.token_hex(4)}.tmp"), path, write)
