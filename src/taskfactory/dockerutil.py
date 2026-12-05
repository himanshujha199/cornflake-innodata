"""Thin wrappers around the docker CLI (no SDK dependency)."""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

# Isolation defaults for every container that runs tests or agents.
RUN_LIMITS = ["--network", "none", "--cpus", "2", "--memory", "4g", "--pids-limit", "512"]


class DockerError(RuntimeError):
    pass


def _docker(*args: str, check: bool = True, timeout: float | None = None, capture: bool = True):
    proc = subprocess.run(
        ["docker", *args],
        capture_output=capture,
        text=True,
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-3000:]
        raise DockerError(f"docker {' '.join(args[:3])} failed ({proc.returncode}):\n{tail}")
    return proc


def image_exists(tag: str) -> bool:
    return _docker("image", "inspect", tag, check=False).returncode == 0


def image_id(tag: str) -> str:
    return _docker("image", "inspect", "--format", "{{.Id}}", tag).stdout.strip()


def build(context: Path, dockerfile: Path, tag: str, timeout: float = 1800) -> str:
    """Build an image. Network is allowed at build time only (to pip install)."""
    _docker("build", "-q", "-f", str(dockerfile), "-t", tag, str(context), timeout=timeout)
    return image_id(tag)


@dataclass
class RunResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool


def run(image: str, cmd: list[str], mounts: dict[Path, str], timeout: float = 900) -> RunResult:
    """Run a one-shot, network-isolated container. mounts: host_path -> container_path."""
    name = f"tf-{uuid.uuid4().hex[:12]}"
    args = ["run", "--rm", "--name", name, *RUN_LIMITS]
    for host, ctr in mounts.items():
        args += ["-v", f"{host.resolve()}:{ctr}"]
    args += [image, *cmd]
    try:
        proc = _docker(*args, check=False, timeout=timeout)
        return RunResult(proc.returncode, proc.stdout, proc.stderr, False)
    except subprocess.TimeoutExpired as e:
        _docker("kill", name, check=False)
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        return RunResult(-1, out, "timeout", True)
