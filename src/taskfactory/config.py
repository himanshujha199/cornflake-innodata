"""Project paths and repo config loading."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / ".cache"
REPO_CACHE = CACHE / "repos"
BUILD_DIR = CACHE / "build"
RUNS_DIR = ROOT / "runs"
DOCKER_DIR = ROOT / "docker"



@dataclass(frozen=True)
class RepoSpec:
    name: str
    url: str
    ref: str
    install: str
    test_paths: tuple[str, ...]
    pytest_args: tuple[str, ...] = ()
    domain: str = ""
    license: str = ""
    holdout: bool = False
    base_commit: str = ""
    upstream: str = "main"
    upstream_commit: str = ""         # pin for the novelty check (exact replays); empty = latest branch head
    profile: str = "python-pytest"
    python: str = "3.12"
    test_deps: tuple[str, ...] = ()
    subsystems: tuple[str, ...] = ()
    source_dirs: tuple[str, ...] = ()   # library source folders a submission may change (graded via the patch)
    role: str = "submission"          # "submission" or "reusability-demo"
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def image(self) -> str:
        return f"taskfactory-env-{self.name}:{(self.base_commit or self.ref)[:12]}"


def load_repos(path: Path | None = None) -> dict[str, RepoSpec]:
    path = path or ROOT / "repos.toml"
    data = tomllib.loads(path.read_text())
    out: dict[str, RepoSpec] = {}
    known = set(RepoSpec.__dataclass_fields__) - {"name", "extra"}
    for name, raw in data.get("repos", {}).items():
        kwargs = {k: v for k, v in raw.items() if k in known}
        for k in ("test_paths", "pytest_args", "test_deps", "subsystems", "source_dirs"):
            if k in kwargs:
                kwargs[k] = tuple(kwargs[k])
        extra = {k: v for k, v in raw.items() if k not in known}
        out[name] = RepoSpec(name=name, extra=extra, **kwargs)
    return out
