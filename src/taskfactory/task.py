"""Task model + Harbor 0.25 task-package writer/reader (AI-thon Track 1 layout).

  instruction.md                       the only file the evaluated AI system sees
  task.toml                            metadata incl. base_commit (40 chars), repo, license
  environment/Dockerfile               builds the repo at base_commit (self-contained)
  environment/ca-certificates/         empty; optional proxy CAs for local builds only
  solution/solve.sh, solution.diff     reference implementation as a patch
  tests/test.sh, tests/evaluate.py     verifier: restore test tree, run pytest, compute reward
  tests/fail_to_pass.json              new feature tests (must fail before, pass after)
  tests/pass_to_pass.json              existing regression tests (must keep passing)
  tests/suite/<repo test tree>         original tests + new feature test module(s), restored before grading
  factory.json                         provenance, generation log, gate verdicts (not used by Harbor)
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import ROOT, RepoSpec
from .environment import write_env_dir

TASKS_DIR = ROOT / "tasks"
EVALUATE_PY = Path(__file__).with_name("evaluate.py")


@dataclass
class Task:
    id: str
    family: str
    repo: str
    ref: str
    sha: str
    base_image: str
    instruction: str
    start_diff: str                    # always "" for Track 1 (tasks start from the unmodified commit)
    solution_diff: str
    test_tree: dict[str, str]          # repo path -> content: original tests + new feature tests
    f2p: list[str]
    p2p: list[str]
    meta: dict = field(default_factory=dict)
    gates: dict = field(default_factory=dict)


AGENT_PATCH = "/tmp/agent.patch"


def source_dirs(spec: RepoSpec) -> list[str]:
    """Top-level directories that hold the library source (what a submission may change).
    Explicit `source_dirs` in repos.toml wins; otherwise derived from the exported base tree. Never empty:
    an empty list would make the collect step hand over *every* change (tests, conftest.py...) for grading."""
    if spec.source_dirs:
        return sorted(spec.source_dirs)
    from .config import BUILD_DIR
    from .profiles import profile_for
    root = BUILD_DIR / spec.name / "src"
    dirs = sorted({str(p.relative_to(root)).split("/")[0] for p in profile_for(spec).source_files(root)}) \
        if root.exists() else []
    if not dirs:
        raise RuntimeError(f"{spec.name}: cannot determine source folders; set source_dirs in repos.toml "
                           f"or run `factory build-env {spec.name}` first")
    return dirs


def collect_command(spec: RepoSpec) -> str:
    """Runs in the AGENT's container after it finishes: snapshot its library-source changes as a patch.
    Changes anywhere else (tests, conftest.py, config, installed packages) are never graded."""
    dirs = " ".join(source_dirs(spec))
    return f"cd /repo && git add -A && git diff --cached --binary HEAD -- {dirs} > {AGENT_PATCH}"


def _test_sh(spec: RepoSpec, test_roots: list[str]) -> str:
    from .profiles import profile_for
    restore = "\n".join(
        f'rm -rf "/repo/{r}" && mkdir -p "$(dirname "/repo/{r}")" && cp -a "$TESTS_DIR/suite/{r}" "/repo/{r}"'
        for r in test_roots)
    run = profile_for(spec).test_shell(spec, "/logs/verifier/report.json", "/logs/verifier/pytest.log")
    return f"""#!/bin/bash
# Verifier. Runs in a FRESH container (Harbor verifier.environment_mode = "separate"): the agent's
# library-source changes arrive as {AGENT_PATCH} (collected from the agent's container) and are applied
# to a pristine checkout, so nothing else the agent did can influence grading. Then restores the full
# test tree (original tests + new feature tests), runs the repository's own test runner, and scores:
#   any regression (pass_to_pass) test fails -> reward 0.0
#   otherwise -> share of feature (fail_to_pass) tests that pass (1.0 = all)
# No reward file is written if the runner produced no report (environment crash -> null reward).
set -u
TESTS_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /logs/verifier
cd /repo
if [ -s {AGENT_PATCH} ]; then
  if ! git apply --whitespace=nowarn {AGENT_PATCH}; then
    echo "the submission's patch does not apply to the base commit" > /logs/verifier/pytest.log
    echo 0.0 > /logs/verifier/reward.txt
    echo '{{"reward": 0.0, "fail_to_pass_rate": 0.0, "pass_to_pass_failures": 0}}' > /logs/verifier/reward.json
    exit 0
  fi
fi
{restore}
{run}
python "$TESTS_DIR/evaluate.py" /logs/verifier/report.json "$TESTS_DIR/fail_to_pass.json" \\
  "$TESTS_DIR/pass_to_pass.json" /logs/verifier
