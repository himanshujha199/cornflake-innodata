"""Apply LLM-proposed search/replace edits to source files, strictly.

Each edit: {"path": ..., "search": ..., "replace": ...}
- search == ""  -> create a new file with `replace` as content (path must not exist)
- otherwise     -> `search` must occur exactly once in the file
Edits are applied in order against an in-memory copy; nothing touches disk.
"""

from __future__ import annotations

import ast
from pathlib import Path


class EditError(ValueError):
    pass


def apply_edits(root: Path, edits: list[dict], allowed_prefixes: tuple[str, ...],
                forbidden_prefixes: tuple[str, ...] = (), syntax_error=None,
                extensions: tuple[str, ...] = (".py",)) -> dict[str, tuple[str | None, str]]:
    """Return {path: (old_content_or_None_if_new, new_content)} for every touched file."""
    state: dict[str, tuple[str | None, str]] = {}
    for i, e in enumerate(edits):
        path, search, replace = e.get("path", ""), e.get("search", ""), e.get("replace", "")
        if not path or path.startswith(("/", "..")) or ".." in Path(path).parts:
            raise EditError(f"edit {i}: bad path {path!r}")
        if forbidden_prefixes and path.startswith(forbidden_prefixes):
            raise EditError(f"edit {i}: {path} is not editable (tests are written separately)")
        if not path.startswith(allowed_prefixes) or not path.endswith(extensions):
            raise EditError(f"edit {i}: {path} is outside the source tree {allowed_prefixes}")
        if path in state:
            old, cur = state[path]
        else:
            fp = root / path
            old = fp.read_text() if fp.exists() else None
            cur = old if old is not None else ""
        if search == "":
            if old is not None or path in state:
                raise EditError(f"edit {i}: empty search means 'create file' but {path} exists")
            cur = replace if replace.endswith("\n") else replace + "\n"
        else:
            if old is None and path not in state:
                raise EditError(f"edit {i}: {path} does not exist")
            n = cur.count(search)
            if n != 1:
                raise EditError(f"edit {i}: search text found {n} times in {path} (must be exactly 1). "
                                f"Search began: {search[:80]!r}")
            cur = cur.replace(search, replace, 1)
        state[path] = (old, cur)
    check = syntax_error or _python_syntax_error
    for path, (_, new) in state.items():
        err = check(path, new)
        if err:
            raise EditError(f"{path}: syntax error after edits: {err}")
    return state


def _python_syntax_error(path: str, text: str) -> str | None:
    try:
        ast.parse(text)
    except SyntaxError as ex:
        return f"{ex.msg} (line {ex.lineno})"
    return None
