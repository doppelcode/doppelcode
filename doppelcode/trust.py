"""0.7.0b13: values a project's own .doppel folder supplies that DoppelCode acts on outside the project.

A project folder can come from someone else (a copy, a clone). Tools and flags its config names are run, and a twin
folder its config or vault names is written to, only after the user confirmed them once on this machine with
``doppel trust PROJECT``. Confirmations are kept per user (``~/.doppelcode/trust.json``, or ``DOPPELCODE_HOME``),
keyed by the project's id, never in the project. A changed value needs a new confirmation. A twin folder the user
chose on the command line (``--out``, ``init --twin-root``) and every folder an export wrote count as confirmed.

Programs found by name are looked up on the search path only (never in the current folder).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import places, safewrite
from .config import _user_state_home, project_id, project_id_of_text

TOOL_KEYS = ("compiler", "cxx_compiler", "javac", "csc", "node", "compile_flags", "include_dirs")
PATH_KEYS = ("compiler", "cxx_compiler", "javac", "csc", "node")


def _store_file() -> Path:
    return _user_state_home() / "trust.json"


def _load() -> dict:
    try:
        data = json.loads(_store_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    f = _store_file()
    if not f.parent.exists():
        f.parent.mkdir(parents=True)
        if os.name != "nt":
            os.chmod(f.parent, 0o700)
    safewrite.write_text(f, json.dumps(data, indent=1, sort_keys=True) + "\n", private=True)


def _entry(data: dict, root: Path) -> dict:
    return data.setdefault("projects", {}).setdefault(project_id(root), {})


def known_project(root: str) -> bool:
    """The user exported or confirmed the project with this stored path on this computer. The folder is not looked
    up."""
    return project_id_of_text(root) in _load().get("projects", {})


def _norm(p: Path | str) -> str:
    return os.path.normcase(os.path.realpath(str(p)))


# -- tools ---------------------------------------------------------------------------------------------------------

def tool_values(cfg: dict) -> dict:
    """The tool paths and flags a config sets (empty values are not set)."""
    return {k: cfg[k] for k in TOOL_KEYS if cfg.get(k) not in (None, "", [], {})}


def _hash(values: dict) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode("utf-8")).hexdigest()


def check_tool_paths(values: dict) -> None:
    """A configured tool must be an absolute local path (no relative path, no network path)."""
    from .project import DoppelError
    for k in PATH_KEYS:
        v = values.get(k)
        if v is None:
            continue
        s = str(v)
        if not places.local_name(s):
            raise DoppelError(f'"{k}": {s} in .doppel/config.json must be an absolute path on this computer '
                              "(not a relative or network path)")


def tools_confirmed(root: Path, cfg: dict) -> bool:
    values = tool_values(cfg)
    return not values or _load().get("projects", {}).get(project_id(root), {}).get("tools") == _hash(values)


def require_tools(root: Path, cfg: dict) -> None:
    """Stops before a tool the project config names is run, unless the user confirmed the config's tools here."""
    from .project import DoppelError
    values = tool_values(cfg)
    if not values:
        return
    check_tool_paths(values)
    if not tools_confirmed(root, cfg):
        shown = "\n".join(f"  {k}: {json.dumps(v)}" for k, v in sorted(values.items()))
        raise DoppelError("the project's .doppel/config.json names tools or flags that DoppelCode would run:\n"
                          f"{shown}\nThey are used only after you confirm them once on this computer:\n"
                          f"  doppel trust {places.in_command(root, 'PROJECT')}{places.after_command(root, 'PROJECT')}")


# -- twin folders --------------------------------------------------------------------------------------------------

def twin_confirmed(root: Path, twin: Path) -> bool:
    return _norm(twin) in _load().get("projects", {}).get(project_id(root), {}).get("twins", [])


def remember_twin(root: Path, twin: Path) -> None:
    data = _load()
    entry = _entry(data, root)
    twins = entry.setdefault("twins", [])
    n = _norm(twin)
    if n not in twins:
        twins.append(n)
        _save(data)


# -- doppel trust --------------------------------------------------------------------------------------------------

def confirm(root: Path) -> list[str]:
    """``doppel trust``: confirms the tools and flags the project config names now, and the twin folder the config
    or the vault names now. Returns what was confirmed (for the user to read)."""
    from .config import load_config
    from .project import Project, look_at_state
    root = Path(root).resolve()
    look_at_state(root)
    cfg = load_config(root)
    values = tool_values(cfg)
    check_tool_paths(values)
    done: list[str] = []
    data = _load()
    entry = _entry(data, root)
    if values:
        entry["tools"] = _hash(values)
        done += [f"{k}: {json.dumps(v)}" for k, v in sorted(values.items())]
    else:
        entry.pop("tools", None)
    proj = Project(root)
    for twin in {p for p in (proj.configured_twin(), proj.remembered_twin()) if p is not None}:
        n = _norm(twin)
        if n not in entry.setdefault("twins", []):
            entry["twins"].append(n)
        done.append(f"twin folder: {twin}")
    _save(data)
    return done


# -- programs by name ------------------------------------------------------------------------------------------------

def which(name: str) -> str | None:
    """Like shutil.which, but only the folders of the search path (absolute ones), never the current folder."""
    here = _norm(os.getcwd())
    exts = [""]
    if os.name == "nt":
        pathext = [e.lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        exts = ([""] if Path(name).suffix.lower() in pathext else []) + pathext
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or not os.path.isabs(d) or _norm(d) == here:
            continue
        for e in exts:
            p = os.path.join(d, name + e)
            if os.path.isfile(p) and (os.name == "nt" or os.access(p, os.X_OK)):
                return p
    return None
