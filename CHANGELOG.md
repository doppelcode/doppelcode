# Changelog

**Version:** 1.14
**Date:** 2026-12-03
**Scope:** One line per DoppelCode version since 0.4.0

---

## Table of Contents

1. [Versions](#1-versions)
2. [Upgrading from 0.7.0b11](#2-upgrading-from-070b11)

---

## 1. Versions

| Version | Date | Changes |
|---|---|---|
| 0.7.0b12 | 2026-12-03 | **Where the twin goes:** `twin_dir` / `twin_root` in the config now win over the folder an earlier export used: the next export moves the twin ("moved: from ..."; the old twin is left for you to delete); a missing twin folder is created (owner-only on Linux and macOS, "created: ...") and export stops if it cannot be, never writing elsewhere; a deleted, emptied or moved twin gets a fresh twin (only real changes the AI made and you did not import refuse); `init --twin-root` removes `twin_dir`; `twin_dir` / `twin_root` written as text (`"null"`, `"none"`, empty) count as not set, with a note; the twin never goes inside the project, nor the project inside the twin (export stops), and a twin left inside a project by an older run is never exported as project code. **What the twin holds:** export removes and lists files that are no longer exported ("removed from twin: ...", e.g. a file added to `ignore`) and lists files new to the twin ("new in twin: ..."); the twin marker holds a hash of the project path, so a `.doppel` folder made again finds its own twin. **Config backups:** `config.json.bak` on every config change DoppelCode makes, a per-user copy on every export (`~/.doppelcode`, or `DOPPELCODE_HOME`); `init` on a new config warns that exclusions and sensitive terms are back to defaults and offers `init --restore`. **Rejecting the AI's changes:** `import --discard [--only FILE] [--dry-run]` puts the twin back from the hash-checked twin base, never writing to the project. **Credentials:** `check` reports credentials by format (API keys, PEM private keys, JWTs, passwords in connection strings; always masked) as leaks and high-entropy password or token values as hints; `translate --to-twin` warns about them; `leak_allow` accepts a finding by its masked form. **Program output:** `hide_output_strings` (on in new configs) hides text passed to printf / puts / print / logging even with `strings: scrub`; `output_functions` names your own log macros. **Comments:** with `comments: hide`, comments in Markdown (`<!-- ... -->`), YAML and TOML, pip requirement files and `configure.ac` (`#`, `dnl`) are hidden too; code blocks, YAML block text, TOML multi-line strings and m4-quoted text stay; `check` counts a copyright after a key (Markdown front matter) as an author line. **Python:** with `strings: hide`, the key of a named %-format (`"%(rate)d" % {"rate": rate}`, also `dict(...)` and `locals()`) follows the mapping, so the twin runs it (b11 raised `KeyError`). See "Upgrading from 0.7.0b11" below. |
| 0.7.0b11 | 2026-12-03 | Comments in script files (shell, Perl, PowerShell, batch, `#!` scripts) hidden with `comments: hide`, conservatively (heredocs, POD and Perl trailing comments stay). Absolute paths in build and script files hidden whole: quoted paths with spaces and paths right after `-I` / `-L` / `/LIBPATH:`; `check` flags any left in the twin. `twin_root` and `init --twin-root` for a neutral twin folder (`init` prints a tip; the default is unchanged); `check` hints when the twin's path holds a sensitive term or part of the project name. `translate` maps only the names the last export used (not names only in files now ignored). GCC / Clang attribute names (`format`, `unused`, ...) never renamed. |
| 0.7.0b10 | 2026-12-02 | New defaults: `comments: hide` and `build_names: rename` (strings stay `scrub`: hidden strings change how the twin runs); existing configs keep their values, `init` says how to switch, and check says how to go back to `build_names: keep` when the renamed twin fails. `strings: hide` keeps every format specifier (`%1$d`, `%(rate)d`, a trailing `%` before `PRIu64`, `${x}`). Check: common and technical words in name parts and a project name made of them are hints, not leaks; name-part leaks grouped by word with a `leak_allow` line; file names a CMake build keeps are one finding, accepted once with `accept_file_names`; IDE project files (`.project`, `.cproject`, `.xxproject`) and source backups (`*.c_`, `*.bak`, `*.orig`, `*~`) ignored by default, with a hint when a project's own list misses them; 4x faster (curl 869 s -> 184 s). Import: a field used through `->` or `.` is not a new declaration; NOT MERGED shows the line and the exact `--accept` command. Translate: a phrase of common words only is information. `build_names: rename` on CMake projects: the project's functions renamed at their calls, CMake's modules, keywords and `CMAKE_*` variables never renamed; `gnu_printf` kept; a string naming a kept file round-trips. |
| 0.7.0b9 | 2026-11-30 | CLI fixes (task 1.64). `check` reports parts of your names in comments and strings of source files ("Falcon" in `/* Falcon link self-test */`, `"FalconLinkKey01"`), not only in build files, and author lines (`Author:`, `Created by`, `Copyright (c) <year> <name>`), grouped by name with a `leak_allow` line to copy. `init` puts your OS user name and git user.name into `sensitive_terms`. A project copied with its `.doppel` folder gets its own twin on export (import and check refuse until then); a moved one keeps its twin. `import` refuses when a snapshot in `.doppel/twin_base` changed. With both `.doppel` and `.cobf`, the one with the vault is used, with a warning. New default twin folder `twin_<hash>` (`obf_<hash>` twins keep working). `--help` says twin, not obfuscated. Publishing workflow: upload-artifact v7, download-artifact v8. Sensitive terms and the project name are reported even when they are common English words (a codename such as Atlas); sensitive terms under 4 letters (a 3-letter user name) are matched as whole words, and init adds them. `import` also refuses when a merge base in `.doppel/base` changed (hashes in the vault). A project or twin path stored in the vault in another spelling (an 8.3 short name such as `RUNNER~1`, other case) is the same folder: no copy or move note, and the remembered twin is used. |
| 0.7.0b8 | 2026-11-30 | `translate --to-original --stream`: translates stdin line by line until it ends, UTF-8 in and out on every platform, flushed after every line, for the VS Code extension's Agent panel (an AI agent's live output with the real names). |
| 0.7.0b7 | 2026-11-29 | `export` writes a `.doppel-twin` marker (JSON, nothing about the project) into the twin root, so tools know a twin folder without reading `AGENTS.md`; `import` ignores it. `translate` warnings get a `severity`: a single word of a real name that is also a common English word is `info` (reported, exit code 0), not `warning`. |
| 0.7.0b6 | 2026-11-29 | `doppel translate --to-twin / --to-original`: a request to the AI written with the real names, translated to the twin's names (withheld functions as their `B_` id, paths as the twin has them) with a leak check (sensitive terms, secret values, parts of real names, identifiers the vault does not know, real paths), and the AI's reply translated back. Reads `.doppel` only, writes nothing; `--json` for the VS Code extension. |
| 0.7.0b5.post1 | 2026-11-30 | Packaging only: PyPI publishing workflow, project links, license wording. No code changes. |
| 0.7.0b5 | 2026-11-29 | Files that are not UTF-8: export no longer fails on a non-UTF-8 byte inside a function; import keeps the original's bytes on lines the AI's editor only re-encoded, and writes changed lines in the file's code page. Line ends no longer take part in the merge (a user's editor re-saving the AI's LF lines as CRLF made the next import conflict). |
| 0.7.0b4 | 2026-11-28 | Import review: `import --preview DIR` writes the merged files to DIR and changes nothing; `import --from-preview DIR [--only FILE]` applies exactly what was previewed. |
| 0.7.0b3 | 2026-11-28 | Renamed from cobf to DoppelCode: package doppelcode, command doppel, project folder .doppel (an old .cobf folder is still read). |
| 0.7.0b2 | 2026-11-28 | First-try builds: file and CMake target names kept with a CMake build, pytest names kept, scripts and build inputs copied (new scripts never imported), README limitations. |
| 0.7.0b1 | 2026-11-28 | Public beta: packaging (`pip install .`, `doppel` command, `--version`), license and project files, CI on Windows and Linux. |
| 0.6.4 | 2026-11-28 | Twins build with the project's own build system: build templates and packaging files copied, CMake keyword list, `-DNAME`, token pasting, computed-path warning, package resources. |
| 0.6.3 | 2026-11-28 | Large codebases: relative includes compiled, grouped leak report, ranked `secrets suggest`, ids past 9999 restored, Python string shapes in `strings: hide`. |
| 0.6.2 | 2026-11-27 | Small secret-table entries hidden in related text, library dict keys followed through names, warning for `strings: scrub` with protection. |
| 0.6.1 | 2026-11-27 | Dict keys are kept only when the dict belongs to a library. |
| 0.6.0 | 2026-11-27 | Optional one-line purpose per withheld function in the twin's AGENTS.md. |
| 0.5.9 | 2026-11-27 | Dummy secret files list only aliases the twin uses; two-letter words hidden in strings. |
| 0.5.8 | 2026-11-27 | Comments the AI dropped when it returned whole functions are kept on import. |
| 0.5.7 | 2026-11-27 | Pilot fixes: secrets in f-strings, absolute paths in build files, import warnings. |
| 0.5.6 | 2026-11-27 | Release a withheld function for one session (`doppel withhold release`). |
| 0.5.5 | 2026-11-27 | Strings hidden by default when code is protected; dict keys aliased as one class. |
| 0.5.4 | 2026-11-27 | Withheld stubs that compile and fail loudly. |
| 0.5.3 | 2026-11-27 | Fixes for 0.5.1 secret-value regressions. |
| 0.5.2 | 2026-11-27 | Values of a secret table are hidden wherever they are written. |
| 0.5.1 | 2026-11-27 | Secret values matched by number token, value and form. |
| 0.5.0 | 2026-11-27 | Withheld functions: the AI sees the signature, the body stays on the owner's PC. |
| 0.4.0 | 2026-11-27 | Secret constants and the exposure ledger (`doppel report`, exposure budgets). |

## 2. Upgrading from 0.7.0b11

What behaves differently after `pip install --upgrade doppelcode` (existing configs keep their values):

- **The twin may move.** If your config sets `twin_dir` or `twin_root` and an earlier export wrote the twin somewhere else, the next export writes it to the configured folder and prints `moved: from <old folder>`. The old twin stays where it was; delete it yourself. If the old twin has changes you did not import, export refuses until you import or discard them.
- **Export deletes stale files in the twin.** Files that are no longer exported (for example one you added to `ignore`) are removed from the twin and listed. Files the AI created are still reported as changes, never deleted silently.
- **A missing twin folder is no longer an error.** A deleted or emptied twin is exported again from scratch.
- **`check` can fail where b11 passed**: a credential found by its format (an API key, a private key block, a JWT, a password in a connection string) is a leak. Remove it, hide strings, or accept a known example value in `leak_allow` (by the masked form `check` prints).
- **The twin changes in more places with `comments: hide`**: comments in Markdown, YAML, TOML, requirement files and `configure.ac` are hidden. With `strings: hide`, named %-format keys in Python are renamed with their mapping.
- **New files outside the project:** every `doppel export` keeps a copy of the project's config in `~/.doppelcode/config_backups/` (or under `DOPPELCODE_HOME`). It holds your sensitive terms; it is never written into the twin.
- **A twin folder inside the project is refused.** If `--out`, `twin_dir`, `twin_root` or the folder an earlier export used is inside the project, export stops and says so: set `twin_root` to a folder outside the project. A `twin_dir` or `twin_root` written as the text `"null"` counts as not set (b12 would otherwise have treated it as a folder named `null`).
- **`init`** prints a warning for every new config, and `init --twin-root` now removes `twin_dir` from the config.
- **`hide_output_strings`** is on only in configs that `init` writes from b12 on; an existing config without the key keeps printing text as before. Add `"hide_output_strings": true` to use it.
- **The twin marker** (`.doppel-twin`) gets an `id` field (a hash of the project path).
