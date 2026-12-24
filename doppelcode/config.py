"""Per-project configuration (``<project>/.doppel/config.json``)."""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from . import safewrite

STATE_DIR = ".doppel"
LEGACY_STATE_DIR = ".cobf"         # cobf <= 0.7.0b2: still read; rename it to .doppel


def state_dir_name(root: Path) -> str:
    """.doppel, or the old .cobf folder of a project made with cobf (until it is renamed). With both (a copy that
    brought a .cobf folder next to a new .doppel, 0.7.0b9): the one with the vault; .doppel when both have one."""
    new, old = root / STATE_DIR, root / LEGACY_STATE_DIR
    if old.is_dir() and (not new.exists() or (not (new / "vault.json").is_file() and (old / "vault.json").is_file())):
        return LEGACY_STATE_DIR
    return STATE_DIR


def both_state_dirs(root: Path) -> bool:
    return (root / STATE_DIR).is_dir() and (root / LEGACY_STATE_DIR).is_dir()

DEFAULT_CONFIG: dict = {
    "twin_dir": None,                 # default: <parent>/twin_<hash6> (obf_<hash6> before 0.7.0b9)
    "twin_root": None,                # 0.7.0b11: a neutral folder for new twins: <twin_root>/twin_<hash6> (the agent
                                      # sees the twin's path; next to the project it shows the parent folders' names)
    "c_extensions": [".c", ".h"],
    # build templates (*.cmake.in, *.h.in, *.pc.in) and packaging files (pyproject.toml, setup.cfg,
    # MANIFEST.in, requirements*.txt) are text: the twin needs them to build with the project's own tools
    "text_extensions": [".txt", ".md", ".mk", ".cmake", ".json", ".yml", ".yaml", ".ld", ".cfg", ".ini", ".in", ".am", ".ac", ".inc",
                        ".rc", ".def", ".pl", ".pm", ".sh", ".bash", ".bat", ".cmd", ".ps1", ".awk",
                        ".toml"],
    "text_filenames": ["Makefile", "makefile", "GNUmakefile", "CMakeLists.txt", "MANIFEST.in", "setup.cfg",
                       "Makefile.inc"],
    "ignore": [".git", ".svn", ".hg", ".doppel", ".cobf", ".vscode", ".vs", ".idea", ".claude", ".settings", ".metadata",
               "build", "*.o", "*.obj", "*.exe", "*.a", "*.lib", "*.so", "*.dll", "*.elf", "*.bin", "*.hex",
               "*.map", "*.suo", "*.user", "*.sdf", "*.ipch", "*.code-workspace", "c_cpp_properties.json",
               # 0.7.0b10: project files of some IDEs (toolchain names, absolute paths, workspace names) and
               # backup copies of sources (often older, more revealing)
               ".project", ".cproject", ".xxproject", "*.c_", "*.h_", "*.bak", "*.orig", "*~"],
    "exclude": [],                    # third-party: copied verbatim, its identifiers are kept
    "keep_build_dirs": [],            # 0.7.0b14: folders kept although they hold build output (objects, linked
                                      # programs); without this such a folder is left out with all its files
    "copy_verbatim": [],              # other files to copy unchanged (default: not copied)
    "keep": [],                       # identifiers never renamed
    "compiler_names": [],             # 0.7.0b14: types and keywords the compiler itself provides, never renamed
                                      # (doppel compiler-names add)
    "keep_prefixes": [],
    "keep_regex": [],
    "force_rename": [],               # renamed even if they look external
    "build_names": "rename",          # "keep" | "rename": build-file names made of project name parts
                                      # (default "rename" since 0.7.0b10; it renames the build's own targets and
                                      # options, so configure flags use the twin's names)
    "rename_words": [],               # extra words renamed everywhere (e.g. binary names in Makefile)
    "keep_short": 2,                  # identifiers with len <= this are kept
    "naming": "kind",                 # "kind" (fn_0001, v_0001, T_0001, M_0001) or "opaque" (id_0001)
    "comments": "hide",               # "keep" | "scrub" (names only) | "hide" (whole comment -> // cmt_0001)
                                      # (default "hide" since 0.7.0b10)
    "data_files": "none",             # "none" | "build": copy the text files build files name (build inputs)
                                      # | "copy": also the data files the code names, renamed
    "strings": "scrub",               # "keep" | "scrub" (names only) | "hide" (literal -> "str_0001 %d\n");
                                      # default "hide" when functions are withheld or secrets are marked
    "hide_output_strings": False,     # hide string literals passed to output-only calls (printf, puts,
                                      # print, logging) even with strings scrub / keep; a config without the key
                                      # keeps the old behavior; init writes true
    "output_functions": [],           # the project's own output-only calls (log macros: LOG_INFO)
    "rename_files": True,             # not set: false when the project has a CMake build (or a build file
                                      # that computes file paths), so the twin builds with it
    "keep_test_names": True,          # pytest projects: test_* / Test* / pytest_* names and pytest's fixture
                                      # names stay (pytest finds them by name; the test names are visible)
    "rename_dirs": False,
    "compiler": None,                 # default: auto-detect gcc/clang
    "include_dirs": [],               # extra system include dirs to harvest
    "cxx_compiler": None,             # g++ / clang++ for C++ (default: next to the C compiler)
    "javac": None,                    # Java compiler (default: PATH, JAVA_HOME, ~/.jdks, an IDE's JDK)
    "csc": None,                      # C# compiler (default: the IDE build tools, .NET SDK, .NET Framework)
    "node": None,                     # Node.js for the JS / TS syntax check (default: PATH, then the editor's bundled runtime)
    "compile_flags": [],              # extra flags for the compile check; [] = the compiler's default
                                      # C dialect, like a plain "cc main.c" build (e.g. M_PI is defined)
    "sensitive_terms": [],            # substrings that must not appear in the twin (leak check)
    "accept_file_names": False,       # 0.7.0b10: true = the file and folder names the twin keeps (rename_files /
                                      # rename_dirs off, e.g. for a CMake build) are accepted: check reports them
                                      # in one hint line instead of failing
    "leak_allow": [],                 # words the owner accepts in the twin (the public project name, ...):
                                      # not reported by check; secret values and absolute paths always are
    "secret_symbols": [],             # secret constants: every number assigned to these names (original names)
    "secret_values": [],              # secret constants: every occurrence of these literals ("0.97", "145")
    "secret_files": [],               # every `secrets suggest` candidate in these files / folders is secret
    "secret_functions": [],           # ... and in these functions ("src/f.c::func", "m.py::Class" = all methods)
    "core_functions": [],             # bodies withheld from the AI: "file.py::Class.method", "src/f.c::func"
    "core_modules": [],               # every function body of these files / folders is withheld ("dsp/")
    "withheld_purpose": {},           # optional, "file.py::func" -> one line written by the owner, listed in
                                      # the twin's AGENTS.md so the AI picks the right withheld function
    "exposure_budget": {},            # folder -> max share of its function bodies ever exported, {"dsp/": 0.3}
    "twin_ignore": [".git", ".claude", ".vscode", ".idea", "build", "__pycache__", "*.pyc"],
}


