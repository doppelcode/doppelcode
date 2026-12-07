"""Persistent mapping + baseline (``<project>/.doppel/vault.json``)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

FORMAT = 1

KIND_PREFIX = {"macro": "M_", "type": "T_", "func": "fn_", "var": "v_", "file": "mod_", "dir": "dir_", "word": "w_",
               "data": "file_", "secret": "K_", "body": "B_"}   # data: names of data files used in strings ("rec_01.dat" -> "file_0001.dat")
OPAQUE_PREFIX = "id_"
# the number part of a generated name, with the project's name space when it has one
# (fn_0004, fn_2_0004)
GEN_NUM = r"(?:\d{1,3}_)?\d{4,}"
# names that are never in a name space: export sessions (s_0001)
_UNSPACED = ("s_",)
# every prefix a generated name has (comment and string ids too)
_ALL_PREFIXES = sorted(set(KIND_PREFIX.values()) | {OPAQUE_PREFIX, "cmt_", "str_"}, key=len, reverse=True)
_GEN_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])(%s)(?:\d{1,3}_)?(\d{4,})(?!\d)" % "|".join(map(re.escape, _ALL_PREFIXES)))


class Vault:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict = {
            "format": FORMAT,
            "words": {},       # original word -> generated word (identifiers, file stems, extra words)
            "kinds": {},       # original word -> kind
            "stems": [],       # original words that are file stems
            "dirs": {},        # original dir name -> generated dir name
            "counters": {},    # prefix -> last used number
            "twin": None,      # absolute twin path
            "baseline": {},    # orig_rel -> {twin, mode, orig_sha, twin_sha}
            "twin_idents": [], # identifiers present in twin C files at last export/import
            "comments": {},    # cmt_0001 -> original comment text (comments = "hide")
            "strings": {},     # str_0001 -> original string literal (strings = "hide")
            "data_twin": [],   # data files copied into the twin (twin paths; data_files = "copy")
            "data_dirs_twin": [],  # twin folders holding data: ignored by import (program output)
            "name_space": None,    # 0.7.0b14: the project's number in a working set (fn_2_0004), or None
        }
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if loaded.get("format") != FORMAT:
                raise ValueError(f"{path}: unsupported vault format {loaded.get('format')}")
            self.data.update(loaded)

    @property
    def exists(self) -> bool:
        return self.path.exists()

    @property
    def words(self) -> dict[str, str]:
        return self.data["words"]

    @property
    def dirs(self) -> dict[str, str]:
        return self.data["dirs"]

    @property
    def baseline(self) -> dict[str, dict]:
        return self.data["baseline"]

    @property
    def name_space(self) -> int | None:
        return self.data.get("name_space")

    def new_name(self, prefix: str, forbidden: set[str]) -> str:
        counters = self.data["counters"]
        used = set(self.words.values()) | set(self.dirs.values())
        n = counters.get(prefix, 0)
        space = f"{self.name_space}_" if self.name_space and prefix not in _UNSPACED else ""
        while True:
            n += 1
            cand = f"{prefix}{space}{n:04d}"
            if cand not in forbidden and cand not in used:
                counters[prefix] = n
                return cand

    def assign(self, word: str, kind: str, naming: str, forbidden: set[str]) -> str:
        if word in self.words:
            return self.words[word]
        prefix = OPAQUE_PREFIX if naming == "opaque" and kind not in ("file", "dir", "data") else KIND_PREFIX[kind]
        gen = self.new_name(prefix, forbidden)
        self.words[word] = gen
        self.data["kinds"][word] = kind
        return gen

    def assign_dir(self, name: str, forbidden: set[str]) -> str:
        if name not in self.dirs:
            self.dirs[name] = self.new_name(KIND_PREFIX["dir"], forbidden)
        return self.dirs[name]

    def set_name_space(self, space: int | None) -> dict[str, str]:
        """Moves every generated name to another name space, keeping its number
        (fn_0004 -> fn_2_0004 -> fn_0004). Only the vault's own names change (the words' and folders' twin names,
        the ids of comments, strings, hidden functions and secrets); real text is never touched. Returns
        {old twin name: new twin name}. The caller writes the twin again."""
        space = space or None
        if space == self.name_space:
            return {}
        mark = f"{space}_" if space else ""
        renamed: dict[str, str] = {}

        def ren(tok: str) -> str:
            new = _GEN_TOKEN_RE.sub(lambda m: f"{m.group(1)}{mark}{m.group(2)}", tok)
            if new != tok:
                renamed[tok] = new
            return new

        d = self.data
        d["words"] = {k: ren(v) for k, v in d["words"].items()}
        d["dirs"] = {k: ren(v) for k, v in d["dirs"].items()}
        for key in ("comments", "strings", "withheld", "secrets", "twin_only"):        # keyed by a generated name
            if isinstance(d.get(key), dict):
                d[key] = {ren(k): v for k, v in d[key].items()}
        for key in ("withheld_ids", "secret_sites", "secret_texts"):                     # valued by one
            if isinstance(d.get(key), dict):
                d[key] = {k: ren(v) if isinstance(v, str) else v for k, v in d[key].items()}
        if isinstance(d.get("secret_written"), dict):
            d["secret_written"] = {k: [ren(a) for a in v] for k, v in d["secret_written"].items()}
        if isinstance(d.get("twin_idents"), list):
            d["twin_idents"] = sorted({ren(i) for i in d["twin_idents"]})
        # the names from before, for what was written in them (the chat's earlier turns): read back only
        former = {k: renamed.get(v, v) for k, v in (d.get("former_names") or {}).items()}
        former.update(renamed)
        now = set(renamed.values())
        d["former_names"] = {k: v for k, v in sorted(former.items()) if k != v and k not in now}
        d["name_space"] = space
        return renamed

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from .config import ensure_state_ignore
        ensure_state_ignore(self.path.parent)      # the vault stays out of version control
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
