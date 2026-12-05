"""Automatic test strengthening for tasks that fail G5 (surviving mutants).

1. Show the writer model the spec, the correct solution and each surviving mutant's diff.
2. It writes a new hidden test module that tests ONLY behaviour the instruction states, aiming to
   fail on every surviving mutant (it may declare a mutant behaviourally equivalent instead).
3. Verify by execution: every new test passes on the correct solution; each survivor is re-run with
   the new tests; kills are counted from real runs, not from the model's claims. One repair round.
4. If the mutation gate now passes, the tests are added to the task (hidden, fail-to-pass) and the
   whole task is re-validated from scratch (G7, G8 judge on the new tests, G1-G6).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import diffutil, llm
from .config import ROOT, RUNS_DIR, load_repos
from .mutate import _patch_for, materialize, score
from .runner import PASS, run_tests
from .task import load_task, write_harbor

SYSTEM = """You strengthen a hidden test suite for a coding task. Some wrong implementations ("mutants")
currently pass all tests. Write ONE new pytest module with focused tests that:
- pass on the correct solution,
- fail on as many of the listed mutants as possible,
- check ONLY behaviour that the task instruction states or that follows directly from it
  (an engineer reading only the instruction must be able to satisfy them),
- use only the public interface named in the instruction; deterministic, no network, no sleeps.
If a mutant is behaviourally equivalent to the correct solution for every input the instruction
covers, list it in "equivalent" instead of writing a test for it."""

SCHEMA = {
    "type": "object",
    "properties": {
        "test_code": {"type": "string"},
        "equivalent": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["test_code", "equivalent"],
}


EQUIV_SYSTEM = """You decide whether a code mutation is BEHAVIOURALLY EQUIVALENT to the correct solution:
for every input and usage the task instruction covers, would the mutated code produce exactly the same
observable results (return values, identity where it matters, exceptions, side effects)?
Reason about the language semantics concretely (e.g. Enum members are singletons; inherited methods
may already provide the removed behaviour). Answer equivalent=true only if you are confident no test
written from the instruction could tell them apart."""

EQUIV_SCHEMA = {
    "type": "object",
    "properties": {"equivalent": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["equivalent", "reason"],
}


def _is_equivalent(task, row: dict) -> bool:
    from . import judge
    out = llm.complete(
        f"## Task instruction\n{task.instruction}\n\n## Correct solution\n```diff\n{task.solution_diff[:8000]}\n```\n\n"
        f"## Mutation (applied to the solved code)\n```diff\n{row.get('mutant_diff', '')}\n```",
        EQUIV_SYSTEM, schema=EQUIV_SCHEMA, model=judge.JUDGE_MODEL, salt=f"equiv:{task.id}:{row.get('name')}")
    row["equivalence_reason"] = out.get("reason", "")[:300]
    return bool(out.get("equivalent"))


def strengthen(task_dir: Path, max_rounds: int = 2, attempt: int = 0) -> dict:
    task = load_task(task_dir)
    g5 = task.gates.get("G5_mutation", {})
    survivors = g5.get("survivors", [])
    if g5.get("pass", True) or not survivors:
        return {"status": "not_needed"}
    spec = load_repos()[task.repo]
    test_root = spec.test_paths[0].rstrip("/")
    stem = f"{test_root}/test_tf_strength_{re.sub(r'[^a-z0-9]+', '_', task.id.lower())[-40:]}"
    n = sum(1 for p in task.test_tree if p.startswith(stem))  # repeat passes get a fresh file
    test_path = f"{stem}{'' if n == 0 else f'_{n + 1}'}.py"
    root = materialize(task)
    work = RUNS_DIR / task.repo / "strengthen" / task.id
    work.mkdir(parents=True, exist_ok=True)
    existing = "\n\n".join(list(task.test_tree.get(f, "")[:3000] for f in task.meta.get("hidden_files", []))[:2])
    mutants = "\n\n".join(f"### {s['name']} ({s['kind']}): {s['desc']}\n```diff\n{s['mutant_diff']}\n```"
                          for s in survivors)
    prompt = f"""## Task instruction
{task.instruction}

## Correct solution (diff against the starting code)
```diff
{task.solution_diff[:10000]}
```

## Existing hidden tests (excerpt)
```python
{existing[:5000]}
```

## Surviving mutants (each currently passes every test)
{mutants}

