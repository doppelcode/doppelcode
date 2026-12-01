# Changelog

**Version:** 1.12
**Date:** 2026-12-03
**Scope:** One line per DoppelCode version since 0.4.0

---

## Table of Contents

1. [Versions](#1-versions)

---

## 1. Versions

| Version | Date | Changes |
|---|---|---|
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
