"""Command line: doppel <command> <project> ..., or else python -P -m doppelcode <command> <project> ..."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

from .trust import which as _which      # b13: the search path only, never the current folder

from .config import (BUILD_NAME_MODES, COMMENT_MODES, DATA_MODES, LEGACY_STATE_DIR, STRING_MODES, set_config_value,
                     both_state_dirs, state_dir_name, write_default_config)
from .places import after_command, in_command, one_line
from .project import DoppelError, Project, look_at_state, lookup, seen_text


def _identity_terms(root: Path) -> tuple[list[str], list[str]]:
    """The OS user name and git user.name (and its words) as sensitive terms for init (0.7.0b9). Returns the
    terms and those under 4 letters, which check and translate match as whole words only ('ted' must not flag
    'tested'). Single letters (an initial) are left out."""
    import contextlib
    import getpass
    import shutil
    import subprocess
    found: list[str] = []
    with contextlib.suppress(Exception):
        found.append(getpass.getuser())
    git = _which("git")
    if git:
        with contextlib.suppress(Exception):
            r = subprocess.run([git, "config", "user.name"], cwd=Path.home(), capture_output=True, text=True,
                               timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            name = r.stdout.strip() if r.returncode == 0 else ""
            if name:
                found += [name] + [w for w in name.split() if w != name]
    terms, short = [], []
    for t in dict.fromkeys(t.strip() for t in found if len(t.strip()) >= 2):
        terms.append(t)
        if len(t) < 4:
            short.append(t)
    return terms, short


def _cmd_init(args) -> int:
    from .config import state_dir_name
    from .config import find_previous_config, restore_config, user_config
    root = Path(args.project).resolve()
    existed = (root / state_dir_name(root) / "config.json").exists()
    previous = find_previous_config(root)
    if args.restore:
        if not previous:
            raise DoppelError("no previous config found (looked for .doppel.bak/config.json, "
                              ".doppel/config.json.bak and the copy export keeps for this project)")
        where, data = previous
        path = restore_config(root, data)
        print(f"config: {path} (restored from {where}: ignore, exclusions and sensitive_terms are back)")
        return 0
    terms, short = ([], []) if existed else _identity_terms(root)
    path = write_default_config(root, terms)
    print(f"config: {one_line(path)}" + (" (already there, not changed)" if existed else ""))
    if not existed and previous:
        # never silent - a deleted .doppel folder takes the project's exclusions and sensitive terms with it;
        # said only when an earlier config existed (a first init has nothing to lose)
        print("WARNING:   new config: exclusions and sensitive terms are back to defaults - add them again")
        print(f"           a previous config of this project was found ({one_line(previous[0])}); restore it with: "
              f'doppel init {in_command(args.project, "PROJECT")} --restore{after_command(args.project, "PROJECT")}')
    if args.twin_root:
        folder = Path(args.twin_root).expanduser().resolve()
        set_config_value(root, "twin_root", str(folder))
        if user_config(root).get("twin_dir"):
            # one place decides where the twin goes; twin_dir (the exact folder) would win over twin_root
            set_config_value(root, "twin_dir", None)
            print("twin_dir:  removed (twin_root decides where the twin goes now)")
        # b13: a twin folder the user named on the command line is confirmed on this computer
        from .trust import remember_twin
        chosen = Project(root).configured_twin()
        if chosen is not None:
            remember_twin(root, chosen)
        print(f"twin_root: {folder} (the twin goes to {folder / 'twin_<hash>'}; the next export moves a twin "
              "exported before to it)")
    if terms:
        print("sensitive_terms: " + ", ".join(terms) + " (your OS user name and git user.name: check reports them "
              "anywhere in the twin; edit the config to change the list)")
    if short:
        print("note: matched as whole words only (under 4 letters, so they do not match inside other words): "
              + ", ".join(short))
    if not existed:
        print('defaults:  comments are hidden in the twin ("comments": "scrub" keeps them, with your names replaced); '
              'strings are scrubbed - for projects with sensitive strings choose "strings": "hide" (the twin may then '
              'behave differently at runtime, and its tests may fail where the original passes)')
        print('output:    text passed to printf / puts / print / logging is hidden in the twin ("hide_output_strings": '
              'true); turn this off if your tests compare program output')
    from .config import user_config
    if not args.twin_root and not user_config(root).get("twin_root"):
        # a tip only; the twin still goes next to the project by default
        example = "C:\\doppel-twins" if os.name == "nt" else "~/doppel-twins"
        print(f"tip:       the AI sees the twin's folder path, and next to the project it shows the names of the "
              f"folders above it. For a neutral folder: doppel init {in_command(args.project, 'PROJECT')} "
              f"--twin-root {example} (new twins then go to <folder>/twin_<hash>)"
              f"{after_command(args.project, 'PROJECT')}")
    return 0


def _name_space(text: str) -> int:
    """--name-space: 0 to 999, digits only (it becomes part of every twin name)."""
    if not re.fullmatch(r"\d{1,3}", text):
        raise argparse.ArgumentTypeError(f"not a project number (0-999): {text}")
    return int(text)


def _print_links(proj, width: int) -> None:
    """The links the scan left out without a failure (the ignore list, build output, a twin marker, a kind Windows
    cannot follow): one line for each reason. The exit code does not change."""
    by_why: dict[str, list[str]] = {}
    for rel, why in proj.links_named:
        by_why.setdefault(one_line(why), []).append(one_line(rel))
    for why, names in by_why.items():
        more = f" (+{len(names) - 10} more)" if len(names) > 10 else ""
        print(f"{'links:':{width}}{len(names)} not followed ({why}): {', '.join(names[:10])}{more}")


def _cmd_export(args) -> int:
    if args.comments:
        set_config_value(Path(args.project).resolve(), "comments", args.comments)
    if args.strings:
        set_config_value(Path(args.project).resolve(), "strings", args.strings)
    if args.data:
        set_config_value(Path(args.project).resolve(), "data_files", args.data)
    if args.build_names:
        set_config_value(Path(args.project).resolve(), "build_names", args.build_names)
    if args.out_from_config:
        # the caller took --out from the project's config (a set folder from twin_root), so it is
        # not the user's own choice: an absolute local folder, and the trust step of a config folder applies
        if not args.out:
            raise DoppelError("--out-from-config says where the --out folder came from: give --out too")
        args.out = _require_local_absolute(args.out, "--out (taken from the project's config)")
    proj = Project(args.project, args.out)
    rep = proj.export(force=args.force, allow_over_budget=args.allow_over_budget,
                      name_space=-1 if args.name_space is None else args.name_space,
                      out_from_config=args.out_from_config)
    for folder in rep.created:
        print(f"created:   {folder}")
    print(f"twin:      {rep.twin}")
    if rep.moved_from:
        print(f"moved:     from {rep.moved_from} (config); the old twin is no longer used and was not deleted - "
              "delete it yourself (its path may show your folder names)")
    for note in proj.auto_notes:
        print(f"note:      {note}")
    if rep.removed_from_twin:
        print("removed from twin: " + ", ".join(rep.removed_from_twin))
    if rep.new_in_twin:
        shown = rep.new_in_twin[:20]
        print("new in twin: " + ", ".join(shown) + (f" (+{len(rep.new_in_twin) - 20} more)"
                                                    if len(rep.new_in_twin) > 20 else "")
              + "  (check that none of them should be in \"ignore\")")
    from .config import save_config_backup
    save_config_backup(proj.root)              # init can offer it back if .doppel is deleted
    print(f"files:     {len(rep.files)} written, {len(rep.skipped)} skipped (not copied)")
    # skipped source files by name, assembly in one line, build output folders left out
    sources = getattr(proj, "skipped_sources", [])
    if sources:
        print(f"skipped:   {len(sources)} source file(s) in a language not supported yet")
        for rel in sources:
            print(f"Skipped (language not supported yet): {rel}")
    asm = getattr(proj, "assembly_files", [])
    if asm:
        print(f"assembly:  {len(asm)} file(s) look like assembly ({', '.join(asm)}): assembly is not supported yet, "
              "their names will not be renamed")
    dirs = getattr(proj, "build_dirs", [])
    if dirs:
        print(f"build output: {len(dirs)} folder(s) left out with all their files (compiled objects or linked "
              f"programs inside): {', '.join(d + '/' for d in dirs)} - \"keep_build_dirs\" in .doppel/config.json "
              "keeps one")
    for line in rep.not_exported:                     # b13: not UTF-8 text: left out
        print(f"not exported: {one_line(line)}")
    _print_links(proj, 11)
    if rep.seen_before:
        print(f"seen:      {seen_text(rep.seen_before)}")
    if rep.languages:
        print("languages: " + ", ".join(f"{k} ({v})" for k, v in sorted(rep.languages.items())))
    if rep.unresolved_modules:
        print(f"warning:   {len(rep.unresolved_modules)} Python module(s) not found, their names may get renamed"
              + _missing_where(rep, rep.unresolved_modules))
    print(f"names:     {rep.renamed} renamed ({rep.new_names} new in vault)")
    print(f"exposure:  {rep.bodies_logged} function bod{'y' if rep.bodies_logged == 1 else 'ies'} newly made "
          f"available (ledger session {rep.session}; 'doppel report' for the totals)")
    for item in rep.over_budget:
        print(f"OVER BUDGET {item}  (allowed with --allow-over-budget; recorded in the ledger)")
    if rep.withheld:
        print(f"withheld:  {rep.withheld} function bod{'y' if rep.withheld == 1 else 'ies'} kept on this PC "
              "(the twin has the signatures)")
    for key in rep.released:
        print(f"released:  {key} - its body is in the twin for this session only (logged); the next "
              "export withholds it again")
    if rep.secrets:
        print(f"secrets:   {rep.secrets} secret constant site(s) hidden as K_ aliases (dummy values in the twin)")
    unmarked = [c for c, marked in proj.secret_candidates() if not marked]
    if unmarked:
        print(f"note:      {len(unmarked)} unmarked secret-constant candidate(s) - see 'doppel secrets suggest'")
    if rep.agent_notes:
        print(f"agents:    {', '.join(rep.agent_notes)} written into the twin (asks for plain names for new things)")
    mode = proj.cfg["comments"]
    print(f"comments:  {dict(hide='hidden (placeholders, restored on import)', scrub='names replaced', keep='kept as is')[mode]}")
    smode = proj.cfg["strings"]
    if proj.cfg["data_files"] == "build":
        print(f"data:      {len(getattr(proj, 'build_inputs', []))} build input(s) copied (text files build files "
              "name)")
    if proj.cfg["data_files"] == "copy":
        print(f"data:      {rep.data_files} file(s) copied under their aliases"
              + (f" into {', '.join(rep.data_dirs)}" if rep.data_dirs else ""))
    print(f"strings:   {dict(hide='hidden (str_0001 + format skeleton, restored on import)', scrub='names replaced', keep='kept as is')[smode]}"
          + (" - default with withheld functions / secrets; set \"strings\" in .doppel/config.json to change"
             if proj.cfg.get("strings_by_default") else ""))
    from .config import PROTECTION_KEYS
    if smode == "scrub" and any(proj.cfg.get(k) for k in PROTECTION_KEYS):
        # said at export too, where the choice is made, not only by check
        print('warning:   strings: scrub with protected code - user-facing strings stay readable and can tell what the '
              'withheld functions and secret values do. Set "strings": "hide" in .doppel/config.json.')
    _print_secret_warnings(rep.secret_warnings, False, "warning:")
    print(f"compiler:  {rep.compiler or 'not found - only the built-in stdlib list protects library names'}")
    if rep.unresolved_headers:
        print(f"warning:   {len(rep.unresolved_headers)} header(s) not found, their names may get renamed"
              + _missing_where(rep, rep.unresolved_headers))
    if args.verbose:
        for o, t in rep.files:
            print(f"  {o}  ->  {t}")
        for s in rep.skipped:
            print(f"  skipped {s}")
    print("Point the AI agent at the twin folder. Run 'import' to bring its edits back.")
    return 0


def _print_secret_warnings(items: list[str], show_all: bool, label: str) -> None:
    """The looser credential forms (key=value password, account key, bearer token): file and
    line, value masked; they do not fail check or stop export."""
    if not items:
        return
    print(f"{label}   {len(items)} possible credential(s) in the twin (shown masked). If one is real, remove it or "
          "add the file to \"ignore\"; if not, add it to leak_allow")
    for item in items[:len(items) if show_all else 5]:
        print(f"  {one_line(item)}")


def _parse_renames(items: list[str] | None) -> dict[str, str]:
    out = {}
    for item in items or []:
        old, sep, new = item.partition("=")
        if not sep or not old.strip() or not new:
            raise DoppelError(f"--rename needs OLD=new, got {item!r}")
        out[old.strip()] = new.strip() if not old.strip().startswith("str_") else new
    return out


def _cmd_import(args) -> int:
    proj = Project(args.project)
    accept = True if args.accept == [] else (args.accept or False)
    if args.discard:
        return _cmd_discard(proj, args)
    if args.only and not args.from_preview:
        raise DoppelError("--only needs --from-preview DIR or --discard")
    if args.from_preview:
        if args.preview or args.to or args.dry_run or args.apply_deletes or args.rename or args.accept is not None:
            raise DoppelError("--from-preview takes only --only (the preview's --rename / --accept are used)")
        rep = proj.apply_preview(Path(args.from_preview), args.only)
    else:
        rep = proj.import_changes(to=Path(args.to) if args.to else None, dry_run=args.dry_run,
                                  apply_deletes=args.apply_deletes, renames=_parse_renames(args.rename),
                                  accept=accept, preview=Path(args.preview) if args.preview else None)
    prefix = "(dry run) " if args.dry_run else "(preview) " if args.preview else ""
    for label, items in (("changed", rep.changed), ("merged", rep.merged), ("new", rep.new),
                         ("conflict", rep.conflicts),
                         ("deleted in twin", rep.deleted), ("removed", rep.removed)):
        for item in items:
            print(f"{prefix}{label:16} {one_line(item)}")
    if rep.conflicts:
        print("Conflicts: you and the AI changed the same lines. The original "
              + ("would be" if args.preview else "was") + " left untouched; the merge "
              "with conflict markers is in <file>.doppel-merge (or the AI version in <file>.doppel-incoming)"
              + (" in the preview folder." if args.preview else "."))
    if rep.merged:
        print("Merged: the AI's changes were applied on top of your own edits to the original.")
    if rep.deleted and not args.apply_deletes:
        print("Deleted files are only reported; use --apply-deletes to remove them from the original.")
    if rep.new_identifiers:
        print("New names introduced in the twin (kept as written): " + ", ".join(sorted(rep.new_identifiers)))
    for item in rep.comments_kept:
        print(f"comments:  {one_line(item)} the AI left out of its rewrite, put back")
    for item in rep.encoding_kept:
        print(f"encoding:  {one_line(item)}")
    for item in rep.alias_warnings:
        print(f"warning: {one_line(item)}")
    for item in rep.blocked:
        print(f"{prefix}{'BLOCKED':16} {one_line(item)}")
    for item in rep.unsafe:
        print(f"{prefix}{'IGNORED (link)':16} {one_line(item)}  (symlink/junction in the twin - not followed)")
    if rep.blocked:
        print("Blocked files were created by the AI but are not imported: only C sources and known text files "
              "outside hidden folders are accepted. Copy them by hand if you really want them.")
    if rep.review:
        print("Review before building: build / config files changed by the AI: " + one_line(", ".join(rep.review)))
    for item in rep.secret_requests:
        print(f"{prefix}{'secret':16} {one_line(item)}")
    for item in rep.alias_resolved:
        print(f"{prefix}{'alias':16} {one_line(item)}")
    for item in rep.twin_updated:
        print(f"{prefix}{'twin updated':16} {one_line(item)}  (renamed names now have their own aliases)")
    if rep.refused:
        for item in rep.refused:
            print(f"{prefix}{'NOT MERGED':16} {one_line(item)}")
        print("The AI wrote names in DoppelCode's alias style that would come back as the wrong real names:")
        for item in rep.alias_open:
            print(f"  {one_line(item)}")
        print("Each line above is the twin's line. A use of an existing name (a field, a function) is fine: keep "
              "it with --accept. A new thing the AI named in the alias style needs its own name: --rename OLD=new "
              "(e.g. --rename v_0048=nonce). Then run import again. To keep all of them as they are:")
        print(f'  doppel import {in_command(args.project, "PROJECT")} --accept {" ".join(rep.alias_tokens)}'
              + after_command(args.project, "PROJECT"))
        if rep.review_file:
            print(f"  (also in {one_line(rep.review_file)})")
    for item in rep.links:
        print(f"{prefix}{'NOT IMPORTED':16} {one_line(item)}")
    if rep.preview_dir is not None:
        print(f"preview:   {len(rep.preview_files)} file(s) written to {rep.preview_dir} (same relative paths). "
              "Nothing in the project or the twin was changed. Apply with: doppel import <project> "
              "--from-preview <dir> [--only FILE]")
    if not (rep.changed or rep.new or rep.deleted or rep.refused or rep.links):
        print("Nothing to import.")
    return 1 if rep.conflicts or rep.refused or rep.links else 0


def _cmd_discard(proj, args) -> int:
    """import --discard (b12): put the twin back to the twin base; never writes to the project."""
    if args.from_preview or args.preview or args.to or args.apply_deletes or args.rename or args.accept is not None:
        raise DoppelError("--discard takes only --only and --dry-run")
    rep = proj.discard_twin(only=args.only, dry_run=args.dry_run)
    prefix = "(dry run) " if args.dry_run else ""
    for label, items in (("restored", rep.restored), ("removed", rep.removed)):
        for item in items:
            print(f"{prefix}{label:16} {item}")
    for item in rep.refused:
        print(f"{prefix}{'REFUSED':16} {item}")
    for item in rep.unsafe:
        print(f"{prefix}{'IGNORED (link)':16} {item}  (symlink/junction in the twin - not followed)")
    if not (rep.restored or rep.removed or rep.refused):
        print("Nothing to discard: " + ("delete the links named above by hand, then run this again." if rep.unsafe else
                                        "the twin is as DoppelCode wrote it."))
    elif not args.dry_run:
        print("The project was not changed. Run export to bring the twin up to date with it.")
    return 1 if rep.refused else 0


def _missing_where(rep, names) -> str:
    """': a.h, b.h' for a few, else where the full list is."""
    if len(names) <= 5:
        return ": " + ", ".join(sorted(names))
    return f" (list in {rep.missing_file})" if rep.missing_file else ""


def _print_leaks(rep, args) -> None:
    """Leak summary: counts by kind, the top files, then examples (secret values and absolute paths first);
    the full list is in .doppel/leaks.txt, or printed with --leaks-all."""
    from collections import Counter
    from .project import LEAK_KINDS
    if not rep.leaks:
        print("leaks:       none")
        return
    print(f"leaks:       {len(rep.leaks)} line(s)"
          + (f" - full list in {one_line(rep.leaks_file)}" if rep.leaks_file else ""))
    kinds = Counter(k for _, _, items in rep.leak_items for k in {k for k, _ in items})
    print("  by kind:   " + " | ".join(f"{k} {kinds[k]}" for k in LEAK_KINDS if kinds[k]))
    files = Counter(rel for rel, _, _ in rep.leak_items)
    if len(files) > 1:
        top = files.most_common(5)
        print("  top files: " + one_line(", ".join(f"{rel} {n}" for rel, n in top))
              + (f" (+{len(files) - len(top)} more files)" if len(files) > len(top) else ""))
    # lines whose only leak is an author line are shown once per name below, not one by one
    # each line says where it is (code, string, comment, text file, file name): allow the word, or hide
    # strings
    where = getattr(rep, "leak_where", {})
    shown = [f"{leak} [{where.get((rel, n), 'code')}]" for leak, (rel, n, items) in zip(rep.leaks, rep.leak_items)
             if any(k != "author line" for k, _ in items)]
    limit = len(shown) if args.leaks_all else args.max_leaks
    for leak in shown[:limit]:
        print(f"  {one_line(leak)}")
    if len(shown) > limit:
        print(f"  ... {len(shown) - limit} more (--leaks-all, or the file above). Words you accept, such as "
              'a public project name: "leak_allow" in .doppel/config.json')
    if rep.author_lines:
        print(f"  author lines ({sum(map(len, rep.author_lines.values()))}), by name:")
        for who, where in sorted(rep.author_lines.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            print(f"    '{one_line(who)}': {len(where)} line(s), first {one_line(where[0])}")
        print("  To allow these names, add to .doppel/config.json:")
        print('    "leak_allow": ' + one_line(json.dumps(rep.leak_allow_suggestion, ensure_ascii=False)))
        print('  or set "comments": "hide" to replace whole comments in the twin.')
    if rep.source_name_parts:
        fixes = [f'"{k}": "hide"' for k, mode in (("comments", rep.comments_mode), ("strings", rep.strings_mode))
                 if mode and mode != "hide"] or ['"comments": "hide"', '"strings": "hide"']
        where = " or ".join(k for k, mode in (("comments", rep.comments_mode), ("strings", rep.strings_mode))
                            if mode != "hide") or "comments or strings"
        print(f"  {rep.source_name_parts} line(s) of source files have parts of your names in {where} "
              f"('scrub' keeps that text). Fix: {' and '.join(fixes)} in .doppel/config.json, then export again"
              + (" (with strings hidden, the twin may behave differently at runtime)"
                 if rep.strings_mode != "hide" else "")
              + "; or add words that may stay (a public product name) to \"leak_allow\".")
    if rep.build_name_parts:
        print(f"  {rep.build_name_parts} line(s) of build files (Makefile, CMake) use parts of your names. Fix: "
              "'export --build-names rename' (\"build_names\": \"rename\"), or \"leak_allow\" for words that may "
              "stay.")
    if rep.part_leak_words:
        words = list(rep.part_leak_words.items())
        print(f"  name parts by word: {sum(n for _, n in words)} line(s) from {len(words)} word(s): "
              + one_line(", ".join(f"{w} ({n})" for w, n in words[:12])) + (", ..." if len(words) > 12 else ""))
        print("  Words that may stay (a public product name): add to .doppel/config.json:")
        print('    "leak_allow": ' + one_line(json.dumps(rep.part_leak_allow, ensure_ascii=False)))


def _print_part_hints(rep) -> None:
    """Name parts that are common or technical words (0.7.0b10): one line, by word."""
    if rep.part_hint_words:
        words = list(rep.part_hint_words.items())
        print(f"hints:       name parts that are common or technical words, not counted as leaks: "
              + one_line(", ".join(f"{w} ({n})" for w, n in words[:12])) + (", ..." if len(words) > 12 else ""))


def _cmd_check(args) -> int:
    proj = Project(args.project)
    rep = proj.check(compile_check=not args.no_compile, objects=args.objects)
    print("round trip:  "
          + ("OK" if not rep.roundtrip_failures else "FAILED " + one_line(", ".join(rep.roundtrip_failures))))
    _print_leaks(rep, args)
    if rep.left_out:
        print(f"left out:    {len(rep.left_out)} link(s), or file(s) behind one, were not looked at: this is no full "
              "check:")
        for item in rep.left_out:
            print(f"  {one_line(item)}")
    _print_links(proj, 13)
    if rep.seen_before:
        print(f"seen:        {seen_text(rep.seen_before)}")
    for warning in rep.warnings:
        print(f"warning:     {one_line(warning)}")
    if rep.tracking_unknown:
        print("note:        could not tell whether git tracks .doppel/config.json")
    _print_secret_warnings(rep.secret_warnings, args.leaks_all, "warning:  ")
    if rep.secret_hints:
        print(f"hints:       {len(rep.secret_hints)} possible credential(s): a high-entropy value for a password, "
              "secret or token name reaches the twin (shown masked). If it is a real one, remove it from the code or "
              "set \"strings\": \"hide\"; if not, add it to leak_allow")
        for hint in rep.secret_hints[:len(rep.secret_hints) if args.leaks_all else 5]:
            print(f"  {one_line(hint)}")
    if rep.hints:
        shown = len(rep.hints) if args.leaks_all else min(len(rep.hints), 5)
        print(f"hints:       {len(rep.hints)} line(s) spell a renamed name out in prose (comments / strings "
              f"kept by 'scrub'; 'hide' removes them){'' if shown == len(rep.hints) else ', e.g.:'}")
        for hint in rep.hints[:shown]:
            print(f"  {one_line(hint)}")
    _print_part_hints(rep)
    if rep.compiler_hints:
        # a hint only; the exit code does not change
        names = [h.split(" -> ")[0] for h in rep.compiler_hints]
        print(f"hints:       {len(names)} renamed name(s) look compiler-provided (the project never declares them; "
              f"used as a type or spelled like one): {one_line(', '.join(rep.compiler_hints[:10]))}"
              f"{', ...' if len(names) > 10 else ''}. If the compiler or a library header this machine does not have "
              f"provides them, the twin will not compile with it: doppel compiler-names add "
              f"{in_command(args.project, 'PROJECT')} {' '.join(names[:10])}, then export again"
              f"{after_command(args.project, 'PROJECT')}")
    if rep.twin_path_words:
        print(f"hints:       the twin's folder path holds {', '.join(rep.twin_path_words)} (sensitive terms or "
              "parts of the project name); the agent sees this path. Use a neutral folder: \"twin_root\" in "
              ".doppel/config.json (or 'doppel init --twin-root <folder>'); the next export moves the twin there.")
    if rep.kept_name_words:
        words = list(rep.kept_name_words.items())
        names = ", ".join(f"{w} ({n})" for w, n in words[:10]) + (", ..." if len(words) > 10 else "")
        if rep.kept_names_accepted:
            print(f"hints:       file and folder names stay in the twin ({rep.kept_names_why}; accepted): "
                  f"{len(words)} name(s), {rep.kept_name_lines} line(s) - {names}")
        else:
            build = ("the CMake build" if "CMake" in rep.kept_names_why else "the build")
            print(f"file names:  File names kept for {build}: {len(words)} files and folders - the AI sees your "
                  f"file names ({rep.kept_names_why}; {rep.kept_name_lines} line(s): {names})")
            print("  The AI sees these names. They are kept so the project's own build finds its files. Fine for "
                  "this project? Add \"accept_file_names\": true to .doppel/config.json (check then shows one hint "
                  "line). Otherwise rename files whose names say too much, or set \"rename_files\": true if the "
                  "build does not compute file paths. The lines: the leaks file above.")
    if rep.ignore_hint:
        print(f"hints:       {len(rep.ignore_hint)} IDE project or backup file(s) are not ignored "
              f"({', '.join(rep.ignore_hint[:5])}{', ...' if len(rep.ignore_hint) > 5 else ''}): they can hold "
              "absolute paths, toolchain and workspace names, or older code. Add to \"ignore\" in "
              ".doppel/config.json: " + json.dumps(rep.ignore_hint_patterns))
    if rep.unsafe_includes:
        print("compile:     NOT RUN - the twin includes files outside itself (possible attack, e.g. a network "
              "share that would receive your Windows login):")
        for item in rep.unsafe_includes:
            print(f"  {item}")
        for item in rep.not_checked:
            print(f"  NOT CHECKED {one_line(item)}")
    elif args.no_compile:
        pass
    elif not rep.compiler and not (rep.builds or rep.python_checked or rep.python_differ or rep.not_checked):
        print("compile:     skipped (no compiler found)")
    else:
        if rep.compile_stopped:
            # never "0 error(s)": nothing was compiled (the exit code stays the one of files not checked)
            print(f"compile:     NOT RUN - {rep.c_files} C/C++ file(s) not checked by a compiler; the reason is in "
                  f"{rep.compile_stopped} NOT CHECKED line(s) below")
        elif rep.c_files:
            print(f"compile:     {rep.compiled} C/C++ file(s), {len(rep.compile_errors)} twin-only error(s)  "
                  f"[{rep.compiler}]")
        for line in rep.builds:
            print(line)
        for err in rep.compile_errors:
            print(err)
        if rep.compile_errors and proj.cfg.get("build_names") == "rename":
            print('  If the twin fails because build names were renamed (targets, options, -D flags), switch back '
                  'with "build_names": "keep" in .doppel/config.json and export again (check then reports the '
                  'names your build files show).')
        for item in rep.not_checked:
            print(f"  NOT CHECKED {one_line(item)}")
        if rep.not_checked:
            print("  (set compile_flags / javac / csc / node in .doppel/config.json to match your real build, e.g. "
                  '"compile_flags": ["-std=gnu17", "-DMY_DEFINE"])')
        if rep.python_checked or rep.python_differ:
            print(f"python:      {rep.python_checked} file(s) compared as syntax trees, "
                  + ("identical" if not rep.python_differ else "DIFFER"))
            for item in rep.python_differ:
                print(f"  {item}")
        if args.objects and rep.objects_skipped:
            print(f"machine code: not compared ({rep.objects_skipped})")
        elif args.objects and rep.c_files:
            print(f"machine code: {rep.objects_compared} object(s) compared, "
                  f"{'identical' if not rep.objects_differ else 'DIFFER: ' + ', '.join(rep.objects_differ)}")
    return 0 if rep.ok else 1


def _cmd_compiler_names(args) -> int:
    """The project's list of names the compiler provides ("compiler_names"), never renamed."""
    from .config import set_config_value
    from .keepset import COMPILER_PROVIDED
    proj = Project(args.project)
    current = list(proj.cfg.get("compiler_names") or [])
    if args.action == "list":
        print("compiler_names (config): " + (", ".join(current) if current else "(none)"))
        print("built-in (kept when the project never declares them): " + ", ".join(sorted(COMPILER_PROVIDED)))
        return 0
    if not args.names:
        print(f"error: e.g. doppel compiler-names {args.action} PROJECT q15_t acc40_t", file=sys.stderr)
        return 2
    bad = [n for n in args.names if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n)]
    if bad:
        print(f"error: not a C name: {bad[0]!r} (nothing changed)", file=sys.stderr)
        return 2
    changed, unchanged = [], []
    new = list(current)
    for n in dict.fromkeys(args.names):
        if (n in new) == (args.action == "add"):
            unchanged.append(n)
            continue
        changed.append(n)
        if args.action == "add":
            new.append(n)
        else:
            new.remove(n)
    if changed:
        set_config_value(proj.root, "compiler_names", new)
    if args.json:
        sys.stdout.buffer.write((json.dumps({"changed": changed, "unchanged": unchanged}, ensure_ascii=True)
                                 + "\n").encode("ascii"))
        return 0
    for n in changed:
        print(f"{'added' if args.action == 'add' else 'removed'}: {n} (backup: config.json.bak)")
    for n in unchanged:
        print(f"{'already listed' if args.action == 'add' else 'not listed'}: {n} (nothing changed)")
    if changed:
        print("The next export applies it.")
    return 0


