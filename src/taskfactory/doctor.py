"""`factory doctor`: check that this machine can run the factory, and say how to fix what's missing."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

from .config import DOCKER_DIR, ROOT


def _run(cmd: list[str], timeout: float = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or p.stderr).strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def run(ping: bool = False) -> int:
    from . import llm
    from .agent import solver_available
    from .harbor_gate import harbor_version

    ok, warn, bad = "✅", "⚠️ ", "❌"
    problems = 0

    def line(mark: str, what: str, detail: str = "") -> None:
        nonlocal problems
        problems += mark == bad
        print(f"{mark} {what}" + (f"  ({detail})" if detail else ""))

    line(ok, "python", f"{platform.python_version()} on {platform.system()} {platform.machine()}")

    rc, out = _run(["docker", "info", "--format", "{{.ServerVersion}}"])
    if rc != 0:
        line(bad, "docker daemon", "not reachable: install Docker Desktop (or another engine) and start it")
    else:
        # Reachable is not enough (e.g. Docker Desktop may require sign-in): list images to prove it's usable.
        rc2, out2 = _run(["docker", "image", "ls", "-q"])
        usable = rc2 == 0 and "Error" not in out2
        line(ok if usable else bad, "docker daemon", f"engine {out}" if usable else
             f"reachable but not usable: {out2.splitlines()[0][:160] if out2 else 'unknown error'}")

    rc, out = _run(["git", "--version"])
    line(ok if rc == 0 else bad, "git", out if rc == 0 else "install git")

    hv = harbor_version()
    line(ok if hv.startswith("0.25") else bad, "harbor", hv if hv != "not installed" else "run `uv sync`")

    env_file = ROOT / ".env"
    line(ok if env_file.exists() else warn, ".env",
         "found" if env_file.exists() else "not found: `cp .env.example .env` to configure keys (optional for replay)")

    backend = llm.backend()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    detail = {"anthropic": "Claude API via the anthropic SDK (key from .env/environment)",
              "claude-cli": "local Claude Code CLI",
              "replay": "no model access: only the shipped responses (replay_cache/) can be used"}.get(backend, backend)
    line(ok if backend != "replay" else warn, f"LLM backend = {backend}", detail)
    if backend == "anthropic":
        line(ok if has_key else bad, "ANTHROPIC_API_KEY", "set" if has_key else "missing")
        if os.environ.get("ANTHROPIC_BASE_URL"):
            line(ok, "ANTHROPIC_BASE_URL", os.environ["ANTHROPIC_BASE_URL"])
    line(ok, "models", f"generator {llm.model_id(llm.DEFAULT_MODEL)}, judges "
         f"{llm.model_id(os.environ.get('TASKFACTORY_JUDGE_MODEL', 'opus'))}")

    replay_n = len(list((ROOT / "replay_cache").glob("*.json")))
    local_n = len(list(llm.LLM_CACHE.glob("*.json"))) if llm.LLM_CACHE.exists() else 0
    line(ok if replay_n or local_n else warn, "response cache", f"{replay_n} shipped (replay_cache/), {local_n} local (.cache/llm/)")

    if solver_available():
        line(ok, "independent solver (G6, ladder)", "Claude Code found")
    else:
        line(warn, "independent solver (G6, ladder)", "Claude Code not found: G6 uses recorded runs or is skipped; "
             "install with `npm install -g @anthropic-ai/claude-code` to enable")

    certs = list((DOCKER_DIR / "certs").glob("*.crt"))
    line(ok, "proxy CA for image builds", f"{len(certs)} extra certificate(s)" if certs else
         "none (only needed behind a TLS-inspecting proxy)")

    if ping:
        try:
            if backend == "anthropic":
                out, cost, used = llm._call_anthropic('Reply with exactly: {"ok": true}', "Reply tersely.",
                                                      {"type": "object", "properties": {"ok": {"type": "boolean"}},
                                                       "required": ["ok"]}, "haiku", 60)
                line(ok if out.get("ok") else bad, "live model call", f"{used[0]}, ${cost:.5f}")
            elif backend == "claude-cli":
                rc, out = _run(["claude", "--version"])
                line(ok if rc == 0 else bad, "claude CLI", out)
            else:
                line(warn, "live model call", "skipped: replay backend has no model access")
        except Exception as e:  # report, don't crash the doctor
            line(bad, "live model call", str(e)[:300])

    print("\n" + ("All required checks passed." if not problems else f"{problems} required check(s) failed."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(run("--ping" in sys.argv))
