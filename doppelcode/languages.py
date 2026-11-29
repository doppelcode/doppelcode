"""Language profiles: file extensions, lexical options, keywords and well-known library names.

Two renaming policies (see project.build_mapping):
  "all"       C, C++: every identifier is renamed except keywords and names harvested from the
              system headers the project includes (the compiler tells where they are).
  "declared"  Python, C#, Java, JavaScript, TypeScript: only names the project declares are renamed
              (classes, functions, methods, fields, variables, parameters), minus the keep names
              below and minus names used as members (x.name) that the project never defines -
              those belong to libraries. Python also harvests names from the imported modules'
              source files (pyharvest.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Language:
    key: str
    title: str
    extensions: tuple[str, ...]
    policy: str                       # "all" | "declared"
    preprocessor: bool = False        # '#' directives at line start (C, C++, C#)
    hash_comments: bool = False       # '#' starts a comment (Python)
    char_quote: bool = True           # '...' is a char literal (C-like) rather than a string
    keywords: frozenset[str] = field(default_factory=frozenset)
    keep: frozenset[str] = field(default_factory=frozenset)   # library / runtime names never renamed


def _w(text: str) -> frozenset[str]:
    return frozenset(text.split())


C_KEYWORDS = _w("""auto break case char const continue default do double else enum extern float for goto if
inline int long register restrict return short signed sizeof static struct switch typedef union unsigned
void volatile while _Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn _Static_assert
_Thread_local bool true false NULL main defined asm typeof __attribute__ __declspec""")

CPP_KEYWORDS = C_KEYWORDS | _w("""alignas alignof and and_eq bitand bitor catch char8_t char16_t char32_t class
co_await co_return co_yield compl concept const_cast consteval constexpr constinit decltype delete
dynamic_cast explicit export final friend import module mutable namespace new noexcept not not_eq nullptr
operator or or_eq override private protected public reinterpret_cast requires static_assert static_cast
template this thread_local throw try typeid typename using virtual wchar_t xor xor_eq std""")

CSHARP_KEYWORDS = _w("""abstract as base bool break byte case catch char checked class const continue decimal
default delegate do double else enum event explicit extern false finally fixed float for foreach goto if
implicit in int interface internal is lock long namespace new null object operator out override params
private protected public readonly ref return sbyte sealed short sizeof stackalloc static string struct
switch this throw true try typeof uint ulong unchecked unsafe ushort using virtual void volatile while
add alias and ascending async await by descending dynamic equals from get global group init into join let
managed nameof nint not notnull nuint on or orderby partial record remove required scoped select set
unmanaged value var when where with yield file""")
CSHARP_KEEP = _w("""System Console WriteLine Write ReadLine ReadKey String Object Math Main Program args
ToString Equals GetHashCode GetType Dispose DisposeAsync IDisposable IAsyncDisposable IEnumerable IEnumerator
GetEnumerator MoveNext Current Reset Compare CompareTo IComparable Clone ICloneable Finalize Invoke
List Dictionary HashSet Queue Stack Array Task Action Func EventHandler EventArgs Exception Attribute
Add Remove Clear Contains ContainsKey TryGetValue Count Length Keys Values Insert IndexOf Sort Reverse
Select Where First FirstOrDefault Last Any All Sum Max Min Average OrderBy ToList ToArray Linq Collections
Generic Text Threading Tasks IO File Path Directory Collections Format Parse TryParse Join Split Trim
Substring Replace StartsWith EndsWith ToUpper ToLower Empty IsNullOrEmpty Now Today Value HasValue
OnPropertyChanged PropertyChanged INotifyPropertyChanged Configure ConfigureServices Startup""")

JAVA_KEYWORDS = _w("""abstract assert boolean break byte case catch char class const continue default do
double else enum extends final finally float for goto if implements import instanceof int interface long
native new package private protected public return short static strictfp super switch synchronized this
throw throws transient try void volatile while true false null var record sealed permits yield non sealed
exports module open opens provides requires to transitive uses with""")
JAVA_KEEP = _w("""java javax lang util io System out err in println print printf String Object Math main args
toString equals hashCode getClass clone finalize compareTo Comparable compare Comparator run Runnable call
Callable iterator Iterator hasNext next remove Iterable close AutoCloseable List ArrayList Map HashMap Set
HashSet Arrays Collections Optional Stream stream map filter collect forEach of get put add size isEmpty
contains length charAt substring Integer Long Double Boolean Character Exception RuntimeException Override
Deprecated SuppressWarnings FunctionalInterface Thread start apply accept test valueOf parseInt format""")

JS_KEYWORDS = _w("""break case catch class const continue debugger default delete do else export extends
false finally for function if import in instanceof new null return super switch this throw true try typeof
var void while with yield let static async await of get set undefined NaN Infinity arguments""")
JS_KEEP = _w("""console log error warn info document window globalThis Math JSON Object Array String Number
Boolean Symbol Promise Map Set WeakMap Date RegExp Error require module exports default constructor
prototype length push pop shift unshift map filter reduce forEach find some every includes indexOf slice
splice join split concat keys values entries then catch finally resolve reject toString valueOf
addEventListener querySelector getElementById fetch setTimeout setInterval process env argv""")

TS_KEYWORDS = JS_KEYWORDS | _w("""abstract any as asserts bigint boolean declare enum implements infer interface
is keyof module namespace never number object override private protected public readonly string symbol
type unique unknown satisfies accessor""")
TS_KEEP = JS_KEEP | _w("""Partial Required Readonly Record Pick Omit Exclude Extract NonNullable ReturnType
Parameters InstanceType Awaited Promise Array""")

PY_KEYWORDS = _w("""False None True and as assert async await break class continue def del elif else except
finally for from global if import in is lambda nonlocal not or pass raise return try while with yield
match case type self cls""")


def _py_keep() -> frozenset[str]:
    import builtins
    names = set(dir(builtins))
    for t in (str, bytes, bytearray, list, dict, set, frozenset, tuple, int, float, complex, bool, object,
              type, memoryview, range, slice, BaseException, Exception):
        names.update(dir(t))
    names.update("""__name__ __main__ __file__ __doc__ __all__ __init__ __version__ __slots__ __dict__