def _cmd_withhold(args) -> int:
    proj = Project(args.project)
    if args.action in ("add", "remove"):
        # the CLI owns the config edit (the editor extension calls this)
        if not args.ids:
            print(f"error: e.g. doppel withhold {args.action} PROJECT src/f.c::func dsp/ (a function as FILE::NAME, "
                  "or a file or folder)", file=sys.stderr)
            return 2
        from . import withhold
        res = withhold.edit(proj, args.action, args.ids)
        if args.json:
            sys.stdout.buffer.write((json.dumps(res, ensure_ascii=True) + "\n").encode("ascii"))
            return 0
        done = "added" if args.action == "add" else "removed"
        for c in res["changed"]:
            print(f"{done}: {c['entry']} ({c['key']}; backup: config.json.bak)")
        for c in res["unchanged"]:
            print(f"{'already withheld' if args.action == 'add' else 'not withheld'}: {c['entry']} (nothing changed)")
        if res["strings_hidden"]:
            print('strings:  hidden from the next export (the default once functions or secrets are protected; set '
                  '"strings" in .doppel/config.json to change)')
        if res["changed"]:
            print("The next export applies it.")
        return 0
    if args.action == "purpose":
        if not args.ids:
            print('error: e.g. doppel withhold purpose PROJECT B_0002 "returns (label, confidence)" '
                  '(no text removes it)', file=sys.stderr)
            return 2
        key = proj.set_withheld_purpose(args.ids[0], " ".join(args.ids[1:]))
        print(f"purpose {'set' if args.ids[1:] else 'removed'}: {args.ids[0]} {key}")
        print("The next export lists it in the twin's AGENTS.md (it tells the AI what the function does).")
        return 0
    if args.action == "release":
        if not args.ids:
            print("error: give the ids to release, e.g. 'doppel withhold release PROJECT B_0001'", file=sys.stderr)
            return 2
        for key in proj.release_withheld(args.ids, args.reason or ""):
            print(f"released for the next export: {key} (logged in the exposure ledger)")
        print("Run 'export': the twin gets these bodies for one session; the export after it withholds them again.")
        return 0
    rows = proj.withheld_list()
    if not rows:
        print("No withheld functions (core_functions / core_modules in .doppel/config.json).")
        return 0
    for r in rows:
        print(f"{r['id']}  {r['file']}::{r['symbol']}{'  (released for the next export)' if r['released'] else ''}")
        if r["purpose"]:
            print(f"        purpose: {r['purpose']}")
    return 0


