"""Model ladder: run several coding-agent models independently on every task and record solve rates.

Unlike the G6 gate (a cascade that stops at the first success, used for validity), the ladder runs
every model on every task so the results show where models succeed or struggle:
  - reward 1.0  = all feature tests pass and no regression
  - reward in (0, 1) = partial (share of feature tests passing, no regression)
  - reward 0.0  = a regression, or no feature test passing
Each (task, model, attempt) run is cached under runs/agents/, so re-running the ladder is free.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agent import solver_available, solve
from .config import RUNS_DIR

BUDGET_USD = {"haiku": 1.0, "sonnet": 4.0, "opus": 8.0}


def run_ladder(task_dirs: list[Path], models: list[str], attempts: int = 1, workers: int = 3) -> dict:
    if not solver_available():
        raise SystemExit("the ladder needs Claude Code: install it (npm install -g @anthropic-ai/claude-code); "
                         "it uses ANTHROPIC_API_KEY from .env")
    jobs = [(d, m, a) for d in task_dirs for m in models for a in range(attempts)]

    def one(job):
        d, m, a = job
        r = solve(d, d.name, model=m, attempt=a, max_budget_usd=BUDGET_USD.get(m, 4.0))
        return {"task": d.name, "model": m, "attempt": a, "reward": r.reward or 0.0,
                "f2p_pass_rate": r.f2p_pass_rate, "p2p_failures": r.p2p_failures,
                "cost_usd": r.cost_usd, "turns": r.turns, "duration_s": r.duration_s, "status": r.status}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(one, jobs))

    by_model = {}
    for m in models:
        rs = [r for r in rows if r["model"] == m]
        by_model[m] = {
            "solved": sum(r["reward"] == 1.0 for r in rs), "runs": len(rs),
            "mean_reward": round(sum(r["reward"] for r in rs) / max(1, len(rs)), 3),
            "cost_usd": round(sum(r["cost_usd"] for r in rs), 3),
        }
    by_task = {}
    for d in task_dirs:
        rs = [r for r in rows if r["task"] == d.name]
        by_task[d.name] = {m: [r["reward"] for r in rs if r["model"] == m] for m in models}
        solved_by = [m for m in models if any(x == 1.0 for x in by_task[d.name][m])]
        # Difficulty tier = the weakest model in the ladder order that solves it.
        by_task[d.name]["tier"] = solved_by[0] if solved_by else "unsolved"
    result = {"models": models, "attempts": attempts, "by_model": by_model, "by_task": by_task, "rows": rows}
    (RUNS_DIR / "ladder.json").write_text(json.dumps(result, indent=2))
    return result
