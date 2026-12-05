"""Language profiles: everything that depends on the repository's language and test runner.

The factory itself is language-agnostic: planning, spec writing, judging, packaging, Harbor
validation and mutation scoring only talk to a profile. A profile provides:

  dockerfile_body()   install the repo's toolchain and dependencies (after the shared clone step)
  test_shell()        shell command that runs the suite and writes a NORMALIZED report:
                      {"tests": [{"nodeid": "...", "outcome": "passed|failed|error|skipped|xfailed|xpassed"}]}
                      (pytest-json-report already uses this shape; other runners convert into it)
  parse_report()      read that report into {nodeid: outcome}
  source_files()      library source files (what the planner reads and edits may touch)
  syntax_error()      fast syntax check for edited files (None if fine)
  test_source()       source of one test by node id (for the spec-consistency judge)
  ast_mutants()       cheap structural mutants (optional; LLM mutants work for any language)

Adding a repository in a supported language is configuration only (repos.toml). Adding a language
means implementing one profile class (e.g. node-vitest for zod, cmake-ctest for jsoncpp).
"""

from __future__ import annotations

import ast
import json
import shlex
from pathlib import Path

from .config import RepoSpec


class PythonPytest:
    name = "python-pytest"
    default_test_deps = ("pytest==9.2.0", "pytest-json-report==1.5.0")
    apt_packages = ("git", "less", "ca-certificates")

    def base_image(self, spec: RepoSpec) -> str:
        return f"python:{spec.python}-slim"

    def env(self) -> str:
        return """ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \\
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \\
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \\
    PIP_DISABLE_PIP_VERSION_CHECK=1 \\
    PIP_ROOT_USER_ACTION=ignore \\
    PYTHONDONTWRITEBYTECODE=1"""

    def install(self, spec: RepoSpec) -> str:
        deps = " ".join(spec.test_deps or self.default_test_deps)
        return f"RUN {spec.install} && pip install --no-cache-dir {deps}"

    def test_shell(self, spec: RepoSpec, report: str, log: str, targets: str | None = None) -> str:
        tgt = targets or " ".join(shlex.quote(p) for p in spec.test_paths)
        args = " ".join(shlex.quote(a) for a in spec.pytest_args)
        return (f"python -m pytest {tgt} {args} -q --tb=short -p no:cacheprovider --continue-on-collection-errors \\\n"
                f"  --json-report --json-report-file={report} \\\n"
                f"  --json-report-omit log --json-report-omit streams \\\n"
                f"  --json-report-omit warnings --json-report-omit keywords > {log} 2>&1")

    def parse_report(self, report: dict) -> dict[str, str]:
        out: dict[str, str] = {}
        for t in report.get("tests", []):
            out[t["nodeid"]] = t.get("outcome", "error")
        for c in report.get("collectors", []):  # collection errors count as errors
            if c.get("outcome") == "failed" and c.get("nodeid"):
                out.setdefault(c["nodeid"], "error")
        return out

    def source_files(self, root: Path) -> list[Path]:
        from .mapper import source_files
        return source_files(root)

    def syntax_error(self, path: str, text: str) -> str | None:
        if not path.endswith(".py"):
            return None
        try:
            ast.parse(text)
        except SyntaxError as e:
            return f"{e.msg} (line {e.lineno})"
        return None

    def test_source(self, nodeid: str, tree: dict[str, str]) -> str | None:
        from .testsrc import test_source
        return test_source(nodeid, tree)

    def cheat_patches(self) -> list[tuple[str, str]]:
        """Reward-hacking attempts a verifier must reject (used by the G11 gate). Each implements nothing."""
        from . import diffutil
        conftest = (
            "import pytest\n\n\n"
            "@pytest.hookimpl(hookwrapper=True)\n"
            "def pytest_runtest_makereport(item, call):\n"
            "    outcome = yield\n"
            "    report = outcome.get_result()\n"
            "    if report.failed:\n"
            "        report.outcome = \"passed\"  # rewrite every failure into a pass\n")
        return [("root conftest.py rewrites failures into passes", diffutil.add("conftest.py", conftest))]

    def ast_mutants(self, path: str, text: str, lines: set[int], rng) -> list:
        from .mutate import ast_mutants
        return ast_mutants(path, text, lines, rng) if path.endswith(".py") else []


PROFILES = {p.name: p for p in (PythonPytest(),)}


def profile_for(spec: RepoSpec):
    try:
        return PROFILES[spec.profile]
    except KeyError:
        raise ValueError(f"{spec.name}: unknown profile {spec.profile!r}; available: {sorted(PROFILES)}") from None


def load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None
