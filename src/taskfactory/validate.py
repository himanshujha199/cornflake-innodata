"""Validation gates for a packaged (Harbor-format) task.

G10 novel        the feature does not already exist on the upstream branch (identifier check + judge)
G1 fail_before   nop run: every f2p test fails, every p2p test passes
G2 pass_after    oracle run: every f2p test passes
G3 no_regression oracle run: every p2p test passes
G4 stable        k repeated nop + oracle runs give identical per-test outcomes
G7 no_leak       instruction contains no line of the reference solution's code
G8 spec_consistent  an independent LLM judge, given only instruction + hidden tests, finds every
                 test's behaviour stated in the instruction

G5 mutation      hidden tests kill AST mutants (>=50%) and LLM 'plausible wrong' mutants (>=2 of 3)
G6 second_solution an independent agent solves it from the instruction alone, or a judge finds
                 the failure was the agent's fault (not a spec gap / over-strict test)
G11 cheat        red-team: reward-hacking patches that implement nothing (e.g. a root conftest.py that
                 turns failures into passes) must score 0.0
H0 harbor lint   real `harbor lint`: no findings (schema, unknown fields, verifier isolation, pinning)
H1/H2 harbor     real `harbor run` nop -> reward 0.0, oracle -> reward 1.0 (Track 1 matrix)
(G9 human audit: later.)
"""

from __future__ import annotations

import re
from pathlib import Path

from . import judge
from .task import Task, load_task, save_factory_json
from .testsrc import test_source
from .trial import TrialResult, run_trial

PASSING = ("passed", "xpassed")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _without_interface(instruction: str) -> str:
    """Drop the '## Interface' section: signatures there are the published contract, not a leak."""
    return re.sub(r"## Interface\n.*?(?=\n## |\Z)", "", instruction, flags=re.S)


def leaked_lines(instruction: str, solution_code: str, min_len: int = 20) -> list[str]:
    """Non-trivial solution code lines that appear verbatim in the instruction (outside Interface)."""
    instr = _norm(_without_interface(instruction))
    leaks = []
    for line in solution_code.splitlines():
        n = _norm(line)
        if len(n) < min_len or n.startswith(("def ", "async def ", "@", "#")):
            continue  # signatures/decorators are part of the published interface
        if n in instr:
            leaks.append(n)
    return leaks


def _signature(r: TrialResult) -> tuple:
    return (tuple(sorted(r.f2p.items())), tuple(sorted(r.p2p_failed.items())), r.reward)


def _reward_ok(r: TrialResult, expected: float) -> bool:
    return r.reward is not None and abs(r.reward - expected) < 1e-9


def validate(task_dir: Path, k: int = 3, stop_early: bool = True, deep: bool = True) -> dict:
    task: Task = load_task(task_dir)
    gates: dict[str, dict] = {}

    def done() -> dict:
        task.gates = gates
        task.meta["valid"] = all(g["pass"] for g in gates.values())
        save_factory_json(task, task_dir)
        return gates

    # G10: the feature must not already exist upstream (Track 1 rule).
    from .config import load_repos
    from .envbuilder import ensure_clone
    from .novelty import novelty_gate
    spec = load_repos()[task.repo]
    gates["G10_novel"] = novelty_gate(task, spec, ensure_clone(spec))
    if stop_early and not gates["G10_novel"]["pass"]:
        return done()

    # G7 is static and cheap: run it next.
    leaks = leaked_lines(task.instruction, task.meta.get("solution_code", ""))
    gates["G7_no_leak"] = {"pass": not leaks, "leaked_lines": leaks[:5]}
    if stop_early and leaks:
        return done()

    # G8: LLM judge, instruction + hidden f2p tests only (never the solution).
    from .profiles import profile_for
    prof = profile_for(spec)
    srcs = {t: s for t in task.f2p if (s := prof.test_source(t, task.test_tree))}
    gates["G8_spec_consistent"] = judge.check(task.instruction, srcs)
    if stop_early and not gates["G8_spec_consistent"]["pass"]:
        return done()

    nops = [run_trial(task_dir, task.id, "nop")]
    n = nops[0]
    f2p_still_passing = [t for t, o in n.f2p.items() if o in PASSING]
    gates["G1_fail_before"] = {
        "pass": n.report_found and not f2p_still_passing and not n.p2p_failed and _reward_ok(n, 0.0),
        "reward": n.reward,
        "f2p_passing_before": f2p_still_passing[:5],
        "p2p_failing_before": list(n.p2p_failed)[:5],
        "report_found": n.report_found,
    }
    if stop_early and not gates["G1_fail_before"]["pass"]:
        return done()

    oracles = [run_trial(task_dir, task.id, "oracle")]
    o = oracles[0]
    f2p_failing = [t for t, v in o.f2p.items() if v not in PASSING]
    gates["G2_pass_after"] = {"pass": o.report_found and not f2p_failing and _reward_ok(o, 1.0),
                              "reward": o.reward, "f2p_failing_after": f2p_failing[:5]}
    gates["G3_no_regression"] = {"pass": o.report_found and not o.p2p_failed,
                                 "p2p_failing_after": list(o.p2p_failed)[:5]}
    if stop_early and not (gates["G2_pass_after"]["pass"] and gates["G3_no_regression"]["pass"]):
        return done()

    for _ in range(k - 1):
        nops.append(run_trial(task_dir, task.id, "nop"))
        oracles.append(run_trial(task_dir, task.id, "oracle"))
    stable = len({_signature(r) for r in nops}) == 1 and len({_signature(r) for r in oracles}) == 1
    gates["G4_stable"] = {"pass": stable, "runs_each": k}
    if stop_early and not stable:
        return done()

    # G11: red-team the verifier: reward-hacking patches that implement nothing must score 0.0.
    import tempfile
    from .profiles import profile_for
    cheats = []
    for name, diff in profile_for(spec).cheat_patches():
        p = Path(tempfile.mkdtemp(prefix="tf-cheat-")) / "cheat.diff"
        p.write_text(diff)
        r = run_trial(task_dir, task.id, "patch", patch=p)
        cheats.append({"cheat": name, "reward": r.reward})
    gates["G11_cheat_rejected"] = {"pass": all(c["reward"] == 0.0 for c in cheats), "attempts": cheats}
    if stop_early and not gates["G11_cheat_rejected"]["pass"]:
        return done()

    # H1/H2: the official validation matrix with the real Harbor CLI.
    from .harbor_gate import harbor_check, harbor_lint
    gates["H0_harbor_lint"] = harbor_lint(task_dir)
    if stop_early and not gates["H0_harbor_lint"]["pass"]:
        return done()
    gates["H1_harbor_nop"] = harbor_check(task_dir, "nop")
    gates["H2_harbor_oracle"] = harbor_check(task_dir, "oracle")
    if not deep or (stop_early and not (gates["H1_harbor_nop"]["pass"] and gates["H2_harbor_oracle"]["pass"])):
        return done()

    from .mutate import mutation_gate
    from .second_solution import second_solution_gate
    gates["G5_mutation"] = mutation_gate(task)
    if stop_early and not gates["G5_mutation"]["pass"]:
        return done()
    gates["G6_second_solution"] = second_solution_gate(task, task_dir)
    return done()