def _cmd_secrets(args) -> int:
    proj = Project(args.project)
    if args.action == "suggest":
        cands = proj.secret_candidates()              # ranked: tables, algorithm constants, thresholds, rest
        if args.json:
            import json
            out = [{"file": c.rel, "function": c.function, "line": c.line, "text": c.text, "rule": c.rule,
                    "symbol": c.symbol or "", "marked": bool(m)}
                   for c, m in sorted(cands, key=lambda cm: (cm[0].rel, cm[0].function, cm[0].line))]
            sys.stdout.buffer.write((json.dumps(out, ensure_ascii=True) + "\n").encode("ascii"))
            return 0
        if not cands:
            print("No candidates found.")
            return 0
        total = len(cands)
        if not args.all and total > args.top:
            from collections import Counter
            per_file = Counter(c.rel for c, _ in cands)
            print(f"{total} candidates in {len(per_file)} file(s). The top {args.top}, ranked (tables first, then "
                  "known algorithm constants, values compared with a variable, the rest); --all for every one.")
            for c, marked in cands[: args.top]:
                fn = f"  {c.function}()" if c.function else ""
                print(f"  {c.rel}:{c.line}{fn}  {c.text}  {c.rule}{'  [' + c.symbol + ']' if c.symbol else ''}"
                      f"{'  (marked)' if marked else ''}")
            print("\nCandidates per file:")
            rows = per_file.most_common()
            for rel, n in rows[:20]:
                print(f"  {n:>5}  {rel}")
            if len(rows) > 20:
                print(f"  ... {len(rows) - 20} more files")
            print('\nTo mark a whole file or function: "secret_files": ["dsp/"], "secret_functions": '
                  '["src/f.c::func"] in .doppel/config.json; single values: "secret_values" / "secret_symbols".')
            return 0
        where = None
        for c, marked in sorted(cands, key=lambda cm: (cm[0].rel, cm[0].function, cm[0].line)):
            # grouped: file, then function, one line per candidate
            if (c.rel, c.function) != where:
                if where is None or where[0] != c.rel:
                    print(f"\n{c.rel}")
                print(f"  {c.function + '()' if c.function else '(file scope)'}")
                where = (c.rel, c.function)
            print(f"    {c.line:>5}: {c.text:<20} {c.rule}{'  [' + c.symbol + ']' if c.symbol else ''}"
                  f"{'  (marked)' if marked else ''}")
        values = sorted({c.text for c, m in cands if not m and c.rule != "known algorithm constant"
                         and not c.text.startswith("table")}, key=lambda t: (len(t), t))
        symbols = sorted({c.symbol for c, m in cands if not m and c.symbol})
        print("\nTo mark them, add to .doppel/config.json (edit the lists first - only what is really secret):")
        print('  "secret_values": [' + ", ".join(f'"{v}"' for v in values) + "],")
        print('  "secret_symbols": [' + ", ".join(f'"{s}"' for s in symbols) + "]")
        users = proj.secret_table_users()
        if users:
            print("\nFunctions that write values of a secret table as literals (hidden in the twin, but the "
                  "code around them may still tell; consider withholding them):")
            for (rel, sym), n in sorted(users.items()):
                print(f"  {rel}::{sym}  ({n} value(s))")
            print('  add to "core_functions" in .doppel/config.json, or tick them in the desktop app\'s '
                  "Withheld functions")
        return 0
    rows = proj.secret_list()
    if not rows:
        print("No secret constants (run export after marking them).")
        return 0
    for r in rows:
        value = r["literal"] if args.show_values else "(hidden - use --show-values)"
        where = f"{r.get('file', '')}:{r.get('line', '')}" if r.get("file") else "(in a comment or string)"
        print(f"{r['alias']}  {r['type']:<6} {where:<40} {value}")
    return 0


