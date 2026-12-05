"""Hands-on: solve a task yourself (or with any IDE/agent) and get graded by the task's own verifier.

  factory workspace tasks/click/<id> [dest]   copy the task's starting repository into a folder
                                              (hidden tests are not included) + ./run_tests.sh
  factory grade tasks/click/<id> [dest]       diff your changes against the starting state and score
                                              them exactly like Harbor would (same test.sh / reward)
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .agent import _copy_repo, _run_tests_script
from .config import ROOT
from .trial import run_trial, task_image

WORKSPACES = ROOT / "workspace"


def make_workspace(task_dir: Path, dest: Path | None = None) -> Path:
    dest = (dest or WORKSPACES / task_dir.name).resolve()
    if dest.exists():
        raise SystemExit(f"{dest} already exists (delete it to start over)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    image = task_image(task_dir, task_dir.name)
    _copy_repo(image, dest)
    script = dest / "run_tests.sh"
    script.write_text(_run_tests_script(image, dest))
    script.chmod(0o755)
    shutil.copy(task_dir / "instruction.md", dest / "TASK.md")
    with open(dest / ".git" / "info" / "exclude", "a") as f:
        f.write("run_tests.sh\nTASK.md\n.pytest_cache/\n")
    return dest


def grade(task_dir: Path, workspace: Path | None = None) -> dict:
    ws = (workspace or WORKSPACES / task_dir.name).resolve()
    if not (ws / ".git").exists():
        raise SystemExit(f"{ws} is not a workspace; run `factory workspace {task_dir}` first")
    subprocess.run(["git", "-C", str(ws), "add", "-A"], check=True, capture_output=True)
    diff = subprocess.run(["git", "-C", str(ws), "diff", "--cached", "--binary", "HEAD"],
                          capture_output=True, text=True, check=True).stdout
    subprocess.run(["git", "-C", str(ws), "reset", "-q"], check=True)  # leave your files untouched
    patch = ws.parent / f".{ws.name}.grade.diff"
    patch.write_text(diff)
    if not diff.strip():
        return {"reward": 0.0, "note": "no changes yet", "f2p": {}, "p2p_failed": {}}
    r = run_trial(task_dir, task_dir.name, "patch", patch=patch)
    return {"reward": r.reward, "f2p": r.f2p, "p2p_failed": r.p2p_failed,
            "patch_lines": diff.count("\n"), "log_tail": r.log_tail[-1500:]}


def print_grade(res: dict) -> None:
    f2p = res.get("f2p", {})
    passed = [t for t, o in f2p.items() if o in ("passed", "xpassed")]
    print(f"reward: {res['reward']}   feature tests passed: {len(passed)}/{len(f2p)}   "
          f"regressions: {len(res.get('p2p_failed', {}))}" + (f"   ({res['note']})" if res.get("note") else ""))
    for t, o in sorted(f2p.items()):
        print(f"  {'PASS' if o in ('passed', 'xpassed') else 'FAIL'}  {t}")
    for t in list(res.get("p2p_failed", {}))[:10]:
        print(f"  REGRESSION  {t}")
