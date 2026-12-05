"""`factory` command line."""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import load_repos


def _select(names: list[str], include_holdout: bool):
    repos = load_repos()
    if names:
        missing = [n for n in names if n not in repos]
        if missing:
            sys.exit(f"unknown repo(s): {', '.join(missing)}. Known: {', '.join(repos)}")
        return [repos[n] for n in names]
    return [r for r in repos.values() if include_holdout or not r.holdout]


def cmd_list(args) -> None:
    for r in load_repos().values():
        flag = "  [holdout]" if r.holdout else ""
        print(f"{r.name:<14} {r.ref:<8} {r.license:<14} {r.domain}{flag}")


def _parallel(fn, specs, workers: int):
    failures = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, s): s for s in specs}
        for f in as_completed(futs):
            s = futs[f]
            try:
                yield s, f.result()
            except Exception as e:  # report and continue with other repos
                failures += 1
                print(f"[{s.name}] FAILED: {e}", file=sys.stderr)
    if failures:
        sys.exit(1)


def cmd_build_env(args) -> None:
    from .envbuilder import build_env

    specs = _select(args.repos, args.include_holdout)
    for s, info in _parallel(lambda s: build_env(s, force=args.force), specs, args.workers):
        state = "built" if info["built"] else "cached"
        print(f"[{s.name}] {state}: {info['image']}  sha={info['sha'][:12]}")


def cmd_baseline(args) -> None:
    from .baseline import run_baseline

    specs = _select(args.repos, args.include_holdout)
    for s, res in _parallel(lambda s: run_baseline(s, args.reruns), specs, args.workers):
        c = res["label_counts"]
        durs = ", ".join(f"{d:.0f}s" for d in res["run_durations_s"])
        print(f"[{s.name}] stable_pass={c.get('stable_pass', 0)} stable_fail={c.get('stable_fail', 0)} "
              f"flaky={c.get('flaky', 0)} unstable_id={c.get('unstable_id', 0)} "
              f"skipped={c.get('skipped', 0)}  runs: {durs}")


def _validate_dirs(dirs, k: int, workers: int, deep: bool = True) -> list[dict]:
    from .validate import validate

    def one(d):
        try:
            return d, validate(d, k=k, deep=deep)
        except Exception as e:  # keep going; record the crash as a failed gate
            return d, {"G0_harness": {"pass": False, "error": str(e)[:500]}}

    rows = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for d, gates in ex.map(one, dirs):
            ok = all(g["pass"] for g in gates.values())
            failed = [k_ for k_, g in gates.items() if not g["pass"]]
            print(f"  {'VALID  ' if ok else 'INVALID'} {d.name}" + (f"  failed: {', '.join(failed)}" if failed else ""))
            rows.append({"task": d.name, "valid": ok, "failed_gates": failed})
    return rows


FAMILIES = ("feature",)


def _generate_family(spec, family: str, args) -> None:
    import json
    from .config import RUNS_DIR
    from .families import feature
    from .task import TASKS_DIR, write_harbor

    fam = {"feature": feature}[family]
    what = f"probing up to {args.probe} candidates" if family in ("ablation", "commit") else f"building {args.n} task(s)"
    print(f"[{spec.name}] {family}: {what} ...")
    tasks, records = fam.generate(spec, n=args.n, seed=args.seed, max_probe=args.probe, workers=args.workers)
    reasons: dict[str, int] = {}
    for r in records:
        key = r["status"] if r["status"] == "ok" else r["reason"]
        reasons[key] = reasons.get(key, 0) + 1
    print(f"[{spec.name}] generation: {reasons}; packaging {len(tasks)} task(s)")
    dirs = [write_harbor(t, spec) for t in tasks]
    rows = _validate_dirs(dirs, k=args.k, workers=args.workers, deep=not args.fast) if not args.no_validate else []
    if rows and not args.fast:
        rows = _auto_strengthen(dirs, rows, args)
    funnel = {
        "repo": spec.name, "family": family, "seed": args.seed,
        "probed": len(records), "probe_outcomes": reasons,
        "packaged": len(tasks), "valid": sum(r["valid"] for r in rows),
        "tasks": rows, "probe_records": records,
    }
    (RUNS_DIR / spec.name / f"funnel_{family}_seed{args.seed}.json").write_text(json.dumps(funnel, indent=2))
    print(f"[{spec.name}] valid {funnel['valid']}/{len(tasks)}  -> {TASKS_DIR / spec.name}")