def _cmd_report(args) -> int:
    rows = Project(args.project).exposure_report(by=args.by, since=args.since)
    print("Exposure report - what was made available to an AI (not what it read)"
          + (f", since {args.since}" if args.since else ""))
    if not rows:
        print("No functions found.")
        return 0
    if args.by == "function":
        width = max(len(f"{r['file']}:{r['function']}") for r in rows)
        print(f"{'function':<{width}}  sends  first                 last                  via")
        for r in rows:
            print(f"{r['file'] + ':' + r['function']:<{width}}  {r['sends']:>5}  {r['first'] or '-':<20}  "
                  f"{r['last'] or '-':<20}  {r['via']}")
        return 0
    width = max([len(r[args.by]) for r in rows] + [len(args.by)])
    new = any(r.get("not_exported") for r in rows)
    print(f"{args.by:<{width}}  functions  bodies sent  share   bodies withheld  secrets withheld"
          + ("  not exported yet" if new else ""))
    for r in rows:
        print(f"{r[args.by]:<{width}}  {r['functions']:>9}  {r['sent']:>11}  {r['share']:>5.0%}   "
              f"{r['withheld']:>15}  {r['secrets']:>16}" + (f"  {r['not_exported']:>17}" if new else ""))
    before = sum(r.get("withheld_sent_before", 0) for r in rows)
    if before:
        print(f"{before} withheld function(s) were sent by an earlier export (before they were withheld).")
    return 0


