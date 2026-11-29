"""Command line: python -m doppelcode <command> <project> ..."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import (BUILD_NAME_MODES, COMMENT_MODES, DATA_MODES, LEGACY_STATE_DIR, STRING_MODES, set_config_value,
                     state_dir_name, write_default_config)
from .project import DoppelError, Project, lookup


def _cmd_init(args) -> int:
    path = write_default_config(Path(args.project).resolve())
    print(f"config: {path}")
    return 0


def _cmd_export(args) -> int:
    if args.comments:
        set_config_value(Path(args.project).resolve(), "comments", args.comments)
    if args.strings:
        set_config_value(Path(args.project).resolve(), "strings", args.strings)
    if args.data:
        set_config_value(Path(args.project).resolve(), "data_files", args.data)
    if args.build_names:
        set_config_value(Path(args.project).resolve(), "build_names", args.build_names)
    proj = Project(args.project, args.out)
    rep = proj.export(force=args.force, allow_over_budget=args.allow_over_budget)
    print(f"twin:      {rep.twin}")
    for note in proj.auto_notes:
        print(f"note:      {note}")
    print(f"files:     {len(rep.files)} written, {len(rep.skipped)} skipped (not copied)")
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
    if args.only and not args.from_preview:
        raise DoppelError("--only needs --from-preview DIR")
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
            print(f"{prefix}{label:16} {item}")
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
        print(f"comments:  {item} the AI left out of its rewrite, put back")
    for item in rep.encoding_kept:
        print(f"encoding:  {item}")
    for item in rep.alias_warnings:
        print(f"warning: {item}")
    for item in rep.blocked:
        print(f"{prefix}{'BLOCKED':16} {item}")
    for item in rep.unsafe:
        print(f"{prefix}{'IGNORED (link)':16} {item}  (symlink/junction in the twin - not followed)")
    if rep.blocked:
        print("Blocked files were created by the AI but are not imported: only C sources and known text files "
              "outside hidden folders are accepted. Copy them by hand if you really want them.")
    if rep.review:
        print("Review before building: build / config files changed by the AI: " + ", ".join(rep.review))
    for item in rep.secret_requests:
        print(f"{prefix}{'secret':16} {item}")
    for item in rep.alias_resolved:
        print(f"{prefix}{'alias':16} {item}")
    for item in rep.twin_updated:
        print(f"{prefix}{'twin updated':16} {item}  (renamed names now have their own aliases)")
    if rep.refused:
        for item in rep.refused:
            print(f"{prefix}{'NOT MERGED':16} {item}")
        print("The AI wrote names in DoppelCode's alias style that would come back as the wrong real names:")
        for item in rep.alias_open:
            print(f"  {item}")
        print("Give each one a real name with --rename OLD=new (e.g. --rename v_0048=nonce), keep it with "
              "--accept OLD, or accept all with --accept, then run import again."
              + (f" Saved to {rep.review_file}" if rep.review_file else ""))
    if rep.preview_dir is not None:
        print(f"preview:   {len(rep.preview_files)} file(s) written to {rep.preview_dir} (same relative paths). "
              "Nothing in the project or the twin was changed. Apply with: doppel import <project> "
              "--from-preview <dir> [--only FILE]")
    if not (rep.changed or rep.new or rep.deleted or rep.refused):
        print("Nothing to import.")
    return 1 if rep.conflicts or rep.refused else 0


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
    print(f"leaks:       {len(rep.leaks)} line(s)" + (f" - full list in {rep.leaks_file}" if rep.leaks_file else ""))
    kinds = Counter(k for _, _, items in rep.leak_items for k in {k for k, _ in items})
    print("  by kind:   " + " | ".join(f"{k} {kinds[k]}" for k in LEAK_KINDS if kinds[k]))
    files = Counter(rel for rel, _, _ in rep.leak_items)
    if len(files) > 1:
        top = files.most_common(5)
        print("  top files: " + ", ".join(f"{rel} {n}" for rel, n in top)
              + (f" (+{len(files) - len(top)} more files)" if len(files) > len(top) else ""))
    limit = len(rep.leaks) if args.leaks_all else args.max_leaks
    for leak in rep.leaks[:limit]:
        print(f"  {leak}")
    if len(rep.leaks) > limit:
        print(f"  ... {len(rep.leaks) - limit} more (--leaks-all, or the file above). Words you accept, such as "
              'a public project name: "leak_allow" in .doppel/config.json')


def _cmd_check(args) -> int:
    proj = Project(args.project)
    rep = proj.check(compile_check=not args.no_compile, objects=args.objects)
    print(f"round trip:  {'OK' if not rep.roundtrip_failures else 'FAILED ' + ', '.join(rep.roundtrip_failures)}")
    _print_leaks(rep, args)
    for warning in rep.warnings:
        print(f"warning:     {warning}")
    if rep.hints:
        shown = len(rep.hints) if args.leaks_all else min(len(rep.hints), 5)
        print(f"hints:       {len(rep.hints)} line(s) spell a renamed name out in prose (comments / strings "
              f"kept by 'scrub'; 'hide' removes them){'' if shown == len(rep.hints) else ', e.g.:'}")
        for hint in rep.hints[:shown]:
            print(f"  {hint}")
    if rep.unsafe_includes:
        print("compile:     NOT RUN - the twin includes files outside itself (possible attack, e.g. a network "
              "share that would receive your Windows login):")
        for item in rep.unsafe_includes:
            print(f"  {item}")
    elif args.no_compile:
        pass
    elif not rep.compiler and not (rep.builds or rep.python_checked or rep.python_differ or rep.not_checked):
        print("compile:     skipped (no compiler found)")
    else:
        if rep.c_files:
            print(f"compile:     {rep.compiled} C/C++ file(s), {len(rep.compile_errors)} twin-only error(s)  "
                  f"[{rep.compiler}]")
        for line in rep.builds:
            print(line)
        for err in rep.compile_errors:
            print(err)
        for item in rep.not_checked:
            print(f"  NOT CHECKED {item}")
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


def _cmd_withhold(args) -> int:
    proj = Project(args.project)
    if args.action == "purpose":
        if not args.ids:
            print('error: e.g. doppel withhold purpose PROJECT B_0002 "returns (gender, confidence)" '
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
    print(f"{args.by:<{width}}  functions  bodies sent  share   bodies withheld  secrets withheld")
    for r in rows:
        print(f"{r[args.by]:<{width}}  {r['functions']:>9}  {r['sent']:>11}  {r['share']:>5.0%}   "
              f"{r['withheld']:>15}  {r['secrets']:>16}")
    return 0


def _cmd_lookup(args) -> int:
    lines = lookup(Project(args.project), args.name)
    print("\n".join(lines) if lines else f"{args.name}: not in vault")
    return 0 if lines else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="doppel", description="Create an obfuscated twin of a code project for AI agents, and sync edits back.")
    from . import __version__
    ap.add_argument("--version", action="version", version=f"DoppelCode {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="write a default .doppel/config.json")
    p.add_argument("project")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("export", help="create or refresh the obfuscated twin")
    p.add_argument("project")
    p.add_argument("--out", help="twin folder (default: remembered, or <parent>/obf_<hash>)")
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
                   help="with --from-preview: apply only this file (path in the project; repeat for more)")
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
    p.set_defaults(func=_cmd_secrets)

    p = sub.add_parser("withhold", help="withheld functions: list them, release some for one export, or "
                                         "give one a purpose line for the AI")
    p.add_argument("action", choices=("list", "release", "purpose"))
    p.add_argument("project")
    p.add_argument("ids", nargs="*", help="release: B_ ids (see 'list'); purpose: one B_ id, then the text")
    p.add_argument("--reason", help="release: why (kept in the exposure ledger)")
    p.set_defaults(func=_cmd_withhold)

    p = sub.add_parser("lookup", help="translate a name in either direction")
    p.add_argument("project")
    p.add_argument("name")
    p.set_defaults(func=_cmd_lookup)

    args = ap.parse_args(argv)
    project = getattr(args, "project", None)
    if project and state_dir_name(Path(project).resolve()) == LEGACY_STATE_DIR:
        print("note: this project still uses the .cobf folder from before the rename; DoppelCode reads it as it is. "
              "Rename it to .doppel (same content) when convenient: 'ren .cobf .doppel' (Windows) or "
              "'mv .cobf .doppel'.", file=sys.stderr)
    try:
        return args.func(args)
    except DoppelError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2



if __name__ == "__main__":
    sys.exit(main())
