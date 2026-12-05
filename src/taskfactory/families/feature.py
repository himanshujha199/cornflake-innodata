"""Feature tasks (Track 1): new features / opt-in behaviour changes on the unmodified base commit.

  1. planner.plan(): survey the repo, pick N candidates that differ in subsystem and kind of change,
     independent distinctness check (see planner.py),
  2. per candidate: write spec + reference solution (search/replace edits) + a hidden test module (LLM),
     using the full source of the modules the candidate touches,
  3. execute: new tests must fail on the base commit and pass with the solution, with no regressions;
     real pytest output is fed back for up to MAX_REPAIRS repair rounds,
  4. spec repair: leak check + consistency judge, revising the spec until every test is specified,
  5. a candidate that cannot be built is replaced from the planner's reserve.
The starting state is always the untouched base commit; the new tests are hidden until verification.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import diffutil, judge, llm, planner, spec_repair
from ..config import BUILD_DIR, RUNS_DIR, RepoSpec
from ..edits import EditError, apply_edits
from ..envbuilder import build_env
from ..profiles import profile_for
from ..runner import PASS, run_tests
from ..task import Task
from ..testsrc import test_source, test_tree

FAMILY = "feature"
MAX_REPAIRS = 2


def _package_hint(rel: str) -> str:
    parts = Path(rel).with_suffix("").parts
    if parts[0] == "src":
        parts = parts[1:]
    return ".".join(parts)


def _style_excerpt(tree: dict[str, str], module: str, limit: int = 120) -> str:
    stem = Path(module).stem.lstrip("_")
    cands = [p for p in tree if p.endswith(".py") and stem in Path(p).stem] or \
            [p for p in tree if Path(p).name.startswith("test_")]
    if not cands:
        return ""
    p = sorted(cands, key=len)[0]
    return f"# {p}\n" + "".join(tree[p].splitlines(keepends=True)[:limit])


BUILD_SYSTEM = """You implement a feature in an existing Python library and write a precise task specification
plus hidden tests for it. The specification will be given to another engineer who must implement
the feature WITHOUT seeing your code or tests; the tests then grade their work.

Specification rules:
- Every behaviour the tests check must be stated in the requirements: exact return values and
  formats, exception types (and messages only if tested), defaults, edge cases, argument names.
- Describe behaviour in plain language; never include implementation code. Signatures go in "interface".
- The background reads like the user's feature request (who needs it, why). Do not tell the engineer
  which internal files or helper functions to change; the interface gives only the public API.
Code rules:
- Express the solution as search/replace edits on existing source files: "search" must be an exact,
  unique snippet of the current file (copy it character for character, including indentation);
  "replace" is the new text. To create a new source file use an empty "search".
- Match the codebase's style, typing and docstring conventions. Do not edit tests or unrelated code.
Feature scope:
- Implement the COMPLETE feature as described, including every rule, edge case and interaction listed
  in the request (help output, error messages, env vars, defaults, prompts, completion... whatever it names).
  Do not simplify the request to a minimal subset.
Test rules:
- One pytest module, 10-20 focused tests that together cover every rule and every interaction in the
  specification, using only the public API as a user would import it (CliRunner for CLI behaviour).
- Test only behaviour stated in the requirements. Deterministic, no network, no sleeps.
- Tests must fail on the current code (feature absent) and pass with your solution."""

BUILD_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "background": {"type": "string"},
        "requirements": {"type": "array", "items": {"type": "string"}, "minItems": 3},
        "interface": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                      "description": "each: a public signature with its import path, e.g. 'click.echo(message=None, file=None, *, new_flag: bool = False)'"},
        "examples": {"type": "array", "items": {"type": "string"}},
        "edits": {"type": "array", "minItems": 1, "items": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "search": {"type": "string"}, "replace": {"type": "string"}},
            "required": ["path", "search", "replace"],
        }},
        "test_code": {"type": "string", "description": "full content of the new pytest module"},
    },
    "required": ["title", "background", "requirements", "interface", "examples", "edits", "test_code"],
}

def _render(spec_json: dict) -> str:
    req = "\n".join(f"- {r}" for r in spec_json["requirements"])
    iface = "\n".join(f"```python\n{i.strip()}\n```" for i in spec_json["interface"])
    ex = "\n".join(f"- {e}" for e in spec_json.get("examples", [])) or "- (none)"
    return f"""# {spec_json['title']}

{spec_json['background']}

## Requirements
{req}

## Interface
{iface}

## Examples
{ex}

