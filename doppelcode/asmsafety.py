"""The assembly safety step. Assembly is not supported yet; until it is, nothing about it is
silent:

* which skipped files are source code in a language not supported yet, and which files look like assembly;
* folders that hold build output (compiled objects, linked programs), found by content, not only by the name
  "build": they are left out with all their files (logs, program output);
* C / C++ names declared extern whose definition is only in a file the twin does not get (the twin will not link);
* the forms a C name takes in assembly (_name, __name, _name.end) for the leak scan.
"""

from __future__ import annotations

import re
from pathlib import Path

# source code in a language DoppelCode does not translate yet (assembly first; the others by their usual extensions)
ASM_EXTENSIONS = {".asm", ".s", ".sx"}
OTHER_SOURCE_EXTENSIONS = {".go", ".rs", ".rb", ".php", ".swift", ".kt", ".kts", ".scala", ".f", ".f90", ".f95",
                           ".for", ".pas", ".vhd", ".vhdl", ".v", ".sv", ".lua", ".dart", ".hs", ".ml", ".erl", ".ex",
                           ".exs", ".clj", ".jl", ".zig", ".nim", ".cob", ".adb", ".ads", ".m", ".mm"}

# compiled objects and linked programs: by extension, and by their first bytes (an object with an unusual
# extension still starts like one)
OBJECT_EXTENSIONS = {".o", ".obj", ".elf", ".exe", ".dll", ".so", ".dylib", ".a", ".lib", ".ko"}
_MAGIC = (b"\x7fELF", b"!<arch>\n", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe")

_DIRECTIVE_RE = re.compile(r"^\s*\.(?:global|globl|extern|section|text|data|bss|end|align|byte|word|long|short|"
                           r"quad|equ|set|type|size|file|org|ascii|asciz|string|space|zero|weak|macro|endm)\b",
                           re.IGNORECASE | re.MULTILINE)
_LABEL_RE = re.compile(r"^[ \t]*[A-Za-z_.$][\w.$]*:(?!:)", re.MULTILINE)
_C_HINT_RE = re.compile(r"[{}]|^\s*#\s*(?:include|define|ifn?def|if|endif)\b|\b(?:int|void|return|struct)\b",
                        re.MULTILINE)


def ext_of(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1] if "." in name else ""


def _text(data: bytes) -> str | None:
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def looks_like_assembly(data: bytes) -> bool:
    """Assembly by its content: at least two assembler directives and one label, and little that reads as C."""
    text = _text(data)
    if not text:
        return False
    directives = len(_DIRECTIVE_RE.findall(text))
    labels = len(_LABEL_RE.findall(text))
    return directives >= 2 and labels >= 1 and len(_C_HINT_RE.findall(text)) <= directives


def is_assembly(rel: str, data: bytes) -> bool:
    """An assembly file by its extension (.asm, .s, .S, .sx), or by its content (.inc, no extension, ...)."""
    return ext_of(rel).lower() in ASM_EXTENSIONS or looks_like_assembly(data)


def is_unsupported_source(rel: str, data: bytes) -> bool:
    """A skipped file that is source code in a language not supported yet (not an image, a data file or a log)."""
    ext = ext_of(rel).lower()
    if ext in ASM_EXTENSIONS or ext in OTHER_SOURCE_EXTENSIONS:
        return _text(data) is not None
    return looks_like_assembly(data)


def is_build_output(rel: str, head: bytes) -> bool:
    """A compiled object or linked program, by extension or by its first bytes."""
    if ext_of(rel).lower() in OBJECT_EXTENSIONS or head.startswith(_MAGIC):
        return True
    return head.startswith(b"MZ") and b"\0" in head[:64]          # a program for Windows


def build_output_dirs(root: Path, rels: list[str], is_source, keep: list[str]) -> list[str]:
    """The folders (relative, without a trailing slash) that hold build output and no source file of the project:
    left out with all their files. Never the project folder itself; a folder in `keep` (or under one) stays.
    `is_source(rel)` says whether a file is project source (code DoppelCode translates)."""
    by_dir: dict[str, list[str]] = {}
    for rel in rels:
        by_dir.setdefault(rel.rsplit("/", 1)[0] if "/" in rel else "", []).append(rel)
    found: set[str] = set()
    for folder, files in by_dir.items():
        if not folder or any(is_source(r) for r in files):
            continue
        for rel in files:
            try:
                with open(root / rel, "rb") as fh:
                    head = fh.read(64)
            except OSError:
                continue
            if is_build_output(rel, head):
                found.add(folder)
                break
    kept = [k.strip("/") for k in keep or [] if k.strip("/")]
    found = {d for d in found if not any(d == k or d.startswith(k + "/") for k in kept)}
    # the outermost folder only: a sub-folder of a left-out folder goes with it
    return sorted(d for d in found if not any(d.startswith(o + "/") for o in found if o != d))


def in_dirs(rel: str, dirs: list[str]) -> bool:
    return any(rel.startswith(d + "/") for d in dirs)


# -- the twin will not link ----------------------------------------------------------------------------------------

_LINE_STRING = r'//[^\n]*|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''
_LINE_STRING_RE = re.compile(_LINE_STRING, re.DOTALL)
_COMMENT_STRING_RE = re.compile(r"/\*.*?(?:(?P<end>\*/)|\Z)|" + _LINE_STRING, re.DOTALL)
_IDENT_RE = re.compile(r"[A-Za-z_]\w*")
_DECLARED_RE = re.compile(r"(?<!\w)(\w+)\s*(\(|\[|$)")


def _blank(text: str) -> str:
    """The text with a space for each comment and string. A `/*` without an end is no comment, and then none after
    it is one either: looking for the end again from each of them took minutes in a long file."""
    def one(m: re.Match) -> str:
        if m.group(0).startswith("/*") and not m.group("end"):
            return "/*" + _LINE_STRING_RE.sub(" ", m.group(0)[2:])
        return " "
    return _COMMENT_STRING_RE.sub(one, text)


def _top_level(text: str) -> list[tuple[str, str]]:
    """The file-scope statements of a C / C++ file (comments and strings removed), each with what ended it
    (';' or '{')."""
    code = _blank(text)
    code = re.sub(r"^[ \t]*#[^\n]*", " ", code, flags=re.MULTILINE)
    out: list[tuple[str, str]] = []
    depth, start = 0, 0
    for i, ch in enumerate(code):
        if ch == "{":
            if depth == 0:
                out.append((code[start:i], "{"))
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                start = i + 1
        elif ch == ";" and depth == 0:
            out.append((code[start:i], ";"))
            start = i + 1
    return out


def _declared_name(stmt: str) -> str | None:
    """The name a simple declaration declares: the identifier before '(' (a function), before one '[...]' that ends the
    declaration, or at the end (a variable). Each word is tried once, so a very long one costs no time."""
    stmt = stmt.split("=", 1)[0].strip()
    if "(*" in stmt:
        return None
    # a '[' after this place has its ']' at the very end
    single = stmt.rfind("]", 0, len(stmt) - 1) if stmt.endswith("]") else len(stmt)
    for m in _DECLARED_RE.finditer(stmt):
        name = _IDENT_RE.search(m.group(1))
        if name and (m.group(2) != "[" or m.start(2) > single):
            return name.group(0)
    return None


def extern_and_defined(texts: list[str]) -> tuple[set[str], set[str]]:
    """(names declared extern, names defined) over the C / C++ files."""
    externs: set[str] = set()
    defined: set[str] = set()
    for text in texts:
        for stmt, end in _top_level(text):
            s = " ".join(stmt.split())
            if not s:
                continue
            if re.match(r"(?:\w+\s+)*extern\b", s) and not s.startswith('extern "') and end == ";":
                name = _declared_name(re.sub(r"^.*?\bextern\s+", "", s))
                if name:
                    externs.add(name)
                continue
            if re.search(r"\b(?:typedef|struct|union|enum)\b", s) and end == "{" and "(" not in s:
                continue
            if end == "{" and "(" in s and "=" not in s:
                name = _declared_name(s[: s.rfind(")") + 1].rsplit("(", 1)[0] + "(")
                if name:
                    defined.add(name)                    # a function definition
            elif "(" not in s.split("=", 1)[0]:
                for part in s.split("=", 1)[0].split(","):
                    name = _declared_name(part)
                    if name:
                        defined.add(name)                # a variable definition (with or without a value)
    return externs, defined


def unlinked_names(c_texts: list[str], others: dict[str, str]) -> list[tuple[str, str]]:
    """(name, file) for each name C / C++ declares extern, defines nowhere in the exported C / C++ code, and that a
    file of `others` (rel -> text: the files the twin does not get as code) names as name, _name or __name.
    A name no file names is a library's (not reported)."""
    externs, defined = extern_and_defined(c_texts)
    out: list[tuple[str, str]] = []
    for name in sorted(externs - defined):
        pat = re.compile(r"(?<![\w$])_{0,2}" + re.escape(name) + r"(?![\w$])")
        where = next((rel for rel, text in sorted(others.items()) if pat.search(text)), None)
        if where:
            out.append((name, where))
    return out


def asm_forms(word: str) -> str | None:
    """The C name an assembly form stands for: _name and __name give name (name.end splits into name already)."""
    stripped = word.lstrip("_")
    return stripped if stripped and stripped != word and len(word) - len(stripped) <= 2 else None
