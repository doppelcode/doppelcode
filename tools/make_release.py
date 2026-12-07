"""Build the public release folder of DoppelCode (no git history) and scan it for private content.

    python tools/make_release.py [--out DIR]

Takes the files git knows in this folder (tracked, plus new files that are not ignored), leaves out the
private and generated parts (pilot material, workspaces, large-project tests, internal docs, vaults, twins,
caches), copies the rest to DIR (default: release/doppelcode-<version>, git-ignored) and greps every copied text file
for names, paths, e-mail addresses and tokens that must not be published. Exit code 1 if anything is found.

What stays out of the public release, and why:
  pilot/             pilot material: copies of real projects, prompts and answers with local paths
  WS/                local editor workspaces
  BigProjectsTests/  large-project test copies, twins, builds and virtual environments
  docs/              internal plans and handoffs, except the files in DOCS_PUBLIC (an allow-list: a file added
                     to docs/ later stays out until it is listed there)
  .doppel/, .cobf/, obf_*/   DoppelCode state (vaults hold real names; .cobf is the old name) and twins
  build/, dist/, *.egg-info, __pycache__   packaging and cache output
  tools/ai_session_sim.py                  needs msgobf (the message tool), which the release does not contain
  tools/model_tests.py, tests/test_model_tests.py   the multi-model and token-cost test harness: runs on the
                                           local copy of a large codec and on model accounts (internal testing)
  tests/test_pilot_acceptance.py           acceptance runs on copies of the owner's pilot projects (names their
                                           symbols and values)

The private names to search for (people, companies, local drives) are read from --terms, a file kept outside
the repository, so this script itself can be published.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# never published: pilot material (copies of real projects), local workspaces, large-project tests, internal
# docs (plans, handoffs, pricing), DoppelCode state (.doppel, the old .cobf) and twins, caches, packaging output
EXCLUDE = ["pilot/*", "WS/*", "BigProjectsTests/*", "docs/*", "*/.doppel/*", ".doppel/*", "*/.cobf/*", ".cobf/*", "obf_*/*", "*/obf_*/*",
           "*__pycache__*", "*.pyc", "build/*", "dist/*", "*.egg-info/*", "release/*", "tools/ai_session_sim.py",
           "tools/model_tests.py", "tests/test_model_tests.py", "tests/test_pilot_acceptance.py"]

# The only files under docs/ that are released (the README shows them). Everything else in docs/ stays out, so
# a file added there later cannot go public by accident: list it here on purpose.
DOCS_PUBLIC = {"docs/before_after.png"}

# What must not appear in the release. The private names and paths (people, companies, local drives) are kept
# OUTSIDE the repository, one per line, in --terms (default: ../.md/release_private_terms.txt), so this script
# can be published without listing them. The generic checks below always run.
DEFAULT_TERMS = ROOT.parent / ".md" / "release_private_terms.txt"
GENERIC_RES = [
    (re.compile(r"[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s\"']+", re.I), "local user folder"),
    (re.compile(r"/(?:home|Users)/[A-Za-z0-9_.-]+/"), "local user folder"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}"), "e-mail address"),
    (re.compile(r"\b(?:ghp_|gho_|github_pat_|sk-[A-Za-z0-9]|xox[bpas]-|AKIA)[A-Za-z0-9_\-]{8,}"), "token"),
    (re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|password|token)\s*[:=]\s*[\"'][A-Za-z0-9_\-]{12,}[\"']"),
     "credential"),
]
# allowed on purpose: placeholders, example addresses and the fictional user "root" in tests, ".svn" (the
# Subversion folder in the default ignore list, a tool name)
ALLOW = re.compile(r"<[A-Z_]+>|@example\.(?:com|org)|noreply@|user@host|/home/root/|(?<![\w])\.svn\b")


# the public repository's .gitignore (the working one names private folders)
RELEASE_GITIGNORE = """__pycache__/
*.pyc
samples/**/build/

# DoppelCode state and twins from local runs
.doppel/
.cobf/
obf_*/

# packaging output
/build/
/dist/
*.egg-info/
"""

# public contact addresses that the release names on purpose (COMMERCIAL.md, SECURITY.md)
PUBLIC_CONTACTS = ("doppelcode.license@gmail.com",)


def private_res(terms_file: Path) -> list:
    if not terms_file.is_file():
        return []
    terms = [t.strip() for t in terms_file.read_text(encoding="utf-8").splitlines()
             if t.strip() and not t.startswith("#")]
    return [(re.compile(re.escape(t) if not t.isalnum() else r"\b%s\b" % re.escape(t), re.I), "private term")
            for t in terms]


def files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    return sorted(f for f in out if (ROOT / f).is_file()
                  and (f in DOCS_PUBLIC or not any(fnmatch.fnmatch(f, p) for p in EXCLUDE)))


def scan(root: Path, patterns: list) -> list[str]:
    hits = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() in (".png", ".ico", ".bin", ".dat", ".wav", ".flac"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = p.relative_to(root).as_posix()
        for i, line in enumerate(text.splitlines(), 1):
            if p.name == "LICENSE" and line.startswith("Required Notice:"):
                continue            # the licensor's notice names the licensor on purpose (PolyForm "Notices")
            clean = ALLOW.sub("", line)
            for contact in PUBLIC_CONTACTS:
                clean = clean.replace(contact, "")
            for rx, kind in patterns:
                m = rx.search(clean)
                if m:
                    shown = m.group(0)[:60] if kind != "private term" else "(term from the private list)"
                    hits.append(f"{rel}:{i}: {kind}: {shown}")
    return hits


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from doppelcode import __version__
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "release" / f"doppelcode-{__version__}")
    ap.add_argument("--terms", type=Path, default=DEFAULT_TERMS,
                    help="private names / paths to search for, one per line (kept outside the repository)")
    args = ap.parse_args()
    private = private_res(args.terms)
    out = args.out.resolve()
    if out.exists():
        shutil.rmtree(out)
    chosen = files()
    for rel in chosen:
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    (out / ".gitignore").write_text(RELEASE_GITIGNORE, encoding="utf-8")     # without the private folder names
    hits = scan(out, GENERIC_RES + private)
    print(f"release: {out} ({len(chosen)} files, DoppelCode {__version__})")
    print(f"private terms: {len(private)} from {args.terms}" if private else
          f"private terms: NONE ({args.terms} not found) - only the generic checks ran")
    if hits:
        print(f"PRIVATE CONTENT FOUND ({len(hits)} line(s)):")
        print("\n".join(f"  {h}" for h in hits))
        return 1
    print("scan: clean (private terms, local user folders, e-mail addresses, tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