def _auto_strengthen(dirs, rows, args) -> list[dict]:
    """Tasks whose first failed gate is G5 get verified extra tests, then a full re-validation."""
    from .strengthen import strengthen
    by_name = {d.name: d for d in dirs}
    retry = [by_name[r["task"]] for r in rows if r["failed_gates"][:1] == ["G5_mutation"]]
    if not retry:
        return rows
    print(f"  strengthening {len(retry)} task(s) with surviving mutants ...")
    fixed = [d for d in retry if strengthen(d)["status"] == "strengthened"]
    if fixed:
        again = {r["task"]: r for r in _validate_dirs(fixed, k=args.k, workers=args.workers)}
        rows = [again.get(r["task"], r) for r in rows]
    return rows


def _print_spend() -> None:
    from . import llm
    s = llm.spend()
    near = f" ({s['near']} by nearest recorded match)" if s.get("near") else ""
    print(f"LLM: {s['calls']} new call(s), {s['cached']} cached{near}, ${s['usd']:.3f}")


def cmd_generate(args) -> None:
    for spec in _select(args.repos, args.include_holdout):
        _generate_family(spec, args.family, args)
    _print_spend()


def cmd_run(args) -> None:
    """Everything, end to end: env → baseline → each family → validation → summary."""
    from .baseline import run_baseline
    from .config import RUNS_DIR
    from .envbuilder import build_env
    from .summary import write_and_print

    for spec in _select(args.repos, args.include_holdout):
        info = build_env(spec)
        print(f"[{spec.name}] env {'built' if info['built'] else 'cached'}: {info['image']}")
        if args.rebaseline or not (RUNS_DIR / spec.name / "baseline" / "baseline.json").exists():
            res = run_baseline(spec, args.reruns)
            print(f"[{spec.name}] baseline: {res['label_counts']}")
        for family in args.families:
            _generate_family(spec, family, args)
    _print_spend()
    write_and_print()


def cmd_summary(args) -> None:
    from .summary import write_and_print
    write_and_print()


def cmd_strengthen(args) -> None:
    import json
    from pathlib import Path
    from .strengthen import strengthen

    dirs = [Path(p) for p in args.task_dirs]
    todo = [d for d in dirs if not json.loads((d / "factory.json").read_text()).get("gates", {})
            .get("G5_mutation", {"pass": True})["pass"]]
    print(f"{len(todo)} of {len(dirs)} task(s) failed G5; strengthening ...")
    done = []
    for d in todo:
        res = strengthen(d, attempt=args.attempt)
        print(f"  {res['status']:<13} {d.name}  survivors {res.get('survivors_before')} -> "
              f"{res.get('survivors_after', '-')}  {res.get('reason', '')}")
        if res["status"] == "strengthened":
            done.append(d)
    if done:
        print("re-validating strengthened tasks (all gates) ...")
        _validate_dirs(done, k=args.k, workers=args.workers)
    _print_spend()


def cmd_harbor(args) -> None:
    """Run the official Harbor matrix (nop/oracle) or a Harbor agent on task packages."""
    from pathlib import Path
    from .harbor_gate import harbor_agent, harbor_check
    for d in (Path(p) for p in args.task_dirs):
        if args.agent in ("nop", "oracle"):
            r = harbor_check(d, args.agent)
            print(f"  {'PASS' if r['pass'] else 'FAIL'} {args.agent:<6} reward={r.get('reward')} "
                  f"(expected {r.get('expected')})  {d.name}")
        else:
            r = harbor_agent(d, args.agent, args.model, args.attempts)
            print(f"  {args.agent} {args.model} rewards={r['rewards']}  {d.name}")


