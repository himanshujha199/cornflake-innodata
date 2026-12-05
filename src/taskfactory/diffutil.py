"""Build git-apply-compatible unified diffs from in-memory file contents."""

from __future__ import annotations

import difflib


def _lines(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"  # repos here end files with newline; normalise defensively
    return lines


def modify(path: str, old: str, new: str, context: int = 3) -> str:
    if old == new:
        return ""
    body = difflib.unified_diff(_lines(old), _lines(new), f"a/{path}", f"b/{path}", n=context)
    return f"diff --git a/{path} b/{path}\n" + "".join(body)


def delete(path: str, old: str) -> str:
    lines = _lines(old)
    hunk = "".join("-" + l for l in lines)
    return (f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n"
            f"--- a/{path}\n+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@\n{hunk}")


def add(path: str, new: str) -> str:
    lines = _lines(new)
    hunk = "".join("+" + l for l in lines)
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
            f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{hunk}")


def join(*diffs: str) -> str:
    return "".join(d if d.endswith("\n") else d + "\n" for d in diffs if d)
