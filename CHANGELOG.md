# Changelog

**Version:** 1.19
**Date:** 2026-12-23
**Scope:** One line per DoppelCode version since 0.4.0

---

## Table of Contents

1. [Versions](#1-versions)
2. [0.7.0b14 in detail](#2-070b14-in-detail)
3. [Upgrading from 0.7.0b13](#3-upgrading-from-070b13)
4. [Upgrading from 0.7.0b12](#4-upgrading-from-070b12)
5. [Upgrading from 0.7.0b11](#5-upgrading-from-070b11)

---

## 1. Versions

| Version | Date | Changes |
|---|---|---|
| 0.7.0b15.post1 | 2026-12-23 | **Security fixes only; please update from every older version.** **A source file could stall DoppelCode:** a short text in a file, for example a string with a few dozen slashes in a row, made `export`, `check` or `import` run without end. A C header with a few thousand constants whose names hold a word such as gain or limit kept `export` and `secrets suggest` busy for minutes. Both are fixed. The stall itself leaked no value. The searches find the same as before, with one exception: when a C or C++ line holds two such names, `secrets suggest` now always shows the first. If you use `secret_files` or `secret_functions`, only this first name counts for the line. Plain numbers (0, 1, 2, 0.5) and small tables (two numbers, or up to seven in even steps or made of 0, 1 and powers of two) that the file gives to the other name in another place are then not hidden. 0.7.0b15 hid them in some exports and showed them in others. To hide them in every export, add the name to `secret_symbols`. **What can still take very long:** a file with tens of thousands of password-like entries, a C or C++ file with thousands of number tables, or a large file that is damaged or not real code. There is no limit on the size of a file, and there may be other files like these. The same can happen with a project config that you did not write. If a command does not end, stop it with Ctrl+C, look for such a file in the project or in the twin and remove it. A file of the project can be added to `ignore` in `.doppel/config.json` instead. **`import --to DIR` and `import --preview DIR` could write real names where the AI reads:** `--to` accepted a folder in the twin, and both accepted one in another project's twin. Both now refuse a folder in any twin that has its `.doppel-twin` marker, and `--to` also refuses a folder that holds the project's own twin (exit code 2, nothing is written). `--to` now replaces an existing file with a new one: a link there is never written through, and rights set on the old file alone may not be kept. Both take longer than before when many files changed: in our test, `--to` took about 5 to 12 seconds instead of 1 to 4 with 200 changed files and about 70 to 140 instead of 8 to 50 with 2,000, `--preview` about 2 to 6 seconds instead of 1 to 2 with 200 and about 33 instead of 6 with 2,000, and plain `import` is not slower. Names and secret values that were written into a twin before count as seen by the AI. |
| 0.7.0b15 | 2026-12-08 | **Upgrade from b14:** in b14, a Python file that starts with a byte order mark could carry real names into the twin (its methods, attributes and parameters were not renamed, and `check` skipped the file); b15 renames and checks it in full. **Bytes that are not UTF-8:** a file that holds such a byte (for example a Latin-1 letter in a comment) no longer crashes `export`, `check`, `import` or `secrets suggest`; the byte comes back unchanged. |
| 0.7.0b14 | 2026-12-07 | Several projects in one request, more credential formats, skipped assembly and build output named, names the compiler provides, translate and check changes. See [0.7.0b14 in detail](#2-070b14-in-detail) and [Upgrading from 0.7.0b13](#3-upgrading-from-070b13). |
| 0.7.0b13 | 2026-12-04 | **Hardening for untrusted project config and file encodings.** A project's `.doppel` folder may come from someone else (a copied or cloned project): tools and compiler flags its config names, and a twin folder its config or vault names, are used only after you confirm them once on your computer with the new `doppel trust PROJECT` (kept per user in `~/.doppelcode`, a changed value is asked about again); a folder you name with `--out` or `init --twin-root`, DoppelCode's default next to the project and every folder an export wrote count as confirmed. The twin folder must be new, empty or this project's own twin; `twin_dir` / `twin_root` must be absolute paths; a vault whose twin folder or file paths are not valid is refused; programs found by name are looked up on the search path only. Files in UTF-16 / UTF-32 or with NUL bytes are not exported, also not as data files (export names them; save them as UTF-8), and `check` fails on such a file anywhere in the twin. `check` finds sensitive terms with non-ASCII letters in files saved in an 8-bit code page (Windows-1250 to 1258 and the common East Asian ones). Export stops when the twin would get a credential (by its format, as `check` finds them, also in data files `data_files: copy` copies; `leak_allow` accepts a masked value) or the body of a hidden function. **Also:** `doppel report` counts every function once: functions = bodies sent + withheld + not exported yet (a function an earlier export sent and that is withheld now was counted as both; one added since the last export as neither); a note says how many withheld functions an earlier export sent. `doppel secrets suggest --json`: every candidate (file, function, line, text, rule, symbol, marked) for the VS Code extension. |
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

## 2. 0.7.0b14 in detail

**Several projects**

- `doppel translate --set SET_FILE` translates one request for several projects at once. Each project keeps its own vault and its own twin names (`v_1_0001`, `v_2_0001`); its twin is a `project_N` folder.
- A line or code block about one project is translated with that project's vault. A name only another project knows is translated with that project's vault.
- A name two projects map differently is never guessed: you get the choices and answer with `--choose NAME=N` or `--prefer N`.
- In the reply, a twin name two projects read differently is shown both ways. This works with `--stream` too.
- `export --out DIR --out-from-config` writes to a twin folder taken from the config only when it is this project's twin or you confirmed it with `doppel trust PROJECT --twin DIR`.

**Credentials**

- More key formats are leaks: `AIza...`, `glpat-...`, `hf_...`, `npm_...`, `rk_live_...` and `PRIVATE KEY BLOCK` headers.
- Passwords in key=value connection strings, account keys and `Bearer` tokens are warnings with file and line; check and export go on.

**Assembly and build output**

- Assembly is still not supported, but never silent: export names every skipped file and says which ones look like assembly.
- `check` warns when names are defined only in files that were not exported (the twin will not link) and finds the forms a C name takes in assembly.
- A folder with compiled objects or linked programs and no source is left out; `keep_build_dirs` keeps one.

**Compiler names**

- Types and keywords your compiler provides itself (fixed-point types, for example) can be listed in `compiler_names`; they are never renamed. `doppel compiler-names add / remove / list` edits the list.
- A short built-in list of common compiler-provided names is kept when your project never declares them.
- `check` gives a hint for a renamed name that looks compiler-provided.

**Translate**

- A plain word in a request is a name only in backticks, in a code fence or directly before `(`.
- A keyword of the project's languages is never reported as part of a real name.

**Check**

- Every leak line says where it is: `[code]`, `[string]`, `[comment]`, `[text file]` or `[file name]`. `.doppel/leaks.json` lists each finding for tools.
- A word the twin keeps as a library name (`port`, `baudrate`) is a hint, not a leak, also inside your names or the project folder's name. Only `sensitive_terms` and the uncommon words of a codename folder keep it a leak.
- Two words with a slash in a string (`"Yes/No"`) are a path only when one of them is a file or folder of the project.
- `.doppel` gets a `.gitignore` that keeps everything but `config.json` out of version control. `check` warns when git tracks `config.json` and it lists private words.
- Python: strings the twin hides from program output are compared as hidden; a real difference names the file, the line and the first node that differs.

**Also**

- `doppel withhold add / remove PROJECT ENTRY... [--json]` edits the withheld functions.
- `doppel lookup PROJECT NAME` says why the twin keeps one of your identifiers as it is.
- With `strings: scrub`, small secret-table numbers in strings and Python dict keys made with `dict(...)` follow their names. Export warns, as check does, when strings stay readable next to withheld functions or secrets.
- The exposure ledger records every export.
- The twin's notes ask the agent to answer in the request's language and to write `CHANGE REQUEST B_NNNN: <what to change>` for a change inside a withheld function.
- Every command stops with one line when the project folder is missing or not a folder. `init` warns about defaults only when the project had a config before.

## 3. Upgrading from 0.7.0b13

What behaves differently after `pip install --upgrade doppelcode` (existing configs keep their values):

- **`check` and `export` can stop where b13 passed:** the new key formats (`AIza...`, `glpat-...`, `hf_...`, `npm_...`, `rk_live_...`) and `PRIVATE KEY BLOCK` headers are leaks. Remove them, add the file to `ignore`, or accept a known example value in `leak_allow` by its masked form.
- **New warnings and hints, exit codes unchanged:** `Password=` values in connection strings, account keys and `Bearer` tokens; a `config.json` that git tracks and that lists private words; renamed names that look compiler-provided.
- **`check` can pass where b13 failed:** a word the twin keeps as a library name is a hint, also inside your own names and the project folder's name.
- **`.doppel/.gitignore` is new.** It is written once and never changed. A vault you committed before stays tracked: `git rm --cached .doppel/vault.json` takes it out.
- **The twin changes in a few places:** Python dict keys made with `dict(...)` are renamed with their variables (with `strings: scrub` or `hide`); common compiler-provided names the project never declares (`accum`, `fract`, `sat`, `char16_t`, ...) are no longer renamed; folders with build output and no source are no longer exported (`keep_build_dirs` keeps one).
- **The exposure ledger** gets a session line for every export, also when no body is new.


## 4. Upgrading from 0.7.0b12

What behaves differently after `pip install --upgrade doppelcode` (existing configs keep their values):

- **Tools in the config are confirmed once.** If `.doppel/config.json` sets `compiler`, `cxx_compiler`, `javac`, `csc`, `node`, `compile_flags` or `include_dirs`, export and check stop once and print `doppel trust "<project>"`; run it to confirm the values on this computer. A changed value is asked about again. Tool paths must be absolute.
- **Twin folders from the config are confirmed once.** A `twin_dir` / `twin_root` you wrote into the config by hand, or a project you moved, needs `doppel trust "<project>"` once before the next export; the twin folder an export already wrote, `--out`, `init --twin-root` and the default folder next to the project need nothing. `twin_dir` and `twin_root` must be absolute paths (`~` is fine).
- **The twin folder must be new, empty or this project's twin.** A folder with other files in it is never written (use another folder, or `--force` if you are sure).
- **Files in UTF-16 / UTF-32 or with NUL bytes are not exported.** Export lists them ("not exported: ..."); save them as UTF-8 to include them. Files in an 8-bit code page (Windows-1252, Windows-1255, ...) are exported as before.
- **Export stops on credentials** that `check` reports as leaks (API keys, private key blocks, JWTs, passwords in connection strings): remove them, add the file to `ignore`, or accept a known example value in `leak_allow` by its masked form.
- **`doppel report`** counts every function once (sent, withheld, or not exported yet).

## 5. Upgrading from 0.7.0b11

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
