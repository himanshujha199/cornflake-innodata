"""Helpers for reading test files and extracting test function source by pytest node id."""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path

from .config import RepoSpec


def test_tree(root: Path, spec: RepoSpec) -> dict[str, str]:
    """All files under the repo's test paths (repo-relative path -> content)."""
    out: dict[str, str] = {}
    for tp in spec.test_paths:
        base = root / tp
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
        for p in files:
            if "__pycache__" in p.parts:
                continue
            try:
                out[str(p.relative_to(root))] = p.read_text()
            except UnicodeDecodeError:
                continue  # binary fixtures are copied by the image already
    return out


def node_file(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


@lru_cache(maxsize=256)
def _parsed(path: str, text: str):
    return ast.parse(text)


def test_source(nodeid: str, tree: dict[str, str]) -> str | None:
    """Source of the test function for a node id like file.py::Class::test_x[param]."""
    parts = nodeid.split("::")
    text = tree.get(parts[0])
    if text is None or len(parts) < 2:
        return None
    names = [p.split("[", 1)[0] for p in parts[1:]]
    try:
        mod = _parsed(parts[0], text)
    except SyntaxError:
        return None
    scope = mod.body
    node = None
    for name in names:
        node = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                     and n.name == name), None)
        if node is None:
            return None
        scope = getattr(node, "body", [])
    lines = text.splitlines(keepends=True)
    start = node.decorator_list[0].lineno if getattr(node, "decorator_list", None) else node.lineno
    return "".join(lines[start - 1:node.end_lineno])
