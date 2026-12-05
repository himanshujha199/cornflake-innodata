"""G10 novelty: a generated feature must not already exist upstream.

Track 1: "Generated features must not exist upstream." Two independent signals against the upstream
branch (default `main`, fetched into the local clone):

1. Identifier check (deterministic): public names the reference solution introduces (functions,
   classes, methods, keyword parameters, option flags) that are absent at the base commit but present
   in upstream `main` are evidence the feature (or something like it) landed upstream.
2. Judge (LLM): given the feature spec, upstream's changelog diff since the base commit and any
   identifier hits, decide whether upstream already provides this feature.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import judge, llm
from .config import RepoSpec

SYSTEM = """You decide whether a proposed feature ALREADY EXISTS in the upstream version of a library.
You get the feature specification, the upstream changelog entries added after the base release, and
any places where the feature's new names already appear in upstream code. Answer exists_upstream=true
only if upstream already provides the same behaviour (not merely something in the same area)."""

SCHEMA = {
    "type": "object",
    "properties": {"exists_upstream": {"type": "boolean"}, "evidence": {"type": "string"}},
    "required": ["exists_upstream", "evidence"],
}

CHANGELOGS = ["CHANGES.md", "CHANGES.rst", "CHANGELOG.md", "CHANGELOG.rst", "HISTORY.md", "HISTORY.rst"]
_NAME = re.compile(r"^\+\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
_PARAM = re.compile(r"^\+\s+([a-z_][a-z0-9_]*)\s*:\s*[^=]+=", re.M)        # keyword params in signatures
_FLAG = re.compile(r"[\"'](--[a-z][a-z0-9-]+)[\"']")


def _git(repo: Path, *args: str, check: bool = False) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check).stdout


_fetched: set[tuple[str, str]] = set()


def _upstream_ref(clone: str, branch: str, pinned: str = "") -> str:
    """origin/<branch>, forced to the pinned commit on EVERY call when one is configured (other fetches,
    e.g. ensure_clone's tag fetch, would otherwise move it back to the latest upstream head)."""
    if pinned:
        if subprocess.run(["git", "-C", clone, "cat-file", "-e", f"{pinned}^{{commit}}"],
                          capture_output=True).returncode != 0:
            subprocess.run(["git", "-C", clone, "fetch", "-q", "origin", pinned], capture_output=True)
        subprocess.run(["git", "-C", clone, "update-ref", f"refs/remotes/origin/{branch}", pinned],
                       capture_output=True, check=True)
    elif (clone, branch) not in _fetched:
        subprocess.run(["git", "-C", clone, "fetch", "-q", "origin", branch], capture_output=True)
        _fetched.add((clone, branch))
    return f"origin/{branch}"


def new_identifiers(solution_diff: str) -> list[str]:
    names = set(_NAME.findall(solution_diff)) | set(_PARAM.findall(solution_diff)) | set(_FLAG.findall(solution_diff))
    return sorted(n for n in names if not n.startswith("__") and len(n) > 3)


def identifier_hits(clone: Path, base: str, upstream: str, names: list[str], paths: list[str]) -> dict[str, list[str]]:
    hits = {}
    for n in names:
        if _git(clone, "grep", "-w", "-I", "-l", "-F", n, base, "--", *paths).strip():
            continue  # already exists at the base commit (e.g. a reused name), not evidence
        up = _git(clone, "grep", "-w", "-I", "-n", "-F", n, upstream, "--", *paths).strip().splitlines()
        if up:
            hits[n] = up[:5]
    return hits


def novelty_gate(task, spec: RepoSpec, clone: Path) -> dict:
    upstream = _upstream_ref(str(clone), spec.upstream, spec.upstream_commit)
    up_sha = _git(clone, "rev-parse", upstream).strip()
    from .config import BUILD_DIR
    from .profiles import profile_for
    root = BUILD_DIR / spec.name / "src"
    src_dirs = sorted({str(p.relative_to(root)).split("/")[0] for p in profile_for(spec).source_files(root)})
    paths = src_dirs + CHANGELOGS + ["docs"]
    names = new_identifiers(task.solution_diff)
    hits = identifier_hits(clone, task.sha, upstream, names, paths)
    changes = _git(clone, "diff", task.sha, upstream, "--", *CHANGELOGS)[:12000]
    prompt = f"""## Proposed feature
{task.instruction}

## Upstream changelog changes since the base commit ({task.sha[:12]} -> {spec.upstream} {up_sha[:12]})
```diff
{changes or '(no changelog changes)'}
```

## New names from the feature that already appear upstream (absent at the base commit)
{chr(10).join(f'- {n}: {v}' for n, v in hits.items()) or '(none)'}"""
    out = llm.complete(prompt, SYSTEM, schema=SCHEMA, model=judge.JUDGE_MODEL, salt=f"novelty:{task.id}")
    return {
        "pass": not out["exists_upstream"],
        "upstream": f"{spec.upstream}@{up_sha[:12]}",
        "new_identifiers": names[:20],
        "identifier_hits_upstream": hits,
        "judge_model": judge.JUDGE_MODEL,
        "evidence": out["evidence"][:500],
    }
