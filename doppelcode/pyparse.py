"""ast.parse for project and library sources. Their SyntaxWarnings (for example an invalid escape sequence
in a regex string) come from the code being read, not from DoppelCode, so they are not printed."""

from __future__ import annotations

import ast
import warnings


def parse(src: str, **kwargs) -> ast.AST:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(src, **kwargs)