PROTECTION_KEYS = ("core_functions", "core_modules", "secret_symbols", "secret_values", "secret_files",
                   "secret_functions")


def user_config(root: Path) -> dict:
    """Only what <project>/.doppel/config.json sets (no defaults)."""
    path = root / state_dir_name(root) / "config.json"
    if not path.exists():
        return {}
    user = json.loads(path.read_text(encoding="utf-8"))
    unknown = set(user) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"{path}: unknown config keys {sorted(unknown)}")
    return user


NULL_TEXTS = ("", "null", "none")


def load_config(root: Path) -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    user = user_config(root)
    cfg.update(user)
    # b12: twin_dir / twin_root win over the folder an earlier export used, so a hand-edited "null" (text, in
    # quotes) would be a folder named null inside the project. Empty or null-like text means "not set"
    cfg["config_notes"] = []
    for key in ("twin_dir", "twin_root"):
        v = cfg.get(key)
        if isinstance(v, str) and v.strip().lower() in NULL_TEXTS:
            if v.strip():
                cfg["config_notes"].append(f'{key} is the text "{v}" in .doppel/config.json: treated as not set '
                                           f'(write {key}: null without quotes, or a folder path)')
            cfg[key] = None
        elif v is not None and not isinstance(v, str):
            raise ValueError(f"{root / state_dir_name(root) / 'config.json'}: {key} must be a folder path or null, "
                             f"not {json.dumps(v)}")
    # Withheld functions / secret constants: user-facing strings would still tell the purpose and the
    # features (a banner such as "PRECISE REAL-TIME TIDE LEVEL MONITOR"), so strings are hidden
    # unless the project sets "strings" itself.
    if "strings" not in user and any(cfg[k] for k in PROTECTION_KEYS):
        cfg["strings"] = "hide"
        cfg["strings_by_default"] = True
    return cfg