args kwargs main""".split())
    return frozenset(names)


LANGUAGES: dict[str, Language] = {
    "c": Language("c", "C", (".c", ".h"), "all", preprocessor=True, keywords=C_KEYWORDS),
    "cpp": Language("cpp", "C++", (".cpp", ".cc", ".cxx", ".c++", ".hpp", ".hh", ".hxx", ".h++", ".ipp",
                                   ".inl", ".tpp"), "all", preprocessor=True, keywords=CPP_KEYWORDS),
    "csharp": Language("csharp", "C#", (".cs",), "declared", preprocessor=True, keywords=CSHARP_KEYWORDS,
                       keep=CSHARP_KEEP),
    "java": Language("java", "Java", (".java",), "declared", keywords=JAVA_KEYWORDS, keep=JAVA_KEEP),
    "javascript": Language("javascript", "JavaScript", (".js", ".mjs", ".cjs", ".jsx"), "declared",
                           char_quote=False, keywords=JS_KEYWORDS, keep=JS_KEEP),
    "typescript": Language("typescript", "TypeScript", (".ts", ".mts", ".cts", ".tsx"), "declared",
                           char_quote=False, keywords=TS_KEYWORDS, keep=TS_KEEP),
    "python": Language("python", "Python", (".py", ".pyw", ".pyi"), "declared", hash_comments=True,
                       char_quote=False, keywords=PY_KEYWORDS, keep=_py_keep()),
}
BY_EXTENSION = {ext: lang.key for lang in LANGUAGES.values() for ext in lang.extensions}


def for_path(rel: str, c_extensions: list[str] | None = None) -> str | None:
    name = rel.rsplit("/", 1)[-1]
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if c_extensions is not None and ext in c_extensions:
        return "c"
    return BY_EXTENSION.get(ext)


def is_code(mode: str | None) -> bool:
    return mode in LANGUAGES


# -- language detection for pasted text (message tool) --------------------------------------------
_SIGNS = {
    "python": [r"^\s*def \w+\(.*\)\s*(->.*)?:\s*$", r"^\s*(from \S+ )?import \w", r"^\s*class \w+(\(.*\))?:\s*$",
               r"^\s*(elif|except|finally)\b.*:\s*$", r"\bself\.\w", r"^\s*print\(", r"^\s*@\w+", r'"""',
               r"^\s*#(?!include|define|if|endif|pragma|region)"],
    "csharp": [r"^\s*using System", r"\bnamespace \w+(\.\w+)*\s*[{;]?\s*$", r"\b(public|private|internal) "
               r"(static |override |async |sealed |partial )*(class|void|string|int|Task)\b", r"Console\.Write",
               r"\{ get; (private )?set; \}", r"\bvar \w+ = new\b", r"\$\"", r"@\""],
    "java": [r"^\s*package [\w.]+;", r"^\s*import java\.", r"System\.out\.print", r"\bpublic static void main",
             r"@Override", r"\bextends \w+ implements\b|\bimplements \w+", r"\bnew \w+<.*>\(\)"],
    "typescript": [r":\s*(string|number|boolean|any|void)\b", r"^\s*(export )?interface \w+", r"^\s*type \w+ =",
                   r"\bas (string|number|const)\b", r"<\w+>\(", r"^\s*(export )?enum \w+"],
    "javascript": [r"^\s*(const|let|var) \w+ = ", r"\bfunction \w*\(", r"=>", r"console\.log", r"\brequire\(",
                   r"^\s*(export|import) ", r"`[^`]*\$\{", r"===|!=="],
    "cpp": [r"^\s*#include <(iostream|vector|string|map|memory|algorithm)>", r"\bstd::", r"\bnamespace \w+\s*\{",
            r"\btemplate\s*<", r"\bclass \w+(\s*:\s*(public|private) \w+)?\s*\{", r"::\w+\(", r"\bcout\b",
            r"\bnullptr\b", r"\bauto \w+ ="],
    "c": [r"^\s*#include <\w+\.h>", r"^\s*#define \w+", r"\btypedef struct\b", r"\bprintf\(", r"\bmalloc\(",
          r"\buint\d+_t\b", r"^\s*(static )?(int|void|char|float|double) \w+\(.*\)\s*\{?\s*$"],
}
_SIGN_RE = {k: [re.compile(p, re.M) for p in v] for k, v in _SIGNS.items()}


def detect(text: str) -> str | None:
    """Best-guess language of a pasted snippet, or None for prose / unknown."""
    scores = {k: sum(len(r.findall(text)) for r in rs) for k, rs in _SIGN_RE.items()}
    if scores["typescript"] and scores["javascript"]:
        scores["typescript"] += scores["javascript"]          # TS is a superset of JS
    if scores["cpp"]:
        scores["cpp"] += scores["c"] // 2                    # C++ files contain C-looking lines
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 2 else None
