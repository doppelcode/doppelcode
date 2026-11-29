"""Persistent mapping + baseline (``<project>/.doppel/vault.json``)."""

from __future__ import annotations

import json
import os
from pathlib import Path

FORMAT = 1

KIND_PREFIX = {"macro": "M_", "type": "T_", "func": "fn_", "var": "v_", "file": "mod_", "dir": "dir_", "word": "w_",
               "data": "file_", "secret": "K_", "body": "B_"}   # data: names of data files used in strings ("rec_01.dat" -> "file_0001.dat")
OPAQUE_PREFIX = "id_"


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

    def new_name(self, prefix: str, forbidden: set[str]) -> str:
        counters = self.data["counters"]
        used = set(self.words.values()) | set(self.dirs.values())
        n = counters.get(prefix, 0)
        while True:
            n += 1
            cand = f"{prefix}{n:04d}"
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

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
