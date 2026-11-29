"""What a source file declares, for the languages with the "declared" renaming policy.

``scan(src, tokens, lang)`` returns a FileDecl:
    declared   name -> kind ("type" | "func" | "var") for names the file defines
    members    (receiver, name) pairs of member accesses: obj.name, obj?.name, obj->name, A::name
    imports    names bound by imports of other modules (import X, using X.Y, require(...))
    modules    module names imported (Python), for harvesting their public names

Python uses the standard ``ast`` module (precise); C#, Java, JavaScript and TypeScript use token
patterns: type-introducing keywords, typed declarations ("Type name =", "Type name)"), JS
const/let/var/function, parameters of function definitions, arrow functions and lambdas.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from . import lexer
from . import pyparse
from .languages import LANGUAGES

TYPE, FUNC, VAR = "type", "func", "var"

_TYPE_INTRO = {"class", "struct", "interface", "enum", "record", "namespace", "type", "trait", "delegate"}
_MODIFIERS = {"public", "private", "protected", "internal", "static", "readonly", "const", "final", "abstract",
              "virtual", "override", "sealed", "async", "extern", "volatile", "transient", "synchronized",
              "native", "partial", "new", "unsafe", "required", "default", "export", "declare", "get", "set",
              "fixed", "ref", "out", "in", "params", "this", "scoped", "let", "var", "val"}
_NOT_TYPE = {"return", "new", "throw", "else", "case", "goto", "using", "in", "is", "as", "await", "yield",
             "typeof", "sizeof", "nameof", "instanceof", "delete", "void", "of", "extends", "implements",
             "import", "package", "from", "with", "when", "and", "or", "not", "break", "continue", "do"}
_AFTER_DECL = {";", "=", ",", ")", "(", "[", "{", ":"}
_SELF = {"this", "self", "cls", "base", "super"}


@dataclass
class FileDecl:
    declared: dict[str, str] = field(default_factory=dict)
    members: list[tuple[str, str]] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)
    import_pairs: list[tuple[str, str, bool]] = field(default_factory=list)  # (name, module, relative)
    by_path: bool = False      # JS / TS: modules are named by path ("crypto" external, "./x" project)
    modules: set[str] = field(default_factory=set)
    kwargs: list[tuple[str, str]] = field(default_factory=list)        # (callee root name, keyword)
    member_declared: set[str] | None = None   # Python: names defined AS members (methods, self.x, fields)
    overrides: list[tuple[tuple[str, ...], str]] = field(default_factory=list)  # (base roots, method)

    def add(self, name: str, kind: str) -> None:
        prio = {VAR: 0, FUNC: 1, TYPE: 2}
        if name and prio[kind] >= prio.get(self.declared.get(name, VAR), 0):
            self.declared[name] = kind


def scan(src: str, tokens: list[lexer.Token], lang: str) -> FileDecl:
    if lang == "python":
        return _python(src, tokens)
    return _clike(tokens, lang)


# -- members (shared) ---------------------------------------------------------------------------------
def _members(sig: list[lexer.Token], out: FileDecl) -> None:
    for k in range(2, len(sig)):
        t = sig[k]
        if t.kind != lexer.IDENT:
            continue
        p1, p2 = sig[k - 1].text, sig[k - 2]
        recv = None
        if p1 == "." and p2.kind == lexer.IDENT:
            recv = p2.text
        elif p1 == "." and k >= 3 and p2.text == "?" and sig[k - 3].kind == lexer.IDENT:   # a?.b
            recv = sig[k - 3].text
        elif p1 in (">", ":") and k >= 3 and p2.text in ("-", ":") and sig[k - 3].kind == lexer.IDENT:
            recv = sig[k - 3].text                                                          # a->b, A::b
        elif p1 == "." and p2.text in (")", "]"):
            recv = "?"                                                                      # f().x: unknown
        if recv is not None:
            out.members.append((recv, t.text))


# -- C#, Java, JavaScript, TypeScript -----------------------------------------------------------------
def _match_paren(sig: list[lexer.Token], k: int) -> int:
    depth = 0
    for j in range(k, len(sig)):
        if sig[j].text == "(":
            depth += 1
        elif sig[j].text == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(sig) - 1


def _clike(tokens: list[lexer.Token], lang: str) -> FileDecl:
    out = FileDecl(by_path=lang in ("javascript", "typescript"))
    profile = LANGUAGES[lang]
    sig = [t for t in tokens if t.kind not in (lexer.WS, lexer.NEWLINE, lexer.COMMENT) and t.directive is None]
    js = lang in ("javascript", "typescript")
    type_keywords = {"int", "long", "short", "byte", "char", "float", "double", "decimal", "bool", "boolean",
                     "string", "object", "var", "void", "dynamic", "uint", "ulong", "ushort", "sbyte", "nint",
                     "nuint", "number", "any", "unknown", "never", "bigint", "symbol"}
    n = len(sig)

    def text(j: int) -> str | None:
        return sig[j].text if 0 <= j < n else None

    def is_ident(j: int) -> bool:
        return 0 <= j < n and sig[j].kind == lexer.IDENT

    def params(open_k: int) -> None:
        """Names in a parameter list ( ... ): identifiers followed by , ) = : ? (after an optional type)."""
        close = _match_paren(sig, open_k)
        depth = 0
        for j in range(open_k + 1, close):
            tx = sig[j].text
            if tx in "([{<":
                depth += 1
            elif tx in ")]}>":
                depth -= 1
            elif depth == 0 and is_ident(j) and text(j + 1) in (",", ")", "=", ":", "?") \
                    and sig[j].text not in profile.keywords:
                if text(j - 1) != "=" and text(j - 1) != ".":
                    out.add(sig[j].text, VAR)

    for k, t in enumerate(sig):
        tx = t.text
        # imports bound to names
        if tx in ("using", "import") and (lang in ("csharp", "java") or js) and text(k + 1) != "(":
            j = k + 1
            bound, path = [], ""
            while j < n and text(j) != ";" and not (js and j > k + 1 and sig[j - 1].kind == lexer.STRING):
                if is_ident(j) and text(j) not in ("static", "from", "as", "type", "default", "global"):
                    bound.append(sig[j].text)
                elif sig[j].kind == lexer.STRING:
                    path = sig[j].text.strip("'\"`")
                j += 1
            dotted = path or ".".join(bound)
            if lang == "csharp" and any(sig[x].text in ("(", "var", "new", "await") for x in range(k + 1, j)):
                bound = []                   # "using var x = new ..." / "using (...)" is a statement
            for name in bound:
                out.imports.add(name)
                out.import_pairs.append((name, dotted, dotted.startswith(".")))
            continue
        if js and tx == "require" and text(k + 1) == "(" and n > k + 2 and sig[k + 2].kind == lexer.STRING:
            path = sig[k + 2].text.strip("'\"`")
            j = k - 2
            names = []
            if is_ident(j) and text(k - 1) == "=":
                names = [sig[j].text]
            elif text(k - 1) == "=" and text(k - 2) == "}":          # const { A, B } = require(...)
                j = k - 3
                while j >= 0 and text(j) != "{":
                    if is_ident(j) and text(j - 1) != ":":
                        names.append(sig[j].text)
                    j -= 1
            for name in names:
                out.imports.add(name)
                out.import_pairs.append((name, path, path.startswith(".")))
        if t.kind != lexer.IDENT or tx in profile.keywords and tx not in type_keywords:
            # arrow functions: ( params ) => / ( params ) ->
            if tx == ")" and ((text(k + 1) == "=" and text(k + 2) == ">") or
                              (lang == "java" and text(k + 1) == "-" and text(k + 2) == ">")):
                depth, j = 0, k
                while j >= 0:
                    if sig[j].text == ")":
                        depth += 1
                    elif sig[j].text == "(":
                        depth -= 1
                        if depth == 0:
                            break
                    j -= 1
                if j >= 0:
                    params(j)
            continue
        prev, nxt = text(k - 1), text(k + 1)
        # JS / TS: this.name = ...  declares a field
        if js and prev == "." and text(k - 2) == "this" and nxt == "=" and text(k + 2) not in ("=", ">"):
            out.add(tx, VAR)
            continue
        # x => ...  /  x -> ...   (single-parameter lambda)
        if (nxt == "=" and text(k + 2) == ">") or (lang == "java" and nxt == "-" and text(k + 2) == ">"):
            if prev not in (".",):
                out.add(tx, VAR)
            continue
        if prev in _TYPE_INTRO and not (prev == "type" and lang != "typescript"):
            out.add(tx, TYPE)
            continue
        if js and prev == "function" or (js and prev == "*" and text(k - 2) == "function"):
            out.add(tx, FUNC)
            if nxt == "(":
                params(k + 1)
            continue
        if js and prev in ("const", "let", "var"):
            out.add(tx, VAR)
            continue
        if js and prev in ("{", "[", ",") and _in_destructuring(sig, k):
            if nxt != ":" or text(k + 2) is None:
                out.add(tx, VAR)
            continue
        if js and prev == "function" and nxt == "(":
            params(k + 1)
        # JS/TS class members: name( ... ) {   and fields name = / name: (in a class body)
        if js and nxt == "(" and prev in ("{", "}", ";", "static", "async", "get", "set", "*", "public",
                                          "private", "protected", "readonly", "override"):
            close = _match_paren(sig, k + 1)
            if text(close + 1) in ("{", ":"):
                out.add(tx, FUNC)
                params(k + 1)
                continue
        # typed declarations: Type name ;|=|,|)|(|[|{|:
        if nxt in _AFTER_DECL or (lang == "csharp" and nxt == "in") or (lang == "java" and nxt == ":"):
            p = k - 1
            if text(p) in ("?", "*"):              # nullable / pointer
                p -= 1
            type_ok = False
            if is_ident(p) and text(p) not in _NOT_TYPE and (text(p) not in profile.keywords
                                                             or text(p) in type_keywords):
                before = text(p - 1)
                type_ok = before in (None, "{", "}", ";", "(", ",", "<", "[", ")", ".") or before in _MODIFIERS \
                    or (before is not None and before in profile.keywords) or before == ">"
                if before == "." and lang != "csharp" and lang != "java":
                    type_ok = False
            elif text(p) in (">", "]"):             # generic / array type
                type_ok = True
            if js and lang == "javascript":
                type_ok = False                     # JS has no typed declarations
            if lang == "typescript" and not (text(p) in (">", "]") or text(p) in type_keywords):
                type_ok = type_ok and text(p - 1) not in (".",) and text(p) in type_keywords
            if type_ok:
                kind = FUNC if nxt == "(" else VAR
                out.add(tx, kind)
                if nxt == "(":
                    params(k + 1)
                continue
        # TypeScript / JS: "name: Type" fields and parameters inside a class body or parameter list
        if lang == "typescript" and nxt == ":" and prev in ("{", ";", ",", "(", "readonly", "public",
                                                             "private", "protected", "static"):
            out.add(tx, VAR)
    _members(sig, out)
    return out


def _in_destructuring(sig: list[lexer.Token], k: int) -> bool:
    """True when sig[k] sits in a { ... } or [ ... ] pattern right after const/let/var."""
    depth = 0
    for j in range(k - 1, -1, -1):
        tx = sig[j].text
        if tx in ("}", "]"):
            depth += 1
        elif tx in ("{", "["):
            if depth == 0:
                return j > 0 and sig[j - 1].text in ("const", "let", "var")
            depth -= 1
        elif tx in (";", "=", "(", ")"):
            return False
    return False


# -- Python --------------------------------------------------------------------------------------------
def _python(src: str, tokens: list[lexer.Token]) -> FileDecl:
    out = FileDecl()
    try:
        tree = pyparse.parse(src)
    except (SyntaxError, ValueError):
        return _python_fallback(tokens)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.add(node.name, FUNC)
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                if arg is not None:
                    out.add(arg.arg, VAR)
        elif isinstance(node, ast.Lambda):
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                if arg is not None:
                    out.add(arg.arg, VAR)
        elif isinstance(node, ast.ClassDef):
            out.add(node.name, TYPE)
            roots = tuple(r for r in (_root(b) for b in node.bases) if r)
            if roots:                      # methods may override / implement the base's hooks
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out.overrides.append((roots, item.name))
        elif isinstance(node, ast.Call):
            root = _root(node.func) or "?"
            for kw in node.keywords:
                if kw.arg:
                    out.kwargs.append((root, kw.arg))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            out.add(node.id, VAR)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            out.add(node.attr, VAR)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                out.add(name, VAR)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            out.add(node.name, VAR)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                out.modules.add(alias.name)
                bound = alias.asname or alias.name.split(".")[0]
                out.imports.add(bound)
                out.import_pairs.append((bound, alias.name, False))
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                out.modules.add(node.module)
            for alias in node.names:
                out.imports.add(alias.asname or alias.name)
                out.import_pairs.append((alias.name, node.module or "", node.level > 0))
                if alias.asname:
                    out.add(alias.asname, VAR)
        elif hasattr(ast, "MatchAs") and isinstance(node, ast.MatchAs) and node.name:
            out.add(node.name, VAR)
        elif hasattr(ast, "MatchStar") and isinstance(node, ast.MatchStar) and node.name:
            out.add(node.name, VAR)
    out.member_declared = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    out.member_declared.add(item.name)
                elif isinstance(item, (ast.Assign, ast.AnnAssign)):
                    for t in (item.targets if isinstance(item, ast.Assign) else [item.target]):
                        if isinstance(t, ast.Name):
                            out.member_declared.add(t.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            out.member_declared.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and \
                node in getattr(tree, "body", []):
            out.member_declared.add(node.name)     # module-level: reachable as module.name
    sig = [t for t in tokens if t.kind not in (lexer.WS, lexer.NEWLINE, lexer.COMMENT)]
    _members(sig, out)
    return out


def _root(node: ast.AST) -> str | None:
    """Leftmost name of an expression: json.dumps -> json, a.b.c() -> a, Base[T] -> Base."""
    while True:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
            node = node.value if not isinstance(node, ast.Call) else node.func
            continue
        return None


def _python_fallback(tokens: list[lexer.Token]) -> FileDecl:
    """Snippets that do not parse: def / class names and simple assignments."""
    out = FileDecl()
    sig = [t for t in tokens if t.kind not in (lexer.WS, lexer.COMMENT)]
    for k, t in enumerate(sig):
        if t.kind != lexer.IDENT:
            continue
        prev = sig[k - 1].text if k else "\n"
        nxt = sig[k + 1].text if k + 1 < len(sig) else ""
        if prev == "def":
            out.add(t.text, FUNC)
        elif prev == "class":
            out.add(t.text, TYPE)
        elif prev in ("\n", "for", ",") and nxt in ("=", ",", "in") and t.text not in LANGUAGES["python"].keywords:
            out.add(t.text, VAR)
    _members([t for t in sig if t.kind != lexer.NEWLINE], out)
    return out