"""


def _toml_str(s: str) -> str:
    return json.dumps(s)  # JSON string escaping is valid TOML basic-string escaping


def _task_toml(task: Task, spec: RepoSpec) -> str:
    m = task.meta
    title = m.get("spec", {}).get("title", task.id)
    return f"""schema_version = "1.4"
source = "{spec.url.removesuffix('.git')}/tree/{task.sha}"
artifacts = ["{AGENT_PATCH}"]

[task]
name = "taskfactory/{task.id}"
description = {_toml_str(f"{spec.name}: {title}")}
keywords = ["feature", "{task.repo}", "python", {_toml_str(m.get('subsystem', 'general'))}]

[metadata]
repo = "{task.repo}"
repo_url = "{spec.url}"
base_commit = "{task.sha}"
base_ref = "{task.ref}"
license = "{spec.license}"
language = "python"
test_runner = "pytest"
task_type = "feature"
subsystem = {_toml_str(m.get('subsystem', ''))}
interaction = {_toml_str(m.get('interaction', ''))}
fail_to_pass_count = {len(task.f2p)}
pass_to_pass_count = {len(task.p2p)}
generator = "aithon-task-factory"

[agent]
timeout_sec = 3600

[verifier]
timeout_sec = 900
network_mode = "no-network"
environment_mode = "separate"

[[verifier.collect]]
command = {_toml_str(collect_command(spec))}

[environment]
build_timeout_sec = 1200
cpus = 2
memory_mb = 4096
workdir = "/repo"
"""


def write_harbor(task: Task, spec: RepoSpec, out_root: Path | None = None) -> Path:
    d = (out_root or TASKS_DIR / task.repo) / task.id
    if d.exists():
        shutil.rmtree(d)
    (d / "solution").mkdir(parents=True)
    (d / "tests" / "suite").mkdir(parents=True)
    write_env_dir(d / "environment", spec)

    (d / "instruction.md").write_text(task.instruction)
    (d / "task.toml").write_text(_task_toml(task, spec))
    (d / "solution" / "solution.diff").write_text(task.solution_diff)
    (d / "solution" / "solve.sh").write_text(
        '#!/bin/bash\nset -euo pipefail\ncd /repo\n'
        'git apply --whitespace=nowarn "$(cd "$(dirname "$0")" && pwd)/solution.diff"\n')
    for rel, content in task.test_tree.items():
        p = d / "tests" / "suite" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    roots = sorted({rel.split("/")[0] for rel in task.test_tree})
    (d / "tests" / "test.sh").write_text(_test_sh(spec, roots))
    shutil.copy(EVALUATE_PY, d / "tests" / "evaluate.py")
    (d / "tests" / "fail_to_pass.json").write_text(json.dumps(task.f2p, indent=1) + "\n")
    (d / "tests" / "pass_to_pass.json").write_text(json.dumps(task.p2p, indent=1) + "\n")
    (d / "tests" / "README.md").write_text(
        "- `fail_to_pass.json`: new feature tests (fail on the base commit, pass with the feature)\n"
        "- `pass_to_pass.json`: existing regression tests (pass before and after)\n"
        f"- `suite/`: the full test tree restored before grading; new feature tests: "
        f"{', '.join('`suite/' + h + '`' for h in task.meta.get('hidden_files', []))}\n"
        "- `test.sh` runs pytest and `evaluate.py` writes /logs/verifier/reward.txt and reward.json\n")
    for f in (d / "solution" / "solve.sh", d / "tests" / "test.sh"):
        f.chmod(0o755)
    save_factory_json(task, d)
    return d


def save_factory_json(task: Task, d: Path) -> None:
    data = asdict(task)
    for k in ("test_tree", "start_diff", "solution_diff", "instruction", "f2p", "p2p"):
        data.pop(k)
    data["f2p_count"], data["p2p_count"] = len(task.f2p), len(task.p2p)
    (d / "factory.json").write_text(json.dumps(data, indent=2))


def load_task(d: Path) -> Task:
    """Rebuild a Task from a task package (+ factory.json)."""
    fj = json.loads((d / "factory.json").read_text())
    suite = d / "tests" / "suite"
    tree = {str(p.relative_to(suite)): p.read_text() for p in suite.rglob("*") if p.is_file()}
    read = lambda p: (d / p).read_text()
    return Task(
        id=fj["id"], family=fj["family"], repo=fj["repo"], ref=fj["ref"], sha=fj["sha"],
        base_image=fj["base_image"], instruction=read("instruction.md"), start_diff="",
        solution_diff=read("solution/solution.diff"), test_tree=tree,
        f2p=json.loads(read("tests/fail_to_pass.json")), p2p=json.loads(read("tests/pass_to_pass.json")),
        meta=fj.get("meta", {}), gates=fj.get("gates", {}),
    )
