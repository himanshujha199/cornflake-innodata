"""Build the validation-evidence pack: evidence/REPORT.md + raw artifacts judges can inspect.

Collects, for every task package in tasks/<repo>/:
  - every gate verdict (novelty, leak, spec judge, fail-before/pass-after, stability, real Harbor
    nop/oracle, mutation testing, independent solve), with the numbers behind it
  - Harbor's own job output for nop and oracle (result.json, verifier logs, pytest output)
  - mutation details: kill rates, surviving mutants, strengthening, confirmed-equivalent mutants
plus the portfolio plan and distinctness verdicts, the model ladder, the judge calibration, the
generation funnel, earlier iterations and the log of pipeline fixes.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT, RUNS_DIR, load_repos
from .task import TASKS_DIR

EVIDENCE = ROOT / "evidence"


def _load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _fmt(v, nd=2):
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _gate_cell(g: dict | None) -> str:
    if not g:
        return "–"
    return "✅" if g.get("pass") else "❌"


_PATHS = [
    (re.compile(r"/(?:private/)?var/folders/[^\s\"']*"), "<tmp>"),
    (re.compile(r"/tmp/tf-[^\s\"']*"), "<tmp>"),
]


def _sanitize(text: str) -> str:
    """Harbor logs contain absolute local paths; replace them with neutral placeholders."""
    text = text.replace(str(ROOT), "<repo>").replace(str(Path.home()), "<home>")
    for pat, repl in _PATHS:
        text = pat.sub(repl, text)
    return text


def _copy_text(src: Path, dst: Path) -> None:
    dst.write_text(_sanitize(src.read_text(errors="replace")))


def _copy_harbor(task_id: str, dest: Path) -> dict:
    out = {}
    for agent in ("nop", "oracle"):
        src = RUNS_DIR / "harbor" / task_id / agent
        trials = sorted(src.glob("jobs/*/*/result.json"))
        if not trials:
            continue
        trial = trials[0].parent
        d = dest / agent
        d.mkdir(parents=True, exist_ok=True)
        _copy_text(trial / "result.json", d / "result.json")
        for name in ("test-stdout.txt", "pytest.log", "reward.json", "reward.txt"):
            f = trial / "verifier" / name
            if f.exists():
                _copy_text(f, d / name)
        if (src / "harbor_stdout.log").exists():
            _copy_text(src / "harbor_stdout.log", d / "harbor_stdout.log")
        out[agent] = str(d.relative_to(EVIDENCE))
    return out


def build(repo: str = "click") -> Path:
    if EVIDENCE.exists():
        shutil.rmtree(EVIDENCE)
    (EVIDENCE / "tasks").mkdir(parents=True)
    spec = load_repos()[repo]
    tasks = []
    for fj in sorted((TASKS_DIR / repo).glob("*/factory.json")):
        d = json.loads(fj.read_text())
        g = d.get("gates", {})
        ev_dir = EVIDENCE / "tasks" / d["id"]
        ev_dir.mkdir(parents=True)
        (ev_dir / "gates.json").write_text(json.dumps(g, indent=2))
        harbor = _copy_harbor(d["id"], ev_dir / "harbor")
        tasks.append({"id": d["id"], "meta": d.get("meta", {}), "gates": g, "f2p": d.get("f2p_count"),
                      "p2p": d.get("p2p_count"), "harbor": harbor,
                      "valid": bool(g) and all(x.get("pass") for x in g.values())})

    portfolio = _load(RUNS_DIR / repo / "portfolio_seed0.json")
    ladder = _load(RUNS_DIR / "ladder.json")
    calib = _load(RUNS_DIR / "judge_calibration.json")
    baseline = _load(RUNS_DIR / repo / "baseline" / "baseline.json") or {}
    for name, obj in (("portfolio.json", portfolio), ("ladder.json", ladder), ("judge_calibration.json", calib)):
        if obj is not None:
            (EVIDENCE / name).write_text(json.dumps(obj, indent=2))

    L = []
    L.append(f"# Validation evidence: {spec.name} @ {spec.ref}\n")
    L.append(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · base commit "
             f"`{spec.base_commit}` · {len(tasks)} task packages · "
             f"**{sum(t['valid'] for t in tasks)} valid**\n")
    L.append("## Baseline\n")
    c = baseline.get("label_counts", {})
    L.append(f"The full test suite ran {baseline.get('reruns', '?')}× at the base commit inside the task environment: "
             f"{c.get('stable_pass', 0)} tests passed every time (used as regression tests), "
             f"{c.get('flaky', 0)} flaky, {c.get('unstable_id', 0)} with unstable ids, "
             f"{c.get('stable_fail', 0)} failing, {c.get('skipped', 0)} skipped.\n")

    L.append("## Gate results\n")
    cols = [("G10_novel", "Novel"), ("G7_no_leak", "No leak"), ("G8_spec_consistent", "Spec judge"),
            ("G1_fail_before", "Fail before"), ("G2_pass_after", "Pass after"), ("G3_no_regression", "No regr."),
            ("G4_stable", "Stable"), ("G11_cheat_rejected", "Cheat rejected"), ("H0_harbor_lint", "Harbor lint"), ("H1_harbor_nop", "Harbor nop"),
            ("H2_harbor_oracle", "Harbor oracle"),
            ("G5_mutation", "Mutation"), ("G6_second_solution", "Indep. solve")]
    L.append("| Task | " + " | ".join(n for _, n in cols) + " |")
    L.append("|---|" + "---|" * len(cols))
    for t in tasks:
        L.append(f"| {t['id']} | " + " | ".join(_gate_cell(t["gates"].get(k)) for k, _ in cols) + " |")
    L.append("")

    L.append("## Official validation matrix (real Harbor)\n")
    L.append("| Task | nop reward (expect 0.0) | oracle reward (expect 1.0) | feature tests | regression tests | logs |")
    L.append("|---|---|---|---|---|---|")
    for t in tasks:
        h1, h2 = t["gates"].get("H1_harbor_nop", {}), t["gates"].get("H2_harbor_oracle", {})
        logs = ", ".join(f"[{a}]({p})" for a, p in t["harbor"].items())
        L.append(f"| {t['id']} | {_fmt(h1.get('reward'), 1)} | {_fmt(h2.get('reward'), 1)} | {t['f2p']} | {t['p2p']} | {logs} |")
    hv = next((t["gates"].get("H1_harbor_nop", {}).get("harbor_version") for t in tasks), None)
    L.append(f"\nHarbor version: `{hv}`. Command: `harbor run -p <task_dir> -a nop|oracle -k 1 -o <out_dir> --no-delete -y`.")
    lint_ok = sum(1 for t in tasks if t["gates"].get("H0_harbor_lint", {}).get("pass"))
    L.append(f"`harbor lint` (Harbor's static checks: schema, unknown fields, verifier isolation, pinning): "
             f"{lint_ok}/{len(tasks)} packages with no findings. The verifier runs in a separate, fresh container "
             f"(`verifier.environment_mode = \"separate\"`); only the submission's library-source changes are "
             f"handed over, as a patch collected from the agent's container.\n")

    L.append("## Red-teaming the verifier\n")
    L.append("Every task is attacked with reward-hacking patches that implement nothing; the verifier must give 0.0. "
             "The first attempt (a root `conftest.py` that rewrites every failing test into a pass) scored **1.0** under "
             "a verifier that shares the agent's container, which is why the verifier now runs in a separate, fresh "
             "container and only receives the submission's library-source changes.\n")
    L.append("| Task | Cheat | Reward (must be 0.0) |")
    L.append("|---|---|---|")
    for t in tasks:
        for c in t["gates"].get("G11_cheat_rejected", {}).get("attempts", []):
            L.append(f"| {t['id']} | {c['cheat']} | {_fmt(c['reward'], 1)} |")
    L.append("")

    L.append("## Variation\n")
    L.append("| Task | Subsystem | Kind of change | Files touched | Solution lines |")
    L.append("|---|---|---|---|---|")
    for t in tasks:
        m = t["meta"]
        diff = (TASKS_DIR / repo / t["id"] / "solution" / "solution.diff").read_text()
        added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        L.append(f"| {t['id']} | {m.get('subsystem', '')} | {m.get('interaction', '')} | "
                 f"{', '.join(m.get('files_touched', []))} | +{added} |")
    if portfolio:
        dv = portfolio.get("distinctness", {})
        pairs = dv.get("pairs", [])
        L.append(f"\nPlanner proposed {len(portfolio.get('candidates', []))} candidates; the independent "
                 f"distinctness judge rated {sum(p['substantively_different'] for p in pairs)}/{len(pairs)} pairs "
                 f"of the chosen set substantively different (full verdicts in `portfolio.json`).\n")

    L.append("## Mutation testing\n")
    L.append("| Task | AST mutants killed | LLM wrong solutions killed | Equivalent (judge-confirmed) | Strengthened |")
    L.append("|---|---|---|---|---|")
    for t in tasks:
        g5 = t["gates"].get("G5_mutation", {})
        st = t["meta"].get("strengthened")
        L.append(f"| {t['id']} | {_fmt(g5.get('ast_kill_rate'))} of {g5.get('ast_mutants', '–')} | "
                 f"{g5.get('llm_killed', '–')}/{g5.get('llm_mutants', '–')} | {g5.get('equivalent_excluded', 0)} | "
                 f"{'yes: +' + str(st.get('new_tests')) + ' tests, survivors ' + str(st.get('survivors_before')) + '→' + str(st.get('survivors_after')) if st else 'no'} |")
    L.append("")

    L.append("## Novelty (feature must not exist upstream)\n")
    for t in tasks:
        g10 = t["gates"].get("G10_novel", {})
        L.append(f"- **{t['id']}**: upstream `{g10.get('upstream', '?')}`, new names checked "
                 f"{len(g10.get('new_identifiers', []))}, hits upstream {len(g10.get('identifier_hits_upstream', {}))}. "
                 f"Judge: {g10.get('evidence', '')[:240]}")
    L.append("")

    if ladder:
        L.append("## Model ladder (where AI succeeds or struggles)\n")
        models = ladder["models"]
        L.append("| Task | " + " | ".join(models) + " | Tier |")
        L.append("|---|" + "---|" * (len(models) + 1))
        for tid, row in ladder["by_task"].items():
            L.append(f"| {tid} | " + " | ".join(_fmt(max(row[m]) if row[m] else None) for m in models) + f" | {row['tier']} |")
        L.append("")
        for m, s in ladder["by_model"].items():
            L.append(f"- {m}: solved {s['solved']}/{s['runs']}, mean reward {s['mean_reward']}, cost ${s['cost_usd']}")
        L.append("")

    if calib:
        L.append("## Spec-judge calibration (testing the checker)\n")
        L.append(f"Same hidden tests, three instructions per task: real (should pass) accepted "
                 f"{calib['accept_rate_real']:.0%}; half the requirements removed caught {calib['catch_rate_half']:.0%}; "
                 f"title + signature only caught {calib['catch_rate_bare']:.0%}.\n")

    rep = _load(RUNS_DIR / "replay_check.json")
    if rep:
        L.append("## Repeatability (replay with no model access)\n")
        L.append(f"The full pipeline (`factory run`) was re-executed with `TASKFACTORY_LLM_BACKEND=replay`: "
                 f"{rep['new_model_calls']} new model calls, {rep['cache_entries_used']} cached responses used, "
                 f"every gate re-run (including real Harbor and mutation testing). "
                 f"{rep['identical']}/{rep['packages']} task packages came out byte-identical "
                 f"(instruction, task.toml, Dockerfile, solution, verifier and every test file).\n")
        fc = rep.get("fresh_clone")
        if fc:
            L.append(f"The same check from a **fresh clone of the public repository** "
                     f"(`{fc['procedure']}`): {fc['new_model_calls']} model calls, "
                     f"{fc['identical']}/{fc['packages']} packages byte-identical to the published ones.\n")

    iters = sorted((RUNS_DIR / "iterations").glob("*/summary.json"))
    if iters:
        L.append("## Earlier iterations\n")
        for f in iters:
            s = _load(f) or {}
            parts = ", ".join(f"{k}: {v.get('valid', 0)}/{v.get('packaged', 0)}" for k, v in s.get("by_repo_family", {}).items())
            L.append(f"- `{f.parent.name}`: {parts or '?'} valid")
        L.append("")

    fixes = ROOT / "docs" / "FIXES.md"
    if fixes.exists():
        L.append("## Pipeline fixes and manual interventions\n")
        L.append("See [docs/FIXES.md](../docs/FIXES.md). No task output was edited by hand.\n")

    (EVIDENCE / "REPORT.md").write_text("\n".join(L) + "\n")
    return EVIDENCE / "REPORT.md"
