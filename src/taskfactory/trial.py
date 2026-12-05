"""Run a Harbor-format task in Docker: nop (no change), oracle (reference solution), or a patch.

This mirrors Harbor's flow: build environment/ → run agent step → upload tests/ → run test.sh
→ read /logs/verifier/reward.json. Everything runs with --network none.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import dockerutil

_build_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


@dataclass
class TrialResult:
    mode: str
    reward: float | None
    f2p: dict[str, str] = field(default_factory=dict)
    p2p_failed: dict[str, str] = field(default_factory=dict)
    p2p_total: int = 0
    report_found: bool = False
    exit_code: int = 0
    timed_out: bool = False
    log_tail: str = ""

    @property
    def f2p_passing(self) -> int:
        return sum(o in ("passed", "xpassed") for o in self.f2p.values())


def task_image(task_dir: Path, task_id: str, rebuild: bool = False) -> str:
    tag = f"taskfactory-task:{task_id}"
    with _guard:
        lock = _build_locks.setdefault(tag, threading.Lock())
    with lock:
        if rebuild or not dockerutil.image_exists(tag):
            from .environment import local_context
            ctx = local_context(task_dir / "environment")  # adds local proxy CAs; package untouched
            try:
                dockerutil.build(ctx, ctx / "Dockerfile", tag, timeout=1800)
            finally:
                shutil.rmtree(ctx, ignore_errors=True)
    return tag


def _verifier_settings(task_dir: Path) -> tuple[str, list[str], list[str]]:
    """(environment_mode, collect commands, artifact paths) from the task's own task.toml."""
    import tomllib
    cfg = tomllib.loads((task_dir / "task.toml").read_text())
    ver = cfg.get("verifier", {})
    arts = [a if isinstance(a, str) else a.get("source", "") for a in cfg.get("artifacts", [])]
    return ver.get("environment_mode", "shared"), [c["command"] for c in ver.get("collect", [])], arts


def run_trial(task_dir: Path, task_id: str, mode: str = "nop", patch: Path | None = None,
              timeout: float = 900) -> TrialResult:
    """Same flow as Harbor. Separate-verifier tasks: (1) the agent step runs in one container, then the
    task's collect commands; the declared artifacts are copied out; (2) a FRESH container gets the
    artifacts at their original paths plus /tests, and runs /tests/test.sh."""
    if mode not in ("nop", "oracle", "patch"):
        raise ValueError(mode)
    image = task_image(task_dir, task_id)
    logs = Path(tempfile.mkdtemp(prefix="tf-logs-"))
    env_mode, collect, artifacts = _verifier_settings(task_dir)
    steps = []
    mounts = {task_dir / "solution": "/solution:ro"}
    if mode == "oracle":
        steps.append("bash /solution/solve.sh")
    elif mode == "patch":
        if patch is None:
            raise ValueError("patch mode needs a patch")
        agent_dir = Path(tempfile.mkdtemp(prefix="tf-agent-"))
        shutil.copy(patch, agent_dir / "agent.diff")
        mounts[agent_dir] = "/agent:ro"
        steps.append("(cd /repo && git apply --whitespace=nowarn /agent/agent.diff || echo AGENT_PATCH_FAILED)")

    if env_mode == "separate":
        out_dir = Path(tempfile.mkdtemp(prefix="tf-artifacts-"))
        mounts[out_dir] = "/hostout"
        steps += [f"( {c} )" for c in collect]
        steps += [f'( mkdir -p "/hostout$(dirname {a})" && cp -a {a} "/hostout{a}" 2>/dev/null || true )'
                  for a in artifacts]
        agent_res = dockerutil.run(image, ["bash", "-c", " ; ".join(steps) or "true"], mounts, timeout=timeout)
        ver_mounts = {task_dir / "tests": "/tests:ro", logs: "/logs"}
        for a in artifacts:
            host = out_dir / a.lstrip("/")
            if host.exists():
                ver_mounts[host] = f"{a}:ro"
        res = dockerutil.run(image, ["bash", "/tests/test.sh"], ver_mounts, timeout=timeout)
        res.stdout = agent_res.stdout + res.stdout
        shutil.rmtree(out_dir, ignore_errors=True)
    else:
        mounts.update({task_dir / "tests": "/tests:ro", logs: "/logs"})
        steps.append("bash /tests/test.sh")
        res = dockerutil.run(image, ["bash", "-c", " ; ".join(steps)], mounts, timeout=timeout)

    out = TrialResult(mode=mode, reward=None, exit_code=res.exit_code, timed_out=res.timed_out,
                      log_tail=(res.stdout + res.stderr)[-3000:])
    ver = logs / "verifier"
    pytest_log = ver / "pytest.log"
    if pytest_log.exists():
        out.log_tail = pytest_log.read_text()[-6000:]
    try:
        out.reward = float(json.loads((ver / "reward.json").read_text())["reward"])
        r = json.loads((ver / "results.json").read_text())
        out.f2p, out.p2p_failed = r["f2p"], r["p2p_failed"]
        out.p2p_total, out.report_found = r["p2p_total"], r["report_found"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        pass
    shutil.rmtree(logs, ignore_errors=True)
    return out