## Constraints
- Work in `/repo`. Add the feature to the existing source code; existing behaviour must not change.
- Do not edit or delete existing tests (you may add your own).
- The existing test suite can be run with `python -m pytest`.
"""


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40].strip("-")


def _added_code(diff: str) -> str:
    return "\n".join(l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))


def _try_build(spec, root, tree, baseline_stable, out, test_path, work):
    """Apply + execute one candidate. Returns (problems, result_dict)."""
    prof = profile_for(spec)
    src_files = [str(f.relative_to(root)) for f in prof.source_files(root)]
    src_prefixes = tuple(sorted({p.split("/")[0] + "/" for p in src_files}))
    exts = tuple(sorted({Path(p).suffix for p in src_files if Path(p).suffix}))
    try:
        files = apply_edits(root, out["edits"], allowed_prefixes=src_prefixes,
                            forbidden_prefixes=tuple(f"{t.rstrip('/')}/" for t in spec.test_paths),
                            syntax_error=prof.syntax_error, extensions=exts or (".py",))
    except EditError as e:
        return [f"Edit could not be applied: {e}"], None
    if len(files) > 3:
        return [f"Solution touches {len(files)} files; keep it to at most 3."], None
    sol = diffutil.join(*(diffutil.add(p, new) if old is None else diffutil.modify(p, old, new)
                          for p, (old, new) in files.items()))
    test_code = out["test_code"] if out["test_code"].endswith("\n") else out["test_code"] + "\n"
    tdiff = diffutil.add(test_path, test_code)
    work.mkdir(parents=True, exist_ok=True)
    (work / "solution.diff").write_text(sol)
    (work / "tests.diff").write_text(tdiff)

    after = run_tests(spec, work / "after", patches=[work / "solution.diff", work / "tests.diff"])
    if not after.patch_applied or not after.outcomes:
        return [f"Running the test suite with your solution failed:\n{llm.scrub(after.log_tail[-1500:])}"], None
    new_ids = sorted(t for t in after.outcomes if t.startswith(test_path))
    problems = []
    if not new_ids:
        problems.append("No tests were collected from the new test module:\n" + llm.scrub(after.log_tail[-1500:]))
    failing_new = [t for t in new_ids if after.outcomes[t] != PASS]
    if failing_new:
        problems.append(f"{len(failing_new)} new test(s) fail WITH your solution: {failing_new[:6]}\n"
                        f"pytest output (tail):\n{llm.scrub(after.log_tail[-2500:])}")
    regress = [t for t in baseline_stable if after.outcomes.get(t) != PASS]
    if regress:
        problems.append(f"Your solution breaks {len(regress)} existing test(s): {regress[:6]}")
    if problems:
        return problems, None

    before = run_tests(spec, work / "before", patches=[work / "tests.diff"])
    passing_before = [t for t in new_ids if before.outcomes.get(t) == PASS]
    f2p = [t for t in new_ids if t not in passing_before]
    if len(f2p) < 3:
        return [f"Only {len(f2p)} new test(s) fail on the current code; the tests must exercise the new "
                f"feature (tests passing without it: {passing_before[:6]})."], None
    return [], {"files": files, "solution_diff": sol, "test_code": test_code, "f2p": f2p,
                "p2p_extra": passing_before}


def _test_sources(spec: RepoSpec, test_path: str, code: str, ids: list[str]) -> dict[str, str]:
    tree = {test_path: code}
    prof = profile_for(spec)
    return {t: s for t in ids if (s := prof.test_source(t, tree))}


def build_one(spec: RepoSpec, env: dict, baseline: dict[str, str], cand: dict,
              idx: int, seed: int) -> tuple[Task | None, dict]:
    """Build and pre-validate one planned candidate."""
    root = BUILD_DIR / spec.name / "src"
    tree = test_tree(root, spec)
    stable = sorted(t for t, lab in baseline.items() if lab == "stable_pass")
    salt = f"{FAMILY}:{seed}:c{cand['id']}"
    log: dict = {"candidate": cand["id"], "title": cand["title"], "subsystem": cand["subsystem"],
                 "kind": cand["kind"], "idx": idx, "attempts": []}
    pkg = _package_hint(cand["modules"][0]).split(".")[0]
    sources = "\n\n".join(f"=== {m} (import path `{_package_hint(m)}`) ===\n{(root / m).read_text()}"
                           for m in cand["modules"])
    styles = "\n\n".join(dict.fromkeys(_style_excerpt(tree, m) for m in cand["modules"]))
    test_path = f"{spec.test_paths[0].rstrip('/')}/test_tf_{_slug(cand['title'])}.py"
    prompt = f"""Repository: {spec.name} ({spec.domain}); import package: `{pkg}`

Source of the modules involved:
{sources}

Existing test style (excerpt):
```python
{styles}
```

Feature request to implement:
Title: {cand['title']}
User story: {cand['user_story']}
Behaviour and rules: {cand['behaviour']}
Public interface: {cand['public_interface']}
Why it is non-trivial: {cand['why_nontrivial']}

