"""Compilers for Java, C# and JavaScript / TypeScript, used by `check`.

The rule is the same as for C: the original is built first; when the original does not build with the
tool found here, its files are reported NOT CHECKED (with the reason) - only an error that the twin has
and the original does not counts as a twin error. The twin's code is never run: javac runs without
annotation processors, csc without analyzers, and JS / TS is only compiled (syntax), not executed.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .trust import which as _which      # b13: the search path only, never the current folder

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Tool:
    name: str                          # shown in the report, e.g. "javac 21.0.11"
    cmd: list[str]                     # program and fixed arguments
    env: dict | None = None
    kind: str = ""                     # csc: "roslyn" | "dotnet" | "framework"
    refs: list[str] = field(default_factory=list)   # csc on the .NET SDK: reference assemblies


def _run(cmd: list[str], env: dict | None = None, cwd: Path | None = None,
         timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                          cwd=cwd, timeout=timeout, creationflags=NO_WINDOW)


def _existing(cands) -> list[str]:
    out = []
    for c in cands:
        if c and Path(c).is_file() and str(c) not in out:
            out.append(str(c))
    return out


def _globs(patterns: list[str]) -> list[str]:
    found = []
    for pat in patterns:
        found += sorted(glob.glob(pat), reverse=True)      # newest version first
    return found


# ---------------------------------------------------------------------------------------------- Java
def find_javac(configured: str | None = None) -> Tool | None:
    home = Path.home()
    cands = [configured] if configured else []
    cands.append(_which("javac"))
    if os.environ.get("JAVA_HOME"):
        cands += [Path(os.environ["JAVA_HOME"]) / "bin" / "javac.exe", Path(os.environ["JAVA_HOME"]) / "bin" / "javac"]
    cands += _globs([str(home / ".jdks" / "*" / "bin" / "javac.exe"),
                     r"C:\Program Files\Java\*\bin\javac.exe",
                     r"C:\Program Files\Eclipse Adoptium\*\bin\javac.exe",
                     r"C:\Program Files\Microsoft\jdk-*\bin\javac.exe",
                     r"C:\Program Files\Zulu\*\bin\javac.exe",
                     r"C:\Program Files\Android\Android Studio\jbr\bin\javac.exe"])
    for path in _existing(cands):
        try:
            p = _run([path, "-version"], timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode == 0:
            return Tool((p.stdout + p.stderr).strip() or "javac", [path])
    return None


# ------------------------------------------------------------------------------------------------ C#
def find_csc(configured: str | None = None) -> Tool | None:
    if configured:
        return Tool("csc", [configured], kind="roslyn" if "roslyn" in configured.lower() else "framework") \
            if Path(configured).is_file() else None
    # 1. The IDE build tools: Roslyn csc.exe (modern C#, targets .NET Framework).
    for path in _existing(_globs([r"C:\Program Files\Microsoft Visual Studio\*\*\MSBuild\Current\Bin\Roslyn\csc.exe",
                                  r"C:\Program Files (x86)\Microsoft Visual Studio\*\*\MSBuild\Current\Bin\Roslyn\csc.exe"])):
        return Tool("csc (IDE build tools)", [path], kind="roslyn")
    # 2. .NET SDK: dotnet + sdk/<v>/Roslyn/bincore/csc.dll with the reference pack's assemblies.
    dotnet = _existing([_which("dotnet"), r"C:\Program Files\dotnet\dotnet.exe",
                        str(Path.home() / ".dotnet" / "dotnet.exe")])
    if dotnet:
        root = Path(dotnet[0]).resolve().parent
        cscs = _globs([str(root / "sdk" / "*" / "Roslyn" / "bincore" / "csc.dll")])
        packs = _globs([str(root / "packs" / "Microsoft.NETCore.App.Ref" / "*" / "ref" / "net*")])
        if cscs and packs:
            refs = sorted(glob.glob(str(Path(packs[0]) / "*.dll")))
            return Tool("csc (.NET SDK " + Path(cscs[0]).parents[2].name + ")", [dotnet[0], cscs[0]],
                        kind="dotnet", refs=refs)
    # 3. .NET Framework csc: always on Windows, but only C# 5 (no $"", =>, using var ...).
    for path in _existing([_which("csc"), r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
                           r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"]):
        return Tool("csc (.NET Framework 4, C# 5 only)", [path], kind="framework")
    return None


# ------------------------------------------------------------------------------------ JavaScript / TS
def find_node(configured: str | None = None) -> Tool | None:
    cands = [configured] if configured else []
    cands += [_which("node"), r"C:\Program Files\nodejs\node.exe"]
    for path in _existing(cands):
        return Tool("node", [path])
    # The editor ships a JS runtime; ELECTRON_RUN_AS_NODE makes its program behave as plain node.
    local = os.environ.get("LOCALAPPDATA", "")
    for path in _existing([os.path.join(local, "Programs", "Microsoft VS Code", "Code.exe"),
                           r"C:\Program Files\Microsoft VS Code\Code.exe"]):
        env = dict(os.environ, ELECTRON_RUN_AS_NODE="1")
        return Tool("node (the editor's runtime)", [path], env=env)
    return None


_NODE_CHECK = r"""
const fs = require('fs'), vm = require('vm'), mod = require('module');
process.removeAllListeners('warning');
const out = {};
for (const f of JSON.parse(fs.readFileSync(process.argv[process.argv.length - 1], 'utf8'))) {
  let err = null;
  try {
    let src = fs.readFileSync(f, 'utf8');
    if (/\.[cm]?tsx?$/i.test(f)) {
      if (typeof mod.stripTypeScriptTypes !== 'function') throw new Error('NOTS this Node cannot read TypeScript');
      src = mod.stripTypeScriptTypes(src, { mode: 'strip' });
    }
    try { new vm.Script(mod.wrap(src), { filename: f }); }
    catch (e) {
      if (!(e instanceof SyntaxError) || typeof vm.SourceTextModule !== 'function') throw e;
      new vm.SourceTextModule(src, { identifier: f });          // ES module (import / export)
    }
  } catch (e) {
    const where = String(e && e.stack || '').split('\n').find(l => l.includes(f)) || '';
    const m = where.match(/:(\d+)/);
    err = (e && e.message || String(e)) + (m ? ' (line ' + m[1] + ')' : '');
  }
  out[f] = err;
}
process.stdout.write(JSON.stringify(out));
"""


def node_syntax(tool: Tool, files: list[Path], workdir: Path) -> dict[str, str | None]:
    """{path: None (ok) or error} - files are compiled by V8, never run. TS types are stripped first."""
    lst = workdir / "node_files.json"
    lst.write_text(json.dumps([str(f) for f in files]), encoding="utf-8")
    script = workdir / "node_check.js"
    script.write_text(_NODE_CHECK, encoding="utf-8")
    p = _run([*tool.cmd, "--experimental-vm-modules", "--no-warnings", str(script), str(lst)], env=tool.env)
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise RuntimeError((p.stderr or p.stdout).strip()[:300] or f"node exit {p.returncode}") from None


# ---------------------------------------------------------------------------------------- compilation
def javac(tool: Tool, files: list[Path], outdir: Path) -> tuple[bool, list[str]]:
    outdir.mkdir(parents=True, exist_ok=True)
    args = [*tool.cmd, "-proc:none", "-implicit:none", "-nowarn", "-encoding", "UTF-8", "-cp", str(outdir),
            "-d", str(outdir), *map(str, files)]
    p = _run(args, cwd=outdir)
    return p.returncode == 0, _errors(p, r"error:")


def csc(tool: Tool, files: list[Path], outdir: Path, target: str | None = None) -> tuple[bool, list[str], str]:
    """Compile (target "exe" / "library"). Without a target: exe, and a library when there is no Main
    (CS5001). Returns (ok, errors, target used)."""
    outdir.mkdir(parents=True, exist_ok=True)
    base = [*tool.cmd, "/nologo", "/warn:0"]
    if tool.kind in ("roslyn", "dotnet"):
        base.append("/langversion:latest")
    if tool.kind == "dotnet":
        base += ["/nostdlib", *[f"/r:{r}" for r in tool.refs]]
    ok, errs = False, []
    for tgt in ([target] if target else ["exe", "library"]):
        out = outdir / ("app.exe" if tgt == "exe" else "app.dll")
        p = _run([*base, f"/t:{tgt}", f"/out:{out}", *map(str, files)], cwd=outdir)
        ok, errs = p.returncode == 0, _errors(p, r"error CS\d+")
        if ok or not any("CS5001" in e for e in errs):
            return ok, errs, tgt
    return ok, errs, "library"


def _errors(p: subprocess.CompletedProcess, pattern: str) -> list[str]:
    lines = [ln.strip() for ln in (p.stdout + "\n" + p.stderr).splitlines()]
    errs = [ln for ln in lines if re.search(pattern, ln)]
    if p.returncode != 0 and not errs:
        errs = [ln for ln in lines if ln][:3] or [f"exit code {p.returncode}"]
    return errs