def _require_local_absolute(folder: str, what: str) -> Path:
    """A folder path that must be absolute and on this computer (not relative, not a network path). The path to use."""
    from . import places
    try:
        return places.recorded(folder)
    except places.NotHere:
        raise DoppelError(f"{what}: {folder} must be an absolute folder path on this computer (not a relative or "
                          "network path)") from None


def _cmd_trust(args) -> int:
    """b13: the project's .doppel folder can come from someone else; what it names is confirmed here once."""
    from . import trust
    if args.twin:
        # one twin folder the caller showed the user (a set folder from the project's config)
        root = Path(args.project).resolve()
        folder = _require_local_absolute(args.twin, "--twin").resolve()
        trust.remember_twin(root, folder)
        print("Confirmed on this computer (used from now on):")
        print(f"  twin folder: {folder}")
        return 0
    done = trust.confirm(Path(args.project))
    if not done:
        print("Nothing to confirm: the project's config names no tools, flags or twin folder.")
        return 0
    print("Confirmed on this computer (used from now on; a changed value is asked about again):")
    for line in done:
        print(f"  {line}")
    return 0


def _cmd_lookup(args) -> int:
    lines = lookup(Project(args.project), args.name)
    print("\n".join(lines) if lines else f"{args.name}: not in vault")
    return 0 if lines else 1