The new module will be saved as `{test_path}`."""
    log: dict = {"survivors_before": len(survivors), "rounds": []}
    try:
        solved_patch = work / "solved.diff"
        solved_patch.write_text(_patch_for(task, root, {}))
        for rnd in range(max_rounds):
            out = llm.complete(prompt, SYSTEM, schema=SCHEMA, salt=f"strengthen:{task.id}:{rnd}" + (f":a{attempt}" if attempt else ""))
            code = out["test_code"] if out["test_code"].endswith("\n") else out["test_code"] + "\n"
            tpatch = work / f"newtests_r{rnd}.diff"
            tpatch.write_text(diffutil.add(test_path, code))
            ok = run_tests(spec, work / f"solved_r{rnd}", patches=[solved_patch, tpatch], select=[test_path])
            new_ids = sorted(t for t in ok.outcomes if t.startswith(test_path))
            failing = [t for t in new_ids if ok.outcomes[t] != PASS]
            log["rounds"].append({"round": rnd, "new_tests": len(new_ids), "fail_on_solution": len(failing)})
            if new_ids and not failing:
                break
            prompt += (f"\n\nYour previous module:\n```python\n{code}\n```\n"
                       f"Problems: {len(failing)} test(s) fail on the CORRECT solution or none were collected:\n"
                       f"{llm.scrub(ok.log_tail[-2500:])}\nReturn a corrected module.")
        else:
            return {**log, "status": "rejected", "reason": "new tests fail on the correct solution"}

        # Re-run every survivor with the new tests: kills come from execution only.
        rows = [dict(r, killed=True) for r in g5.get("killed_rows", [])]
        for s in survivors:
            r = run_tests(spec, work / f"{s['name']}_r", patches=[ROOT / s["patch"], tpatch], select=[test_path])
            killed = bool(r.outcomes) and any(r.outcomes.get(t) != PASS for t in new_ids)
            rows.append({**s, "killed": killed})
        verdict = score(rows)
        equivalent = []
        if not verdict["pass"]:
            # Mutants that no test can kill may be behaviourally equivalent (classic mutation-testing
            # false negative). An independent judge must confirm each one; confirmed ones are excluded
            # from the score and reported, never silently dropped.
            for r in rows:
                if r.get("killed") is False and _is_equivalent(task, r):
                    r["killed"], r["equivalent"] = None, True
                    equivalent.append(r["name"])
            verdict = score(rows)
        log.update(survivors_after=len(verdict["survivors"]), equivalent_claims=out.get("equivalent", []),
                   equivalent_confirmed=equivalent, new_tests=len(new_ids))
        if not verdict["pass"]:
            return {**log, "status": "rejected", "reason": "survivors remain after strengthening"}

        # New tests that already pass in the starting state are regression checks (p2p), not f2p.
        start_patch = work / "start_only.diff"
        start_patch.write_text(task.start_diff)
        before = run_tests(spec, work / "start_state", patches=[start_patch, tpatch], select=[test_path])
        new_f2p = [t for t in new_ids if before.outcomes.get(t) != PASS]
        new_p2p = [t for t in new_ids if before.outcomes.get(t) == PASS]
        if not new_f2p and not verdict["pass"]:
            return {**log, "status": "rejected", "reason": "new tests do not fail in the starting state"}

        task.test_tree[test_path] = code
        task.f2p = sorted(set(task.f2p) | set(new_f2p))
        task.p2p = sorted((set(task.p2p) - set(new_ids)) | set(new_p2p))
        task.meta.setdefault("hidden_files", []).append(test_path)

        # The instruction must now specify what the new tests check (G8): repair it in place.
        from . import spec_repair
        from .testsrc import test_source
        from .profiles import profile_for
        prof = profile_for(spec)
        gate_tests = {t: s for t in task.f2p if (s := prof.test_source(t, task.test_tree))}
        instruction, _, repair_log = spec_repair.finalize(
            lambda sj: spec_repair.rerender(task.instruction, sj), spec_repair.current_spec(task.instruction),
            task.meta.get("solution_code", ""), gate_tests, salt=f"strengthen:{task.id}")
        task.instruction = instruction
        log.update(new_f2p=len(new_f2p), new_p2p=len(new_p2p), spec_repair=repair_log)
        task.meta["strengthened"] = {**log, "test_file": test_path}
        if equivalent:
            import hashlib
            task.meta["equivalent_mutants"] = sorted(
                set(task.meta.get("equivalent_mutants", [])) |
                {hashlib.sha1(r["mutant_diff"].encode()).hexdigest()[:16] for r in rows if r.get("equivalent")})
        task.gates = {}
        write_harbor(task, spec, out_root=task_dir.parent)
        return {**log, "status": "strengthened"}
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
