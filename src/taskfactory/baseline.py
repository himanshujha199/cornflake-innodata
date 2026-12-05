"""Baseline: run the untouched repo's tests several times and classify each test.

Only tests that pass in every run ("stable pass") are usable as pass-to-pass
regression checks later. Flaky tests are recorded and excluded.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone

from .config import RUNS_DIR, RepoSpec
from .envbuilder import build_env
from .runner import ERROR, FAIL, PASS, SKIP, run_tests

STABLE_PASS, STABLE_FAIL, FLAKY, SKIPPED = "stable_pass", "stable_fail", "flaky", "skipped"
UNSTABLE_ID = "unstable_id"  # test id not present in every run (e.g. timestamp in the id)


def classify(per_run: list[dict[str, str]]) -> dict[str, str]:
    """Combine outcomes across reruns into one label per test."""
    all_ids = set().union(*per_run) if per_run else set()
    labels: dict[str, str] = {}
    for tid in sorted(all_ids):
        seen = {run.get(tid, "missing") for run in per_run}
        if "missing" in seen:
            labels[tid] = UNSTABLE_ID
        elif seen == {PASS}:
            labels[tid] = STABLE_PASS
        elif seen <= {FAIL, ERROR}:
            labels[tid] = STABLE_FAIL
        elif seen == {SKIP}:
            labels[tid] = SKIPPED
        else:
            labels[tid] = FLAKY
    return labels


def run_baseline(spec: RepoSpec, reruns: int = 3) -> dict:
    env = build_env(spec)
    out_dir = RUNS_DIR / spec.name / "baseline"
    runs = []
    for i in range(reruns):
        r = run_tests(spec, out_dir / f"run{i}")
        if r.timed_out or not r.outcomes:
            raise RuntimeError(f"{spec.name}: baseline run {i} produced no results\n{r.log_tail}")
        runs.append(r)
    labels = classify([r.outcomes for r in runs])
    result = {
        "repo": spec.name,
        "ref": spec.ref,
        "sha": env["sha"],
        "image": env["image"],
        "image_id": env["image_id"],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reruns": reruns,
        "run_durations_s": [r.duration_s for r in runs],
        "label_counts": dict(Counter(labels.values())),
        "tests": labels,
    }
    (out_dir / "baseline.json").write_text(json.dumps(result, indent=2))
    return result
