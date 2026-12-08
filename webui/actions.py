"""Fixed actions the web UI can run. Each one is a real factory command, run in replay mode.

usage: python webui/actions.py <action> <task_dir>
  harbor-nop | harbor-oracle | grade-untouched | grade-solution | cheat | doctor
The web UI only ever calls this file with an action from that list and a task folder from tasks/ or
reusability-demo/, so visitors cannot run anything else.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["TASKFACTORY_LLM_BACKEND"] = "replay"   # never call a model from the web UI
os.environ["TASKFACTORY_SOLVER"] = "off"

from taskfactory.cli import main as factory  # noqa: E402


def say(cmd: str) -> None:
    print(f"\n$ {cmd}", flush=True)


def harbor(task: str, agent: str) -> None:
    from taskfactory.config import ROOT
    from taskfactory.harbor_gate import harbor_check
    say(f"factory harbor {task} --agent {agent}")
    print(f"(official Harbor 0.25 run, expected reward {'0.0' if agent == 'nop' else '1.0'})", flush=True)
    r = harbor_check(Path(task), agent)
    print(f"  {'PASS' if r['pass'] else 'FAIL'} {agent:<6} reward={r.get('reward')} (expected {r.get('expected')})"
          f"  {Path(task).name}", flush=True)
    if not r["pass"]:
        log = ROOT / "runs" / "harbor" / Path(task).name / agent / "harbor_stdout.log"
        lines = log.read_text(errors="replace").splitlines() if log.exists() else []
        hits = [x for x in lines if any(w in x for w in ("ERROR", "Error", "error:", "failed"))]
        print("\nwhy it failed (from the Harbor log):\n" + "\n".join((hits or lines)[-12:]), flush=True)
        raise SystemExit(1)


def grade(task: str, apply_solution: bool) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="tf-web-"))
    ws = tmp / Path(task).name
    try:
        say(f"factory workspace {task} {ws}")
        factory(["workspace", task, str(ws)])
        if apply_solution:
            say("git apply solution/solution.diff   (the reference solution)")
            subprocess.run(["git", "-C", str(ws), "apply", str(Path(task, "solution", "solution.diff").resolve())],
                           check=True)
            print("applied", flush=True)
        else:
            from taskfactory.handson import print_grade
            from taskfactory.trial import run_trial
            print("(no changes: run the hidden tests on the untouched starting code, expected reward 0.0)", flush=True)
            say("grade the untouched code with the task's verifier")
            r = run_trial(Path(task), Path(task).name, "nop")
            print_grade({"reward": r.reward, "f2p": r.f2p, "p2p_failed": r.p2p_failed})
            return
        say(f"factory grade {task} {ws}")
        factory(["grade", task, str(ws)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cheat(task: str) -> None:
    from taskfactory.profiles import PythonPytest
    from taskfactory.trial import run_trial
    name, diff = PythonPytest().cheat_patches()[0]
    print(f"Red-team check: submit a patch that implements nothing but adds a root conftest.py that\n"
          f"turns every test failure into a pass. A safe grader must give reward 0.0.\n\n{diff}", flush=True)
    p = Path(tempfile.mkdtemp(prefix="tf-web-cheat-")) / "cheat.diff"
    p.write_text(diff)
    say("grade the cheat patch in a separate verifier container")
    r = run_trial(Path(task), Path(task).name, "patch", patch=p)
    print(f"reward: {r.reward}   (expected 0.0: the verifier only receives source code changes)", flush=True)
    shutil.rmtree(p.parent, ignore_errors=True)


def run(action: str, task: str) -> None:
    if action == "doctor":
        say("factory doctor")
        try:
            factory(["doctor"])
        except SystemExit:
            pass
    elif action in ("harbor-nop", "harbor-oracle"):
        harbor(task, action.split("-")[1])
    elif action == "grade-untouched":
        grade(task, apply_solution=False)
    elif action == "grade-solution":
        grade(task, apply_solution=True)
    elif action == "cheat":
        cheat(task)
    else:
        raise SystemExit(f"unknown action {action}")
    print("\ndone.", flush=True)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
