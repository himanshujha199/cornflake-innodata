"""Build the task environment image for a repo at its base commit.

The image is built from exactly the Dockerfile that ships in every task package
(`environment.dockerfile`), so internal validation and Harbor see the same environment.
Environment-first design: all tasks share this one image; a task is a patch + tests on top.

Pipeline input (Track 1): a local clone of the repository. Point `TASKFACTORY_REPO_PATH` at an
existing clone, or the factory clones the public URL into .cache/repos/<name>.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

from . import dockerutil
from .config import BUILD_DIR, REPO_CACHE, RepoSpec
from .environment import local_context, write_env_dir


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def ensure_clone(spec: RepoSpec) -> Path:
    """The local clone the pipeline reads (history is used by the novelty gate)."""
    local = os.environ.get("TASKFACTORY_REPO_PATH")
    if local:
        return Path(local).expanduser().resolve()
    path = REPO_CACHE / spec.name
    if not path.exists():
        REPO_CACHE.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", spec.url, str(path)], check=True)
    else:
        subprocess.run(["git", "-C", str(path), "fetch", "-q", "--tags", "origin"], check=False)
    return path


def resolve_sha(spec: RepoSpec) -> str:
    clone = ensure_clone(spec)
    sha = _git(clone, "rev-parse", f"{spec.base_commit or spec.ref}^{{commit}}")
    if spec.base_commit and sha != spec.base_commit:
        raise RuntimeError(f"base_commit {spec.base_commit} resolves to {sha}")
    return sha


def _export_tree(clone: Path, sha: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    data = subprocess.run(["git", "-C", str(clone), "archive", "--format=tar", sha],
                          check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")


def build_env(spec: RepoSpec, force: bool = False) -> dict:
    clone = ensure_clone(spec)
    sha = resolve_sha(spec)
    ctx = BUILD_DIR / spec.name
    src = ctx / "src"
    stamp = ctx / "env.json"
    if force or not stamp.exists() or json.loads(stamp.read_text()).get("sha") != sha:
        _export_tree(clone, sha, src)  # host-side copy of the base tree (for analysis, not for the image)
    env_dir = write_env_dir(ctx / "environment", spec)
    built = False
    if force or not dockerutil.image_exists(spec.image):
        tmp = local_context(env_dir)
        try:
            dockerutil.build(tmp, tmp / "Dockerfile", spec.image, timeout=1800)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        built = True
    info = {"repo": spec.name, "image": spec.image, "sha": sha,
            "image_id": dockerutil.image_id(spec.image), "built": built}
    stamp.write_text(json.dumps(info, indent=2))
    return info
