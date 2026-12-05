"""Export a clean, public copy of the project (the submission repository).

- Copies an allow-list of paths only (code, tests, docs, task packages, evidence, lockfile).
- Never copies: internal planning notes, local proxy certificates, virtualenvs, build/clone caches,
  raw run directories.
- Replay cache: only the LLM responses listed in a trace file (keys used by a replay run), with their
  prompts, so a replay on another machine can match a step whose tool output differs slightly.
- Reusability-demo task packages go to reusability-demo/, separate from the submission's tasks/.
- Fails if any forbidden string (internal names, local paths) appears in the exported files.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from .config import ROOT, load_repos

ALLOW = ["src", "tests", "docs", "evidence", "repos.toml", "pyproject.toml", "uv.lock", "README.md", ".env.example"]
PERSONAL = "_personal"   # notes for the owner; deleted before creating the submission repository
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".DS_Store"}
# Generic patterns here; organisation-specific ones live in a local, never-exported file
# (.export-forbidden: one regex per line) so the list itself is never published.
GENERIC_FORBIDDEN = [r"(?<![A-Za-z]:)(?<!file://)/(?:Users|home)/[A-Za-z]", r"BEGIN (RSA|EC|OPENSSH) PRIVATE KEY", r"sk-ant-[A-Za-z0-9]"]
LOCAL_FORBIDDEN = ROOT / ".export-forbidden"


def _forbidden() -> list[str]:
    extra = []
    if LOCAL_FORBIDDEN.exists():
        extra = [l.strip() for l in LOCAL_FORBIDDEN.read_text().splitlines() if l.strip() and not l.startswith("#")]
    return GENERIC_FORBIDDEN + extra
PUBLIC_GITIGNORE = """# secrets and local state: never commit
.env
.venv/
__pycache__/
.pytest_cache/
.cache/
workspace/
jobs/
docker/certs/*.crt
# run artefacts, except the recorded agent runs used by replays
runs/*
!runs/agents/
runs/agents/**/ws/
"""


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        for p in src.rglob("*"):
            if p.is_file() and not (SKIP_PARTS & set(p.parts)):
                t = dst / p.relative_to(src)
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, t)
    elif src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def scan(root: Path) -> list[str]:
    bad = []
    pats = [re.compile(p, re.I) for p in _forbidden()]
    for p in root.rglob("*"):
        if not p.is_file() or ".git" in p.parts or SKIP_PARTS & set(p.parts):
            continue
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        for pat in pats:
            m = pat.search(text)
            if m:
                bad.append(f"{p.relative_to(root)}: {pat.pattern} -> {text[max(0, m.start() - 40):m.end() + 40]!r}")
                break
    return bad


def export(dest: Path, trace: Path | None, commit: bool = True, personal: bool = False) -> dict:
    if dest.exists():
        raise SystemExit(f"{dest} already exists; choose a new folder")
    dest.mkdir(parents=True)
    for name in ALLOW:
        _copy(ROOT / name, dest / name)
    if personal:
        _copy(ROOT / PERSONAL, dest / PERSONAL)
    repos = load_repos()
    for name, spec in repos.items():
        src = ROOT / "tasks" / name
        if not src.exists():
            continue
        target = dest / ("tasks" if spec.role == "submission" else "reusability-demo") / name
        _copy(src, target)
    # Task packages contain copies of the repositories' tests: ship their licenses alongside.
    from .config import BUILD_DIR
    for name in repos:
        if not (ROOT / "tasks" / name).exists():
            continue
        for lic in sorted((BUILD_DIR / name / "src").glob("LICEN[CS]E*")):
            t = dest / "THIRD_PARTY_LICENSES" / f"{name}-{lic.name}"
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lic, t)
    (dest / "docker" / "certs").mkdir(parents=True)
    (dest / "docker" / "certs" / "README.md").write_text(
        "Optional: put a TLS-inspecting proxy's root CA here as *.crt for local image builds.\n"
        "Copied only into temporary build contexts; never into task packages.\n")
    (dest / ".gitignore").write_text(PUBLIC_GITIGNORE)

    # Recorded agent runs (G6 independent solve + ladder) so replays need no model access.
    agents = 0
    task_ids = {p.name for p in (ROOT / "tasks").glob("*/*") if p.is_dir()}
    for run_dir in (ROOT / "runs" / "agents").glob("*/*"):
        if run_dir.parent.name not in task_ids:
            continue
        for name in ("result.json", "verdict.json", "agent.diff"):
            f = run_dir / name
            if f.exists():
                t = dest / "runs" / "agents" / run_dir.parent.name / run_dir.name / name
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
                agents += name == "result.json"

    kept = 0
    if trace and trace.exists():
        keys = sorted(set(trace.read_text().split()))
        out = dest / "replay_cache"   # visible folder: survives uploads that skip hidden folders
        out.mkdir(parents=True)
        for k in keys:
            f = ROOT / ".cache" / "llm" / f"{k}.json"
            if f.exists():
                d = json.loads(f.read_text())
                (out / f"{k}.json").write_text(json.dumps(d, indent=1))
                kept += 1

    problems = scan(dest)
    if problems:
        raise SystemExit("forbidden content found, export aborted:\n" + "\n".join(problems[:20]))
    if commit:
        subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
        subprocess.run(["git", "add", "-A"], cwd=dest, check=True)
        subprocess.run(["git", "-c", "user.name=task-factory", "-c", "user.email=task-factory@localhost",
                        "commit", "-qm", "Coding Task Factory: pipeline, task packages, evidence"], cwd=dest, check=True)
    files = sum(1 for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts)
    return {"dest": str(dest), "files": files, "replay_cache_entries": kept, "agent_runs": agents}
