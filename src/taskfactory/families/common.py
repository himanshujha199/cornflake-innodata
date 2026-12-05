"""Shared pieces for families whose starting state is "base + a source patch" (bugfix, commit)."""

from __future__ import annotations

import json
from pathlib import Path

from ..config import RUNS_DIR, RepoSpec
from ..runner import PASS, run_tests
from ..testsrc import node_file

MAX_HIDDEN_FILES = 4


def load_baseline(spec: RepoSpec) -> dict[str, str]:
    return json.loads((RUNS_DIR / spec.name / "baseline" / "baseline.json").read_text())["tests"]


def f2p_cap(baseline: dict[str, str]) -> int:
    stable = sum(1 for v in baseline.values() if v == "stable_pass")
    return max(20, min(150, stable // 10))


def probe_patch(spec: RepoSpec, start_patch: str, work: Path, baseline: dict[str, str]) -> dict:
    """Apply a starting-state source patch to the base image, run the suite, classify the outcome."""
    work.mkdir(parents=True, exist_ok=True)
    p = work / "start.diff"
    p.write_text(start_patch)
    r = run_tests(spec, work / "run", patches=[p])
    if not r.patch_applied:
        return {"status": "rejected", "reason": "patch_failed"}
    if not r.outcomes or r.exit_code in (3, 4):
        return {"status": "rejected", "reason": "breaks_import"}
    stable = {t for t, lab in baseline.items() if lab == "stable_pass"}
    f2p = sorted(t for t in stable if r.outcomes.get(t) != PASS)
    hidden = sorted({node_file(t) for t in f2p})
    rec = {"f2p": f2p, "f2p_count": len(f2p), "hidden_files": hidden,
           "fail_log": r.log_tail[-3000:]}
    if not f2p:
        return {**rec, "status": "rejected", "reason": "no_test_fails"}
    if len(f2p) > f2p_cap(baseline):
        return {**rec, "status": "rejected", "reason": "too_central"}
    if len(hidden) > MAX_HIDDEN_FILES:
        return {**rec, "status": "rejected", "reason": "too_spread"}
    return {**rec, "status": "ok"}


ISSUE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "background": {"type": "string", "description": "the report: what the user did and what went wrong"},
        "requirements": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                         "description": "expected behaviour, stated precisely"},
        "examples": {"type": "array", "items": {"type": "string"},
                     "description": "reproduction snippets: call -> expected (actual)"},
    },
    "required": ["title", "background", "requirements", "examples"],
}


def render_issue(spec_json: dict, kind: str = "bug") -> str:
    req = "\n".join(f"- {r}" for r in spec_json["requirements"])
    ex = "\n".join(f"- {e}" for e in spec_json.get("examples", [])) or "- (none)"
    heading = "Expected behaviour" if kind == "bug" else "Requirements"
    return f"""# {spec_json['title']}

{spec_json['background']}

## {heading}
{req}

## Examples
{ex}

## Constraints
- Work in `/repo`. Fix it in the source code; do not add, edit or delete existing tests.
- The existing test suite can be run with `python -m pytest`.
"""