# what 0.7.0b10 added to the default "ignore": check hints when a project's own list misses them
IGNORE_B10 = (".project", ".cproject", ".xxproject", "*.c_", "*.h_", "*.bak", "*.orig", "*~")

# decided from the project when the config does not set them (see Project._auto_config)
AUTO_KEYS = ("rename_files", "keep_test_names")


STATE_IGNORE = ("# DoppelCode: the vault, the leaks list and the other state files hold the project's real names.\n"
                "# Keep them out of version control; the config may be shared.\n*\n!.gitignore\n!config.json\n")


def ensure_state_ignore(state_dir: Path) -> None:
    """An ignore file in the state folder, written once (never changed after that), so a commit
    of the project does not take the vault or the leaks list with it. A failure never stops the caller."""
    f = Path(state_dir) / ".gitignore"
    if f.exists() or not Path(state_dir).is_dir():
        return
    try:
        f.write_text(STATE_IGNORE, encoding="utf-8")
    except OSError:
        pass


# config keys whose values are private words
PRIVATE_LIST_KEYS = ("sensitive_terms", "secret_values", "secret_symbols", "withheld_purpose")


def tracked_private_keys(root: Path) -> list[str] | None:
    """The private lists (PRIVATE_LIST_KEYS, not empty) of a .doppel/config.json that git tracks; [] when there are
    none, the file is not tracked or there is no repository; None when git's list gives no answer."""
    from . import tracked
    f = Path(root) / STATE_DIR / "config.json"
    if not f.is_file():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    keys = [k for k in PRIVATE_LIST_KEYS if isinstance(data, dict) and data.get(k)]
    if not keys:
        return []
    answer = tracked.in_git(Path(root), f"{STATE_DIR}/config.json")
    return None if answer is None else keys if answer else []


def write_default_config(root: Path, sensitive_terms: list[str] | None = None) -> Path:
    """Writes the defaults when there is no config yet; ``sensitive_terms`` prefills that key (init: the OS user
    name and git user.name)."""
    path = root / state_dir_name(root) / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    ensure_state_ignore(path.parent)
    if not path.exists():
        data = {k: v for k, v in DEFAULT_CONFIG.items() if k not in AUTO_KEYS}
        data["hide_output_strings"] = True      # on for new projects
        if sensitive_terms:
            data["sensitive_terms"] = list(sensitive_terms)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


COMMENT_MODES = ("keep", "scrub", "hide")
STRING_MODES = ("keep", "scrub", "hide")
DATA_MODES = ("none", "build", "copy")
BUILD_NAME_MODES = ("keep", "rename")


def set_config_value(root: Path, key: str, value) -> Path:
    """Set one key in <project>/.doppel/config.json (created with only that key if missing)."""
    return set_config_values(root, {key: value})


