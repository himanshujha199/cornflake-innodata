"""G6 second solution: can an independent agent solve the task from the instruction alone?

Cascade: cheap model first, escalate to a stronger one (each attempt is cached on disk).
- solved by any attempt  -> pass (the tests accept an implementation other than the reference)
- unsolved               -> a judge triages the best failed attempt:
    agent_mistake   : the instruction was clear; the agent got it wrong  -> pass (valid, hard task)
    spec_gap        : the tests need something the instruction does not say -> fail
    test_too_strict : the agent's behaviour satisfies the instruction but the tests reject it -> fail
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import judge, llm
from .agent import AGENT_RUNS, solve
from .task import Task
from .testsrc import test_source

CASCADE = [m for m in os.environ.get("TASKFACTORY_SOLVERS", "haiku,sonnet").split(",") if m]

TRIAGE_SYSTEM = """You diagnose why an engineer's implementation failed hidden tests for a coding task.
You see the task instruction, the engineer's patch, the failing tests and the test output.
Classify the PRIMARY cause:
- agent_mistake: the instruction clearly specifies the expected behaviour; the implementation is wrong.
- spec_gap: the failing tests require behaviour the instruction never states (or states ambiguously),
  so a careful engineer could not have known.
- test_too_strict: the implementation satisfies the instruction, but the tests insist on one particular
  implementation detail (exact internal structure, incidental formatting, private names).
Be fair to the task author: choose spec_gap / test_too_strict only with concrete evidence from the instruction text."""

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "cause": {"type": "string", "enum": ["agent_mistake", "spec_gap", "test_too_strict"]},
        "evidence": {"type": "string"},
    },
    "required": ["cause", "evidence"],
}


def _triage(task: Task, attempt_dir: Path) -> dict:
    verdict = json.loads((attempt_dir / "verdict.json").read_text())
    from .config import load_repos
    from .profiles import profile_for
    prof = profile_for(load_repos()[task.repo])
    failing = [t for t, o in verdict["f2p"].items() if o not in ("passed", "xpassed")]
    srcs = {}
    for t in failing:
        s = prof.test_source(t, task.test_tree)
        if s and s not in srcs.values():
            srcs[t] = s
        if len(srcs) >= 6:
            break
    tests_block = "\n\n".join(srcs.values())
    patch = (attempt_dir / "agent.diff").read_text()[:10000]
    prompt = f"""## Instruction
{task.instruction}

## Engineer's patch
```diff
{patch}
```

## Failing hidden tests ({len(failing)} failing; excerpt)
```python
{tests_block}
```

## Test output (tail)
```
{llm.scrub(verdict.get('pytest_tail', '')[-3500:])}
```"""
    return llm.complete(prompt, TRIAGE_SYSTEM, schema=TRIAGE_SCHEMA, model=judge.JUDGE_MODEL,
                        salt=f"triage:{task.id}:{attempt_dir.name}")


def second_solution_gate(task: Task, task_dir: Path) -> dict:
    from .agent import SolverUnavailable
    attempts = []
    for model in CASCADE:
        try:
            r = solve(task_dir, task.id, model=model, attempt=0)
        except SolverUnavailable as e:
            # Optional gate: without Claude Code (and no recorded run) it is skipped, not failed.
            return {"pass": True, "skipped": True, "reason": str(e), "attempts": attempts}
        attempts.append({"model": model, "reward": r.reward, "f2p_pass_rate": r.f2p_pass_rate,
                         "p2p_failures": r.p2p_failures, "cost_usd": r.cost_usd, "status": r.status})
        if r.reward == 1:
            return {"pass": True, "solved_by": model, "attempts": attempts}
    # Unsolved: triage the attempt that got furthest.
    best = max(attempts, key=lambda a: (a["f2p_pass_rate"], -a["p2p_failures"]))
    best_dir = AGENT_RUNS / task.id / f"{best['model']}_a0"
    if not (best_dir / "verdict.json").exists():
        return {"pass": True, "solved_by": None, "attempts": attempts,
                "triage": {"cause": "agent_mistake", "evidence": "no agent produced a patch"}}
    tri = _triage(task, best_dir)
    return {"pass": tri["cause"] == "agent_mistake", "solved_by": None, "attempts": attempts,
            "triage": tri}