def _cmd_translate(args) -> int:
    """Exit 0: no warnings; 3: warnings (printed to stderr, or in the JSON); 2: an error. Information (a common
    English word that is part of a real name) is printed too, but alone it exits 0."""
    import json
    from .prompt import PromptTranslator
    # 0.7.0b14 (working set): a project folder or a set file, never both
    if args.set and args.project:
        raise DoppelError("give a project folder or --set SET_FILE, not both")
    if not args.set and not args.project:
        raise DoppelError("translate needs a project folder or --set SET_FILE")
    if not args.set and (args.prefer is not None or args.choose):
        raise DoppelError("--prefer and --choose work with --set only")
    choose = _parse_choose(args.choose or [])
    if args.stream:
        return _translate_stream(args)
    if args.text is not None:
        text = args.text
    elif args.file:
        try:
            text = Path(args.file).read_bytes().decode("utf-8-sig", errors="replace")
        except OSError as e:
            raise DoppelError(f"cannot read {args.file}: {e.strerror or e}")
    else:
        text = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    if args.set:
        from .workset import SetTranslator
        st = SetTranslator.from_file(args.set)
        res = st.to_twin(text, args.prefer, choose) if args.to_twin else st.to_original(text)
    else:
        pt = PromptTranslator(Project(args.project))
        res = pt.to_twin(text) if args.to_twin else pt.to_original(text)
    out = sys.stdout.buffer
    if args.json:
        # ASCII only: the caller's console code page never matters
        out.write((json.dumps(res.to_json(), ensure_ascii=True, indent=1) + "\n").encode("ascii"))
    else:
        out.write(res.text.encode("utf-8"))
        if res.text and not res.text.endswith("\n"):
            out.write(b"\n")
        for w in res.warnings:
            sys.stderr.write(f"{w.severity}: line {w.line}, column {w.column}: {w.kind.replace('_', ' ')}: "
                             f"{w.text!r} - {w.detail}\n")
    out.flush()
    return 3 if res.leaks else 0