def set_config_values(root: Path, values: dict) -> Path:
    """Set keys in <project>/.doppel/config.json in one write (0.7.0b14: withhold add / remove changes two lists at
    once): config.json.bak holds the config from before the call, then a temporary file replaces the config."""
    unknown = set(values) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"unknown config key {sorted(unknown)[0]}")
    path = root / state_dir_name(root) / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if any(data.get(k) != v for k, v in values.items()):
        if path.exists():                     # the config before every change DoppelCode makes
            shutil.copy2(path, path.with_name("config.json.bak"))
        data.update(values)
        safewrite.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


# -- config backups ------------------------------------------------------------------------------
# Deleting .doppel and running init again used to reset "ignore" and "sensitive_terms" silently. Export now keeps
# a copy of the project's config outside the project and outside the twin (never in the twin: the agent would read
# the sensitive terms there), in a per-user folder, owner-only on Linux and macOS.

def _user_state_home() -> Path:
    """Per-user DoppelCode folder: DOPPELCODE_HOME, or ~/.doppelcode."""
    env = os.environ.get("DOPPELCODE_HOME")
    return Path(env).expanduser() if env else Path.home() / ".doppelcode"


def project_id(root: Path) -> str:
    """A hash of the project's path: names the project's backup without writing its path into a file name."""
    return hashlib.sha1(str(Path(root).resolve()).lower().encode()).hexdigest()[:12]


def project_id_of_text(root: str) -> str:
    """``project_id`` of a stored project path, by its text alone: the folder is not looked up."""
    return hashlib.sha1(os.path.normpath(root).lower().encode("utf-8", "surrogatepass")).hexdigest()[:12]


def backup_path(root: Path) -> Path:
    return _user_state_home() / "config_backups" / f"{project_id(root)}.json"


def save_config_backup(root: Path) -> Path | None:
    """Copy the project's config.json to the per-user backup (written on every export). None when the project has
    no config or the backup cannot be written (a backup never stops an export)."""
    src = root / state_dir_name(root) / "config.json"
    if not src.is_file():
        return None
    dest = backup_path(root)
    try:
        config = json.loads(src.read_text(encoding="utf-8"))
        if not dest.parent.exists():
            dest.parent.mkdir(parents=True)
            if os.name != "nt":
                os.chmod(dest.parent, 0o700)
                os.chmod(dest.parent.parent, 0o700)
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved": time.strftime("%Y-%m-%d %H:%M"), "config": config}, indent=2) + "\n",
                       encoding="utf-8")
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        tmp.replace(dest)
        return dest
    except (OSError, ValueError):
        return None


def find_previous_config(root: Path) -> tuple[Path, dict] | None:
    """A config this project had before (for init after .doppel was deleted): <project>/.doppel.bak/config.json,
    .doppel/config.json.bak, then the per-user backup. Returns (where, config) or None."""
    candidates = [root / (STATE_DIR + ".bak") / "config.json", root / STATE_DIR / "config.json.bak",
                  backup_path(root)]
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if p == candidates[-1]:
            data = data.get("config") if isinstance(data, dict) else None
        if isinstance(data, dict) and data and not (set(data) - set(DEFAULT_CONFIG)):
            return p, data
    return None


def restore_config(root: Path, data: dict) -> Path:
    path = root / state_dir_name(root) / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name("config.json.bak"))
    safewrite.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


def path_matches(rel: str, patterns: list[str]) -> bool:
    """Match a posix relative path against glob patterns.

    A pattern without '/' matches any single path component (``build`` matches
    ``a/build/x.c``); a pattern with '/' matches the path or a directory prefix.
    """
    parts = rel.split("/")
    for pat in patterns:
        pat = pat.rstrip("/")
        if "/" not in pat:
            if any(fnmatch.fnmatchcase(p, pat) for p in parts):
                return True
            continue
        base = pat[:-3] if pat.endswith("/**") else pat
        if fnmatch.fnmatchcase(rel, pat) or fnmatch.fnmatchcase(rel, base) or rel.startswith(base + "/"):
            return True
    return False
