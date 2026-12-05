"""Aggregate every task's factory.json + funnel logs into one summary (JSON + console table)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .config import RUNS_DIR
from .task import TASKS_DIR

GATE_ORDER = ["G10_novel", "G7_no_leak", "G8_spec_consistent", "G1_fail_before", "G2_pass_after",
              "G3_no_regression", "G4_stable", "G11_cheat_rejected", "H0_harbor_lint", "H1_harbor_nop", "H2_harbor_oracle",
              "G5_mutation", "G6_second_solution"]


def collect() -> dict:
    tasks = []
    for fj in sorted(TASKS_DIR.glob("*/*/factory.json")):
        d = json.loads(fj.read_text())
        gates = d.get("gates", {})
        tasks.append({
            "id": d["id"], "repo": d["repo"], "family": d["family"],
            "valid": bool(gates) and all(g["pass"] for g in gates.values()),
            "validated": bool(gates),
            "first_failed_gate": next((g for g in GATE_ORDER if g in gates and not gates[g]["pass"]), None),
            "f2p": d.get("f2p_count"), "p2p": d.get("p2p_count"),
            "repairs": d.get("meta", {}).get("repairs", 0),
            "spec_revised": d.get("meta", {}).get("spec_revised", False),
            "leak_retries": len(d.get("meta", {}).get("instruction_attempts", [None])) - 1,
        })

    generation = defaultdict(Counter)  # (repo, family) -> outcome counts before packaging
    for f in sorted(RUNS_DIR.glob("*/funnel_*_seed*.json")):
        d = json.loads(f.read_text())
        generation[f"{d['repo']}/{d['family']}"].update(d.get("probe_outcomes", {}))

    by = defaultdict(lambda: Counter())
    for t in tasks:
        k = f"{t['repo']}/{t['family']}"
        by[k]["packaged"] += 1
        by[k]["valid"] += t["valid"]
        if t["first_failed_gate"]:
            by[k][f"failed:{t['first_failed_gate']}"] += 1
    totals = Counter()
    for c in by.values():
        totals.update(c)
    return {
        "tasks": tasks,
        "by_repo_family": {k: dict(v) for k, v in sorted(by.items())},
        "generation_outcomes": {k: dict(v) for k, v in sorted(generation.items())},
        "totals": dict(totals),
        "families": dict(Counter(t["family"] for t in tasks if t["valid"])),
    }


def write_and_print(out: Path | None = None) -> dict:
    s = collect()
    out = out or RUNS_DIR / "summary.json"
    out.write_text(json.dumps(s, indent=2))
    print(f"{'repo/family':<26}{'packaged':>9}{'valid':>7}   first failed gate")
    for k, c in s["by_repo_family"].items():
        fails = ", ".join(f"{g.split(':', 1)[1]}={n}" for g, n in c.items() if g.startswith("failed:"))
        print(f"{k:<26}{c['packaged']:>9}{c['valid']:>7}   {fails}")
    t = s["totals"]
    print(f"{'TOTAL':<26}{t.get('packaged', 0):>9}{t.get('valid', 0):>7}")
    print(f"valid by family: {s['families']}   -> {out}")
    return s
