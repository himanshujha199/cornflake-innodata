"""Run a repo's tests inside its image, optionally with patches applied.

Every run is network-isolated. Results are per-test outcomes parsed from pytest-json-report.
"""

from __future__ import annotations

import json
import shlex
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import dockerutil
from .config import RepoSpec

# Normalised outcomes
PASS, FAIL, ERROR, SKIP = "pass", "fail", "error", "skip"
_OUTCOME_MAP = {
    "passed": PASS, "xpassed": PASS,
    "failed": FAIL,
    "error": ERROR,
    "skipped": SKIP, "xfailed": SKIP,
}


@dataclass
class TestRun:
    exit_code: int
    duration_s: float
    outcomes: dict[str, str] = field(default_factory=dict)
    patch_applied: bool = True
    timed_out: bool = False
    log_tail: str = ""

    def count(self, outcome: str) -> int:
        return sum(1 for o in self.outcomes.values() if o == outcome)

    def summary(self) -> dict[str, int]:
        return {o: self.count(o) for o in (PASS, FAIL, ERROR, SKIP)}

    def to_dict(self) -> dict:
        return asdict(self)


def parse_report(report: dict, spec: RepoSpec | None = None) -> dict[str, str]:
    """Normalized report -> {nodeid: pass|fail|error|skip}."""
    from .profiles import PythonPytest, profile_for
    prof = profile_for(spec) if spec else PythonPytest()
    return {k: _OUTCOME_MAP.get(v, ERROR) for k, v in prof.parse_report(report).items()}


def _script(spec: RepoSpec, select: list[str] | None) -> str:
    from .profiles import profile_for
    targets = "@/work/select.txt" if select else None
    cmd = profile_for(spec).test_shell(spec, "/work/report.json", "/work/pytest.log", targets)
    return f"""#!/bin/sh
cd /repo
for p in /work/patches/*.diff; do
  [ -e "$p" ] || continue
  if ! git apply --whitespace=nowarn "$p"; then echo "PATCH_FAILED $p"; exit 97; fi
done
{cmd}
code=$?
tail -c 4000 /work/pytest.log
exit $code
"""


def run_tests(
    spec: RepoSpec,
    work_dir: Path,
    patches: list[Path] | None = None,
    select: list[str] | None = None,
    timeout: float = 900,
) -> TestRun:
    """Run tests for `spec` in a fresh container. Writes artifacts to work_dir."""
    if work_dir.exists():
        shutil.rmtree(work_dir)
    (work_dir / "patches").mkdir(parents=True)
    for i, p in enumerate(patches or []):
        if p.read_text().strip():  # an empty patch means "no change"; git apply would reject it
            shutil.copy(p, work_dir / "patches" / f"{i:02d}_{p.stem}.diff")
    if select:
        (work_dir / "select.txt").write_text("\n".join(select) + "\n")
    (work_dir / "run.sh").write_text(_script(spec, select))

    t0 = time.monotonic()
    res = dockerutil.run(spec.image, ["sh", "/work/run.sh"], {work_dir: "/work"}, timeout=timeout)
    dur = time.monotonic() - t0

    run = TestRun(exit_code=res.exit_code, duration_s=round(dur, 2),
                  timed_out=res.timed_out, log_tail=(res.stdout + res.stderr)[-4000:])
    if res.exit_code == 97:
        run.patch_applied = False
        return run
    report_path = work_dir / "report.json"
    if report_path.exists():
        run.outcomes = parse_report(json.loads(report_path.read_text()), spec)
    (work_dir / "result.json").write_text(json.dumps(run.to_dict(), indent=2))
    return run