def cmd_ladder(args) -> None:
    from pathlib import Path
    from .ladder import run_ladder
    res = run_ladder([Path(p) for p in args.task_dirs], args.models.split(","), args.attempts, args.workers)
    models = res["models"]
    print(f"{'task':<52}" + "".join(f"{m:>9}" for m in models) + "   tier")
    for t, row in res["by_task"].items():
        cells = "".join(f"{max(row[m]) if row[m] else 0:>9.2f}" for m in models)
        print(f"{t[:51]:<52}{cells}   {row['tier']}")
    for m, s in res["by_model"].items():
        print(f"  {m:<7} solved {s['solved']}/{s['runs']}  mean reward {s['mean_reward']}  cost ${s['cost_usd']}")


def cmd_evidence(args) -> None:
    from .evidence import build
    print(f"evidence report -> {build(args.repo)}")


def cmd_export(args) -> None:
    from pathlib import Path
    from .export import export
    r = export(Path(args.dest).expanduser().resolve(), Path(args.trace) if args.trace else None,
               commit=not args.no_commit, personal=args.with_personal)
    print(f"exported {r['files']} files to {r['dest']} (replay cache entries: {r['replay_cache_entries']}, "
          f"recorded agent runs: {r['agent_runs']})")


def cmd_workspace(args) -> None:
    from pathlib import Path
    from .handson import make_workspace
    ws = make_workspace(Path(args.task_dir), Path(args.dest) if args.dest else None)
    print(f"workspace: {ws}\n  read   {ws}/TASK.md\n  test   cd {ws} && ./run_tests.sh -q\n"
          f"  grade  uv run factory grade {args.task_dir}" + (f" {args.dest}" if args.dest else ""))


def cmd_grade(args) -> None:
    from pathlib import Path
    from .handson import grade, print_grade
    print_grade(grade(Path(args.task_dir), Path(args.dest) if args.dest else None))


def cmd_doctor(args) -> None:
    from .doctor import run
    sys.exit(run(ping=args.ping))


def cmd_validate(args) -> None:
    from pathlib import Path

    dirs = [Path(p) for p in args.task_dirs]
    rows = _validate_dirs(dirs, k=args.k, workers=args.workers, deep=not args.fast)
    print(f"valid {sum(r['valid'] for r in rows)}/{len(rows)}")


