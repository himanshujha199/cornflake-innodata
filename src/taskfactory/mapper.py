"""Find candidate functions in a repo's source tree (AST based)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {"tests", "test", "docs", "doc", "examples", "scripts", "performance",
             "benchmarks", ".git", "build", "dist"}
SKIP_DECORATORS = {"overload", "abstractmethod", "setter", "deleter"}


@dataclass(frozen=True)
class FunctionSite:
    path: str            # repo-relative file path
    qualname: str        # e.g. "Schema.dump" or "naturalsize"
    def_line: int        # 1-based line of `def` (after decorators)
    body_start: int      # 1-based first line of the body (docstring included)
    end_line: int        # 1-based last line of the function
    body_indent: int     # column of the body statements
    has_docstring: bool
    body_lines: int      # code lines excluding the docstring
    is_method: bool


def source_files(root: Path) -> list[Path]:
    out = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root)
        if SKIP_DIRS & set(rel.parts[:-1]) or p.name in {"setup.py", "conftest.py", "noxfile.py"}:
            continue
        if p.name.startswith("_version"):
            continue
        out.append(p)
    return out


def _decorator_names(fn: ast.FunctionDef) -> set[str]:
    names = set()
    for d in fn.decorator_list:
        node = d.func if isinstance(d, ast.Call) else d
        if isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    return names


def _is_trivial(body: list[ast.stmt]) -> bool:
    return all(isinstance(s, (ast.Pass, ast.Raise)) or
               (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in body)


def _site(fn, rel: str, qual: str, is_method: bool) -> FunctionSite | None:
    # Skip dunders; keep single-underscore helpers (e.g. marshmallow's Field._deserialize holds core logic).
    if fn.name.startswith("__") or _decorator_names(fn) & SKIP_DECORATORS:
        return None
    body = fn.body
    has_doc = bool(body and isinstance(body[0], ast.Expr)
                   and isinstance(body[0].value, ast.Constant)
                   and isinstance(body[0].value.value, str))
    code = body[1:] if has_doc else body
    if not code or _is_trivial(code):
        return None
    if body[0].lineno == fn.lineno:  # one-liner `def f(): return x`
        return None
    code_lines = fn.end_lineno - code[0].lineno + 1
    return FunctionSite(rel, qual, fn.lineno, body[0].lineno, fn.end_lineno,
                        body[0].col_offset, has_doc, code_lines, is_method)


def find_functions(root: Path) -> list[FunctionSite]:
    sites: list[FunctionSite] = []
    for p in source_files(root):
        rel = str(p.relative_to(root))
        try:
            tree = ast.parse(p.read_text())
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                s = _site(node, rel, node.name, False)
                if s:
                    sites.append(s)
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        s = _site(sub, rel, f"{node.name}.{sub.name}", True)
                        if s:
                            sites.append(s)
    return sites


def function_source(text: str, site: FunctionSite, with_decorators: bool = True) -> str:
    lines = text.splitlines(keepends=True)
    start = site.def_line
    if with_decorators:
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno == site.def_line:
                if node.decorator_list:
                    start = node.decorator_list[0].lineno
                break
    return "".join(lines[start - 1:site.end_line])


def signature_source(text: str, site: FunctionSite) -> str:
    """The `def ...:` header lines (may span multiple lines), without the body."""
    lines = text.splitlines(keepends=True)
    return "".join(lines[site.def_line - 1:site.body_start - 1]).rstrip() + "\n"


def stub_out(text: str, site: FunctionSite) -> str:
    """Replace docstring + body with a NotImplementedError stub, keeping the signature."""
    lines = text.splitlines(keepends=True)
    pad = " " * site.body_indent
    stub = f'{pad}raise NotImplementedError("TODO: implement {site.qualname}")\n'
    return "".join(lines[:site.body_start - 1]) + stub + "".join(lines[site.end_line:])