def _parse_choose(items: list[str]) -> dict[str, int]:
    """--choose NAME=N (repeatable): the answers to "Which project?"."""
    out: dict[str, int] = {}
    for item in items:
        name, eq, n = item.rpartition("=")
        if not eq or not name or not n.isdigit() or int(n) < 1:
            raise DoppelError(f"--choose takes NAME=N (a name and its project number), not {item!r}")
        out[name] = int(n)
    return out


def _translate_stream(args) -> int:
    """``translate --to-original --stream``: a filter for a running AI agent's output. Reads stdin line by line
    (UTF-8, undecodable bytes replaced), writes each line translated back to the real names as soon as it is
    complete (UTF-8, flushed after every line), and ends with exit code 0 at the end of the input. Line ends are
    kept as they came; a last line without a line end is translated at the end of the input. The mapping is read
    once and stays in this process. Warnings are not printed: the output is the agent's text, nothing else."""
    from .prompt import PromptTranslator
    if not args.to_original:
        raise DoppelError("--stream works with --to-original only")
    if args.text is not None or args.file or args.json:
        raise DoppelError("--stream reads stdin and writes plain text: it takes no --text, --file or --json")
    if args.set:
        # 0.7.0b14 (working set): every member's mapping, and the lines' state (a code fence keeps its project)
        from .workset import SetTranslator
        st = SetTranslator.from_file(args.set)
        for m in st.members:
            m.pt.rtr
        back = st.back_lines().line
    else:
        pt = PromptTranslator(Project(args.project))
        pt.rtr                                          # load the mapping before the first line arrives
        back = lambda s: pt.to_original(s).text         # noqa: E731
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    first = True
    try:
        while True:
            raw = inp.readline()
            if not raw:
                break
            if first and raw.startswith(b"\xef\xbb\xbf"):
                raw = raw[3:]
            first = False
            out.write(back(raw.decode("utf-8", errors="replace")).encode("utf-8"))
            out.flush()
    except BrokenPipeError:                             # the reader went away: nothing left to do
        try:                                            # no second error when Python flushes stdout at exit
            os.dup2(os.open(os.devnull, os.O_WRONLY), out.fileno())
        except (OSError, ValueError, io.UnsupportedOperation):
            pass
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="doppel", description="Create a private twin of a code project for AI agents, and sync edits back.")
    from . import __version__
    ap.add_argument("--version", action="version", version=f"DoppelCode {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="write a default .doppel/config.json")
    p.add_argument("project")
    p.add_argument("--twin-root", help="a neutral folder for new twins (twin_<hash> inside it): the agent sees the "
                                       "twin's path. Saved in .doppel/config.json as twin_root")
    p.add_argument("--restore", action="store_true",
                   help="put back the config this project had before (.doppel.bak/config.json, "
                        ".doppel/config.json.bak, or the copy export keeps)")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("export", help="create or refresh the twin")
    p.add_argument("project")
    p.add_argument("--out", help="twin folder (default: twin_dir or twin_root from .doppel/config.json, then the "
                                 "folder the last export used, then <parent>/twin_<hash>)")
    p.add_argument("--force", action="store_true", help="overwrite un-imported twin changes")
    p.add_argument("--data", choices=DATA_MODES,
                   help="copy: put the data files the code reads (named in strings, or in folders named in "
                        "strings) into the twin under their aliases. Saved in .doppel/config.json")
    p.add_argument("--strings", choices=STRING_MODES,
                   help="hide: replace string literals by ids, keeping format specifiers; scrub: only names; "
                        "keep. Saved in .doppel/config.json")
    p.add_argument("--comments", choices=COMMENT_MODES,
                   help="hide: replace whole comments by placeholders; scrub: only names; keep. Saved in "
                        ".doppel/config.json")
    p.add_argument("--allow-over-budget", action="store_true",
                   help="export even if a folder goes over its exposure_budget (recorded in the ledger)")
    p.add_argument("--build-names", choices=BUILD_NAME_MODES,
                   help="rename: also rename words in Makefile / CMake files made of the project's name parts "
                        "(TARGET := falcon_selftest -> w_0001; the build then produces a renamed binary). "
                        "Default keep. Saved in .doppel/config.json")
    p.add_argument("--name-space", type=_name_space, metavar="N",
                   help="the project's number in a working set (1-999): every twin name carries it (fn_2_0004), so "
                        "no two projects of the set share a twin name; 0 removes it. Kept in the vault: later exports "
                        "without this option keep it")
    p.add_argument("--out-from-config", action="store_true",
                   help="the --out folder was taken from the project's config (for example a working-set folder "
                        "from twin_root), not chosen by the user: it must be absolute, and it is written only when "
                        "it is this project's twin or was confirmed with 'doppel trust PROJECT --twin DIR'")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("import", help="restore twin edits into the original project")
    p.add_argument("project")
    p.add_argument("--to", help="write restored files to this folder instead of the project")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--preview", metavar="DIR",
                   help="write the merged files to DIR (same relative paths) and change nothing in the project")
    p.add_argument("--from-preview", metavar="DIR",
                   help="apply a preview made with --preview DIR; refused if the twin or the original changed since")
    p.add_argument("--only", action="append", metavar="FILE",
                   help="with --from-preview: apply only this file (path in the project; repeat for more); "
                        "with --discard: discard only this file (project or twin path)")
    p.add_argument("--discard", action="store_true",
                   help="reject the AI's changes: twin files go back to the copy export wrote (hash-checked); "
                        "files it created are deleted. Never writes to the project. With --dry-run: list only")
    p.add_argument("--apply-deletes", action="store_true", help="delete originals whose twin file was deleted")
    p.add_argument("--rename", action="append", metavar="OLD=new",
                   help="give an alias the AI coined a real name (repeatable): --rename v_0048=nonce, "
                        "--rename \"str_0013=Decrypt failed\"")
    p.add_argument("--accept", nargs="*", metavar="OLD",
                   help="keep these flagged aliases as they are (a known alias keeps its vault meaning); "
                        "without names: accept every finding")
    p.set_defaults(func=_cmd_import)

    p = sub.add_parser("check", help="round trip, leak scan and compile check")
    p.add_argument("project")
    p.add_argument("--no-compile", action="store_true")
    p.add_argument("--objects", action="store_true", help="also compare generated machine code (.text)")
    p.add_argument("--max-leaks", type=int, default=30, help="example leak lines to print (default 30)")
    p.add_argument("--leaks-all", action="store_true", help="print every leak and hint line")
    p.set_defaults(func=_cmd_check)

    p = sub.add_parser("report", help="exposure report: which function bodies were made available to an AI")
    p.add_argument("project")
    p.add_argument("--by", choices=("folder", "file", "function"), default="folder")
    p.add_argument("--since", help="only events from this date on (YYYY-MM-DD)")
    p.set_defaults(func=_cmd_report)

    p = sub.add_parser("secrets", help="secret constants: suggest candidates, or list the marked ones")
    p.add_argument("action", choices=("suggest", "list"))
    p.add_argument("project")
    p.add_argument("--show-values", action="store_true", help="list: also print the real values")
    p.add_argument("--all", action="store_true", help="suggest: every candidate, grouped by file and function")
    p.add_argument("--top", type=int, default=50, help="suggest: how many ranked candidates to show (default 50)")
    p.add_argument("--json", action="store_true", help="suggest: every candidate as JSON (file, function, line, "
                   "text, rule, symbol, marked), for the editor extension")
    p.set_defaults(func=_cmd_secrets)

    p = sub.add_parser("withhold", help="withheld functions: add or remove them, list them, release some for one "
                                         "export, or give one a purpose line for the AI")
    p.add_argument("action", choices=("list", "add", "remove", "release", "purpose"))
    p.add_argument("project")
    p.add_argument("ids", nargs="*", help="add / remove: functions as FILE::NAME (FILE::Class for every method), or "
                                          "files and folders; release: B_ ids (see 'list'); purpose: one B_ id, "
                                          "then the text")
    p.add_argument("--reason", help="release: why (kept in the exposure ledger)")
    p.add_argument("--json", action="store_true",
                   help="add / remove: print {changed, unchanged, strings_hidden} as JSON")
    p.set_defaults(func=_cmd_withhold)

    p = sub.add_parser("compiler-names", help="names the compiler itself provides (fixed-point types, ...): never "
                                               "renamed; add or remove them, or list them")
    p.add_argument("action", choices=("list", "add", "remove"))
    p.add_argument("project")
    p.add_argument("names", nargs="*", help="add / remove: C names, e.g. q15_t")
    p.add_argument("--json", action="store_true", help="add / remove: print {changed, unchanged} as JSON")
    p.set_defaults(func=_cmd_compiler_names)

    p = sub.add_parser("trust", help="confirm the tools, flags and twin folder this project's .doppel folder names, "
                                      "once on this computer (they are used only after that)")
    p.add_argument("project")
    p.add_argument("--twin", metavar="DIR",
                   help="confirm only this twin folder (an absolute path), for example a working-set folder the "
                        "project's config names; used with 'export --out DIR --out-from-config'")
    p.set_defaults(func=_cmd_trust)

    p = sub.add_parser("lookup", help="translate a name in either direction")
    p.add_argument("project")
    p.add_argument("name")
    p.set_defaults(func=_cmd_lookup)

    p = sub.add_parser("translate", help="translate a request to the AI to the twin's names (with a leak check), "
                                          "or the AI's reply back to the real names; writes nothing")
    p.add_argument("project", nargs="?", help="the project folder (or --set for a working set)")
    p.add_argument("--set", metavar="SET_FILE",
                   help="a working set: one request across several projects, each with its own vault (a JSON file "
                        "with members [{n, root}]; their twins are project_N folders). Paths get their project_N "
                        "subfolder; a name two projects map differently is marked, never guessed")
    p.add_argument("--prefer", type=int, metavar="N",
                   help="with --set: a name two projects have means project_N's (the request refers to it)")
    p.add_argument("--choose", action="append", metavar="NAME=N",
                   help="with --set: NAME means project_N's (the answer to \"Which project?\"; repeat for more)")
    way = p.add_mutually_exclusive_group(required=True)
    way.add_argument("--to-twin", action="store_true", help="real names -> twin names, and warn about leaks")
    way.add_argument("--to-original", action="store_true", help="twin names -> real names")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--text", help="the text (default: read from stdin)")
    src.add_argument("--file", help="read the text from this file (UTF-8)")
    p.add_argument("--json", action="store_true",
                   help="print JSON: text, replacements (from, to, count), warnings (kind, text, position, line, "
                        "column)")
    p.add_argument("--stream", action="store_true",
                   help="with --to-original: translate stdin line by line until it ends, flushing each line "
                        "(for an AI agent's live output)")
    p.set_defaults(func=_cmd_translate)

    args = ap.parse_args(argv)
    project = getattr(args, "project", None)
    # the project folder must exist and be a folder: one line, never a traceback, and nothing is
    # created (a pasted path with "<" and ">" around it, resolved under the current folder, made .doppel there)
    if project is not None:
        why = _project_folder_problem(project)
        if why:
            print(f"error: {why}: {project}", file=sys.stderr)
            return 2
        try:
            look_at_state(Path(project).resolve())
        except DoppelError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
    if project and both_state_dirs(Path(project).resolve()):
        used = state_dir_name(Path(project).resolve())
        print(f"warning: this project has both .doppel and .cobf; DoppelCode uses {used}"
              f"{' (it has the vault)' if (Path(project).resolve() / used / 'vault.json').is_file() else ''}. "
              "Keep one: move what you need into .doppel and delete .cobf.", file=sys.stderr)
    elif project and state_dir_name(Path(project).resolve()) == LEGACY_STATE_DIR:
        print("note: this project still uses the .cobf folder from before the rename; DoppelCode reads it as it is. "
              "Rename it to .doppel (same content) when convenient: 'ren .cobf .doppel' (Windows) or "
              "'mv .cobf .doppel'.", file=sys.stderr)
    try:
        return args.func(args)
    except DoppelError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        # a file system error (a locked file, a path the system refuses): one line, not a traceback
        print(f"error: {e.strerror or e}{f': {e.filename}' if getattr(e, 'filename', None) else ''}", file=sys.stderr)
        return 2


def _project_folder_problem(project: str) -> str | None:
    """Why `project` is not a project folder ("project folder not found", "not a folder"), or None."""
    try:
        p = Path(project)
        if not p.exists():
            return "project folder not found"
        if not p.is_dir():
            return "not a folder"
    except (OSError, ValueError):
        return "project folder not found"              # characters the file system does not allow
    return None



if __name__ == "__main__":
    sys.exit(main())