def main(argv: list[str] | None = None) -> None:
    from .config import ROOT
    from .dotenv import load_dotenv
    load_dotenv(ROOT / ".env")  # before any module reads settings from the environment
    p = argparse.ArgumentParser(prog="factory", description="Coding Task Factory")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("doctor", help="check this machine (docker, harbor, keys, models) and how to fix issues")
    sp.add_argument("--ping", action="store_true", help="also make one tiny live model call")
    sp.set_defaults(fn=cmd_doctor)

    sp = sub.add_parser("list", help="list configured repos")
    sp.set_defaults(fn=cmd_list)

    def common(sp):
        sp.add_argument("repos", nargs="*", help="repo names (default: all non-holdout)")
        sp.add_argument("--include-holdout", action="store_true")
        sp.add_argument("--workers", type=int, default=4)

    sp = sub.add_parser("build-env", help="build one Docker image per repo")
    common(sp)
    sp.add_argument("--force", action="store_true", help="rebuild even if the image exists")
    sp.set_defaults(fn=cmd_build_env)

    sp = sub.add_parser("baseline", help="run each repo's tests N times and classify them")
    common(sp)
    sp.add_argument("--reruns", type=int, default=3)
    sp.set_defaults(fn=cmd_baseline)

    def gen_opts(sp):
        sp.add_argument("-n", type=int, default=5, help="tasks per repo (per family)")
        sp.add_argument("--seed", type=int, default=0)
        sp.add_argument("--probe", type=int, default=30, help="ablation: candidates to probe per repo")
        sp.add_argument("-k", type=int, default=3, help="repeat runs for the stability gate")
        sp.add_argument("--no-validate", action="store_true")
        sp.add_argument("--fast", action="store_true", help="skip G5 mutation + G6 agent solve")

    sp = sub.add_parser("generate", help="generate + package + validate tasks for one family")
    sp.add_argument("family", choices=list(FAMILIES))
    common(sp)
    gen_opts(sp)
    sp.set_defaults(fn=cmd_generate)

    sp = sub.add_parser("run", help="end to end: build env, baseline, generate all families, validate, summarise")
    common(sp)
    gen_opts(sp)
    sp.add_argument("--families", nargs="+", choices=list(FAMILIES), default=list(FAMILIES))
    sp.add_argument("--reruns", type=int, default=3, help="baseline reruns")
    sp.add_argument("--rebaseline", action="store_true")
    sp.set_defaults(fn=cmd_run)

    sp = sub.add_parser("strengthen", help="add verified tests that kill surviving mutants (G5 failures)")
    sp.add_argument("task_dirs", nargs="+")
    sp.add_argument("-k", type=int, default=3)
    sp.add_argument("--workers", type=int, default=4)
    sp.add_argument("--attempt", type=int, default=0, help="non-zero = fresh LLM generation (new cache key)")
    sp.set_defaults(fn=cmd_strengthen)

    sp = sub.add_parser("harbor", help="run real Harbor: nop/oracle matrix, or an agent (e.g. claude-code)")
    sp.add_argument("task_dirs", nargs="+")
    sp.add_argument("--agent", default="oracle", help="nop | oracle | any Harbor agent name (claude-code, codex, ...)")
    sp.add_argument("--model", default="anthropic/claude-haiku-5-5", help="model for agent runs")
    sp.add_argument("-k", "--attempts", type=int, default=1)
    sp.set_defaults(fn=cmd_harbor)

    sp = sub.add_parser("ladder", help="run several agent models on tasks; solve-rate matrix")
    sp.add_argument("task_dirs", nargs="+")
    sp.add_argument("--models", default="haiku,sonnet,opus")
    sp.add_argument("-k", "--attempts", type=int, default=1)
    sp.add_argument("--workers", type=int, default=3)
    sp.set_defaults(fn=cmd_ladder)

    sp = sub.add_parser("evidence", help="build the validation-evidence pack (evidence/REPORT.md)")
    sp.add_argument("--repo", default="click")
    sp.set_defaults(fn=cmd_evidence)

    sp = sub.add_parser("export", help="write a clean public copy (scrubbed, minimal replay cache, local git commit)")
    sp.add_argument("dest")
    sp.add_argument("--trace", help="file of LLM cache keys used by a replay run (TASKFACTORY_LLM_TRACE)")
    sp.add_argument("--no-commit", action="store_true", help="don't create a .git repository in the export")
    sp.add_argument("--with-personal", action="store_true", help="include _personal/ (owner notes, KT)")
    sp.set_defaults(fn=cmd_export)

    sp = sub.add_parser("workspace", help="copy a task's starting repo into a folder to solve it yourself")
    sp.add_argument("task_dir")
    sp.add_argument("dest", nargs="?")
    sp.set_defaults(fn=cmd_workspace)

    sp = sub.add_parser("grade", help="score your workspace changes with the task's own verifier")
    sp.add_argument("task_dir")
    sp.add_argument("dest", nargs="?")
    sp.set_defaults(fn=cmd_grade)

    sp = sub.add_parser("summary", help="aggregate funnel + gate results across all tasks")
    sp.set_defaults(fn=cmd_summary)

    sp = sub.add_parser("validate", help="(re)run validation gates on task directories")
    sp.add_argument("task_dirs", nargs="+")
    sp.add_argument("-k", type=int, default=3)
    sp.add_argument("--fast", action="store_true", help="skip G5 mutation + G6 agent solve")
    sp.add_argument("--workers", type=int, default=4)
    sp.set_defaults(fn=cmd_validate)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