The hidden test module will be saved as `{test_path}`."""
    out, result = None, None
    for attempt in range(MAX_REPAIRS + 1):
        out = llm.complete(prompt, BUILD_SYSTEM, schema=BUILD_SCHEMA, salt=f"{salt}:build:{attempt}")
        problems, result = _try_build(spec, root, tree, stable, out, test_path,
                                      RUNS_DIR / spec.name / "feature" / f"{salt.replace(':', '_')}_a{attempt}")
        log["attempts"].append({"attempt": attempt, "problems": [p[:400] for p in problems]})
        if not problems:
            break
        prompt = (prompt + "\n\nYour previous answer was:\n```json\n" + json.dumps(out)[:30000]
                  + "\n```\nIt has these problems:\n" + "\n\n".join(problems)
                  + "\n\nReturn a corrected, complete answer (all fields).")
    if result is None:
        log["status"], log["reason"] = "rejected", "build_failed_after_repairs"
        return None, log

    spec_json = {k: out[k] for k in ("title", "background", "requirements", "interface", "examples")}
    srcs = _test_sources(spec, test_path, result["test_code"], result["f2p"])
    instruction, spec_json, repair_log = spec_repair.finalize(
        _render, spec_json, _added_code(result["solution_diff"]), srcs, salt=salt)
    log["spec_repair"] = repair_log

    h = hashlib.sha1(f"{spec.name}|{spec.base_commit}|{salt}|{cand['title']}".encode()).hexdigest()[:6]
    task = Task(
        id=f"{spec.name}-feat-{_slug(cand['title'])[:30].strip('-')}-{h}", family=FAMILY,
        repo=spec.name, ref=spec.ref, sha=env["sha"], base_image=env["image"],
        instruction=instruction, start_diff="", solution_diff=result["solution_diff"],
        test_tree={**tree, test_path: result["test_code"]},
        f2p=result["f2p"], p2p=sorted(set(stable) | set(result["p2p_extra"])),
        meta={
            "subsystem": cand["subsystem"], "interaction": cand["kind"],
            "planned": {k: cand[k] for k in ("title", "user_story", "behaviour", "public_interface",
                                             "why_nontrivial", "difficulty", "modules")},
            "files_touched": sorted(result["files"]),
            "hidden_files": [test_path], "seed": seed, "index": idx,
            "generator_model": llm.model_id(llm.DEFAULT_MODEL), "judge_model": llm.model_id(judge.JUDGE_MODEL),
            "llm_backend": llm.backend(),
            "solution_code": _added_code(result["solution_diff"]),
            "spec": spec_json, "repairs": len(log["attempts"]) - 1,
            "spec_revised": len(repair_log) > 1, "spec_repair": repair_log,
        },
    )
    log["status"], log["task_id"] = "ok", task.id
    return task, log


def generate(spec: RepoSpec, n: int, seed: int = 0, max_probe: int = 0, workers: int = 4) -> tuple[list[Task], list[dict]]:
    """Plan a diverse portfolio of n features, build them, replace failures from the reserve."""
    env = build_env(spec)
    baseline = json.loads((RUNS_DIR / spec.name / "baseline" / "baseline.json").read_text())["tests"]
    portfolio = planner.plan(spec, n, seed)
    queue = list(portfolio["chosen"])
    reserve = list(portfolio["reserve"])
    tasks: list[Task] = []
    logs: list[dict] = []

    def run(args):
        cand, i = args
        try:
            return build_one(spec, env, baseline, cand, i, seed)
        except Exception as e:  # one bad generation must not sink the batch
            return None, {"candidate": cand["id"], "title": cand["title"], "idx": i, "status": "rejected",
                          "reason": f"error: {type(e).__name__}: {str(e)[:300]}"}

    idx = 0
    while queue and len(tasks) < n:
        batch = [(c, idx + j) for j, c in enumerate(queue)]
        idx += len(batch)
        queue = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(run, batch))
        for (cand, _), (task, log) in zip(batch, results):
            logs.append(log)
            if task:
                tasks.append(task)
                continue
            # Replace a failed candidate, keeping subsystems distinct across the final set.
            used = {t.meta["subsystem"] for t in tasks} | {c["subsystem"] for c, _ in batch if c is not cand}
            pick = next((r for r in reserve if r["subsystem"] not in used), reserve[0] if reserve else None)
            if pick is not None:
                reserve.remove(pick)
                queue.append(pick)
                log["replaced_by"] = pick["id"]
    tasks = tasks[:n]
    planner.record_history(spec, [t.meta["planned"]["title"] for t in tasks])
    (RUNS_DIR / spec.name / f"portfolio_seed{seed}.json").write_text(json.dumps({
        "chosen": [c["id"] for c in portfolio["chosen"]],
        "distinctness": portfolio["distinctness"], "plan_log": portfolio["log"],
        "candidates": portfolio["candidates"], "built": [t.id for t in tasks],
    }, indent=2))
    return tasks, logs
