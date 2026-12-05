"""H1/H2: the official Track 1 validation matrix, run with the real Harbor 0.25 CLI.

  H1  harbor run -p <task> -a nop    -k 1 -o <out> --no-delete -y   -> reward must be 0.0
  H2  harbor run -p <task> -a oracle -k 1 -o <out> --no-delete -y   -> reward must be 1.0

Harbor runs on a temp copy of the package so local proxy CA certificates can be added to
environment/ca-certificates/ without ever touching the shipped package. Harbor's own job output
(result.json, verifier logs, pytest output) is kept under runs/harbor/<task>/<agent>/ as evidence.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import dockerutil
from .config import DOCKER_DIR, RUNS_DIR

HARBOR_RUNS = RUNS_DIR / "harbor"
EXPECTED = {"nop": 0.0, "oracle": 1.0}


def _harbor_bin() -> str:
    exe = Path(sys.executable).with_name("harbor")
    return str(exe) if exe.exists() else "harbor"


def harbor_version() -> str:
    try:
        return subprocess.run([_harbor_bin(), "--version"], capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        return "not installed"


def _cleanup_images(task_id: str) -> None:
    prefix = task_id.lower()[:24]
    out = dockerutil._docker("images", "--format", "{{.Repository}}:{{.Tag}}", check=False).stdout
    stale = [i for i in out.split() if i.startswith(prefix) and "__env" in i]
    if stale:
        dockerutil._docker("rmi", "-f", *stale, check=False)


def harbor_check(task_dir: Path, agent: str, timeout: float = 1800) -> dict:
    task_id = task_dir.name
    evidence = HARBOR_RUNS / task_id / agent
    if evidence.exists():
        shutil.rmtree(evidence)
    evidence.mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="tf-harbor-"))
    try:
        pkg = tmp / task_id
        shutil.copytree(task_dir, pkg)
        for crt in (DOCKER_DIR / "certs").glob("*.crt"):  # local builds only
            shutil.copy(crt, pkg / "environment" / "ca-certificates" / crt.name)
        cmd = [_harbor_bin(), "run", "-p", str(pkg), "-a", agent, "-k", "1",
               "-o", str(evidence / "jobs"), "--no-delete", "-y"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            (evidence / "harbor_stdout.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
        except subprocess.TimeoutExpired:
            return {"pass": False, "agent": agent, "reason": f"harbor timed out after {timeout}s"}
        trials = sorted((evidence / "jobs").glob("*/*/result.json"))
        if not trials:
            return {"pass": False, "agent": agent, "reason": "no trial result.json",
                    "exit_code": proc.returncode}
        res = json.loads(trials[0].read_text())
        rewards = (res.get("verifier_result") or {}).get("rewards") or {}
        reward = rewards.get("reward")
        exc = res.get("exception_info")
        ok = exc is None and reward is not None and abs(float(reward) - EXPECTED[agent]) < 1e-9
        return {
            "pass": ok, "agent": agent, "reward": reward, "expected": EXPECTED[agent],
            "rewards": rewards, "exception": (exc or {}).get("exception_type") if exc else None,
            "harbor_version": harbor_version(),
            "command": " ".join(["harbor", "run", "-p", f"<task_dir>", "-a", agent, "-k", "1",
                                 "-o", "<out_dir>", "--no-delete", "-y"]),
            "evidence": str(trials[0].parent.relative_to(RUNS_DIR.parent)),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        _cleanup_images(task_id)


def harbor_agent(task_dir: Path, agent: str = "claude-code", model: str = "anthropic/claude-haiku-5-5",
                 attempts: int = 1, timeout: float = 5400) -> dict:
    """Run a Harbor-installed agent (e.g. claude-code, codex, aider) on a task package.

    For judges/reproducibility: uses Harbor's own agent integrations with credentials from the
    environment (e.g. ANTHROPIC_API_KEY). Locally the factory uses agent.py instead (same verifier).
    """
    task_id = task_dir.name
    tag = f"{agent}__{model.replace('/', '_')}"
    evidence = HARBOR_RUNS / task_id / tag
    if evidence.exists():
        shutil.rmtree(evidence)
    evidence.mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="tf-harbor-agent-"))
    try:
        pkg = tmp / task_id
        shutil.copytree(task_dir, pkg)
        for crt in (DOCKER_DIR / "certs").glob("*.crt"):
            shutil.copy(crt, pkg / "environment" / "ca-certificates" / crt.name)
        cmd = [_harbor_bin(), "run", "-p", str(pkg), "-a", agent, "-m", model, "-k", str(attempts),
               "-o", str(evidence / "jobs"), "-y"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        (evidence / "harbor_stdout.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
        rewards = []
        for f in sorted((evidence / "jobs").glob("*/*/result.json")):
            r = json.loads(f.read_text())
            rewards.append(((r.get("verifier_result") or {}).get("rewards") or {}).get("reward"))
        return {"agent": agent, "model": model, "rewards": rewards, "exit_code": proc.returncode}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        _cleanup_images(task_id)


def harbor_lint(task_dir: Path) -> dict:
    """H0: Harbor's own static checks (config schema, unknown fields, verifier isolation, pinning...)."""
    proc = subprocess.run([_harbor_bin(), "lint", str(task_dir)], capture_output=True, text=True, timeout=300)
    findings = [l.strip() for l in (proc.stdout + proc.stderr).splitlines()
                if "[" in l and "]" in l and task_dir.name in l]
    return {"pass": proc.returncode == 0 and not findings, "exit_code": proc.returncode,
            "findings": [f.split(task_dir.name, 1)[-1].lstrip("/") for f in findings][:10],
            "harbor_version": harbor_version()}
