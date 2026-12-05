"""Run a coding agent (headless Claude Code) on a packaged task, then grade it with the verifier.

Sandbox design (corporate laptop friendly, no tunnels):
- The agent process runs on the host in a throwaway copy of the task's starting /repo
  (copied out of the task image; hidden tests are not in it; git history is squashed).
- Tools: Read/Edit/Write/Glob/Grep, plus Bash restricted to `./run_tests.sh`, which runs pytest
  inside the task container with --network none. No other shell access.
- No personal settings reach the agent (isolated settings, see claude_cli.py).
- The agent's changes are captured as a git diff and graded by the task's own verifier
  (fresh container, original tests restored) exactly like the oracle.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from . import dockerutil
from .claude_cli import base_cmd
from .config import RUNS_DIR
from .trial import run_trial, task_image

AGENT_RUNS = RUNS_DIR / "agents"

APPEND_PROMPT = """You are working on a software task in the current directory (a Python repository).
Read the task, explore the code, implement the change, and verify it.
Run tests ONLY via `./run_tests.sh [pytest args]` (e.g. `./run_tests.sh tests/test_x.py -q`); it runs
pytest in the project's sandbox. You have no other shell access. Do not modify existing tests.
When the implementation is complete, stop and give a one-paragraph summary."""


class SolverUnavailable(RuntimeError):
    pass


def solver_available() -> bool:
    """The independent solver uses Claude Code (`claude` CLI). TASKFACTORY_SOLVER=off disables it."""
    import os
    return os.environ.get("TASKFACTORY_SOLVER", "auto") != "off" and shutil.which("claude") is not None


@dataclass
class AgentResult:
    task: str
    model: str
    attempt: int
    reward: float
    f2p_pass_rate: float
    p2p_failures: int
    cost_usd: float
    turns: int
    duration_s: float
    patch_bytes: int
    status: str            # ok | agent_error | timeout | empty_patch
    error: str = ""


def _copy_repo(image: str, dest: Path) -> None:
    name = f"tf-extract-{dest.parent.name}-{int(time.time() * 1000) % 10**8}"
    dockerutil._docker("create", "--name", name, image, "true")
    try:
        dockerutil._docker("cp", f"{name}:/repo", str(dest))
    finally:
        dockerutil._docker("rm", "-f", name, check=False)


def _run_tests_script(image: str, ws: Path) -> str:
    limits = " ".join(dockerutil.RUN_LIMITS)
    return f"""#!/bin/bash
# Runs pytest for this workspace inside the task sandbox (no network).
exec docker run --rm {limits} -v "{ws}":/repo -w /repo {image} \\
  python -m pytest -p no:cacheprovider "$@"
"""


def task_hash(task_dir: Path) -> str:
    """Content hash of what the agent sees and what grades it. A regenerated task can keep its id;
    a recorded agent run is only reused when this hash matches."""
    import hashlib
    h = hashlib.sha256()
    for rel in ("instruction.md", "solution/solution.diff", "tests/fail_to_pass.json",
                "tests/pass_to_pass.json", "tests/test.sh"):
        f = task_dir / rel
        h.update(rel.encode() + b"\0" + (f.read_bytes() if f.exists() else b"") + b"\0")
    meta = json.loads((task_dir / "factory.json").read_text()).get("meta", {})
    for rel in sorted(meta.get("hidden_files", [])):
        f = task_dir / "tests" / "suite" / rel
        h.update(rel.encode() + b"\0" + (f.read_bytes() if f.exists() else b"") + b"\0")
    return h.hexdigest()[:16]


def solve(task_dir: Path, task_id: str, model: str = "sonnet", attempt: int = 0,
          timeout: float = 1500, max_budget_usd: float = 3.0, force: bool = False) -> AgentResult:
    out_dir = AGENT_RUNS / task_id / f"{model}_a{attempt}"
    result_file = out_dir / "result.json"
    thash = task_hash(task_dir)
    if result_file.exists() and not force:
        rec = json.loads(result_file.read_text())
        if rec.pop("task_hash", None) == thash:
            return AgentResult(**rec)
    if not solver_available():
        raise SolverUnavailable("no recorded run for this task and Claude Code (`claude`) is not available")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    ws = out_dir / "ws"
    image = task_image(task_dir, task_id)
    _copy_repo(image, ws)
    script = ws / "run_tests.sh"
    script.write_text(_run_tests_script(image, ws.resolve()))
    script.chmod(0o755)
    with open(ws / ".git" / "info" / "exclude", "a") as f:
        f.write("run_tests.sh\n.pytest_cache/\n")

    instruction = (task_dir / "instruction.md").read_text()
    prompt = instruction.replace("`/repo`", "the current directory")
    cmd = base_cmd(model) + [
        "--tools", "Read,Edit,Write,Glob,Grep,Bash",
        "--allowedTools", "Read,Edit,Write,Glob,Grep,Bash(./run_tests.sh:*)",
        "--permission-mode", "acceptEdits",
        "--append-system-prompt", APPEND_PROMPT,
        "--max-budget-usd", str(max_budget_usd),
    ]
    t0 = time.monotonic()
    status, error, cost, turns = "ok", "", 0.0, 0
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=ws)
        (out_dir / "agent_stdout.json").write_text(proc.stdout)
        try:
            data = json.loads(proc.stdout)
            cost, turns = float(data.get("total_cost_usd") or 0), int(data.get("num_turns") or 0)
            if data.get("is_error"):
                status, error = "agent_error", str(data.get("result"))[:300]
        except json.JSONDecodeError:
            status, error = "agent_error", (proc.stderr or proc.stdout)[-300:]
    except subprocess.TimeoutExpired:
        status, error = "timeout", f"agent exceeded {timeout}s"
    duration = time.monotonic() - t0

    # Capture the agent's change as a patch against the starting state.
    subprocess.run(["git", "-C", str(ws), "add", "-A"], capture_output=True)
    diff = subprocess.run(["git", "-C", str(ws), "diff", "--cached", "--binary", "HEAD"],
                          capture_output=True, text=True).stdout
    patch = out_dir / "agent.diff"
    patch.write_text(diff)

    reward, f2p_rate, p2p_fail = 0.0, 0.0, 0
    if not diff.strip():
        status = "empty_patch" if status == "ok" else status
    else:
        tr = run_trial(task_dir, task_id, "patch", patch=patch)
        reward = tr.reward if tr.reward is not None else 0.0
        f2p_rate = round(tr.f2p_passing / max(1, len(tr.f2p)), 4)
        p2p_fail = len(tr.p2p_failed)
        (out_dir / "verdict.json").write_text(json.dumps(
            {"reward": tr.reward, "f2p": tr.f2p, "p2p_failed": tr.p2p_failed,
             "pytest_tail": tr.log_tail}, indent=2))
    res = AgentResult(task_id, model, attempt, reward, f2p_rate, p2p_fail, round(cost, 4), turns,
                      round(duration, 1), len(diff), status, error)
    result_file.write_text(json.dumps({**asdict(res), "task_hash": thash}, indent=2))
    shutil.rmtree(ws, ignore_errors=True)  # keep the patch + verdict, drop the workspace copy
    return res
