# Changelog

**Version:** 1.5
**Date:** 2026-11-30
**Scope:** One line per DoppelCode version since 0.4.0

---

## Table of Contents

1. [Versions](#1-versions)

---

## 1. Versions

| Version | Date | Changes |
|---|---|---|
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
