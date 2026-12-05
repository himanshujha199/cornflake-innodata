import ast
import json
import subprocess
from pathlib import Path

from taskfactory import diffutil
from taskfactory.evaluate import main as evaluate_main
from taskfactory.mapper import find_functions, signature_source, stub_out
from taskfactory.validate import leaked_lines

SRC = '''"""Module doc."""


def area(width, height):
    """Return the area.

    >>> area(2, 3)
    6
    """
    if width < 0 or height < 0:
        raise ValueError("negative")
    return width * height


class Shape:
    def scale(
        self,
        factor: float,
    ) -> "Shape":
        self.size = self.size * factor
        return self

    def __repr__(self):
        return "Shape()"

    def one(self): return 1
'''


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_diffs_apply_with_git(tmp_path: Path):
    repo = tmp_path / "r"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "pkg" / "m.py").write_text(SRC)
    (repo / "tests" / "test_m.py").write_text("def test_x():\n    assert True\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")

    site = next(s for s in find_functions(repo) if s.qualname == "area")
    stubbed = stub_out(SRC, site)
    start = diffutil.join(diffutil.modify("pkg/m.py", SRC, stubbed),
                          diffutil.delete("tests/test_m.py", "def test_x():\n    assert True\n"))
    (tmp_path / "start.diff").write_text(start)
    _git(repo, "apply", str(tmp_path / "start.diff"))
    assert (repo / "pkg" / "m.py").read_text() == stubbed
    assert not (repo / "tests" / "test_m.py").exists()

    (tmp_path / "sol.diff").write_text(diffutil.modify("pkg/m.py", stubbed, SRC))
    _git(repo, "apply", str(tmp_path / "sol.diff"))
    assert (repo / "pkg" / "m.py").read_text() == SRC

    (tmp_path / "add.diff").write_text(diffutil.add("tests/test_m.py", "def test_x():\n    assert True\n"))
    _git(repo, "apply", str(tmp_path / "add.diff"))
    assert (repo / "tests" / "test_m.py").exists()


def test_mapper_finds_sites_and_stub_parses(tmp_path: Path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text(SRC)
    sites = {s.qualname: s for s in find_functions(tmp_path)}
    assert set(sites) == {"area", "Shape.scale"}  # dunders and one-liners skipped
    for s in sites.values():
        stubbed = stub_out(SRC, s)
        ast.parse(stubbed)
        assert f'NotImplementedError("TODO: implement {s.qualname}")' in stubbed
    assert "doctest" not in stub_out(SRC, sites["area"]) and ">>> area" not in stub_out(SRC, sites["area"])
    sig = signature_source(SRC, sites["Shape.scale"])
    assert sig.strip().startswith("def scale(") and sig.strip().endswith('-> "Shape":')


def test_leak_check():
    code = 'if width < 0 or height < 0:\n    raise ValueError("negative")\nreturn width * height'
    assert leaked_lines("Raise ValueError when either side is negative.", code) == []
    assert leaked_lines("Do: if width < 0 or height < 0: then fail", code) == ["if width < 0 or height < 0:"]
    # Lines inside the Interface section are the published contract, not leaks.
    sig = "    width_in_pixels: int = 100,\n    height_in_pixels: int = 100,"
    instr = "# T\n\n## Requirements\n- x\n\n## Interface\n```python\ndef f(\n" + sig + "\n)\n```\n\n## Examples\n- y\n"
    assert leaked_lines(instr, sig + "\nreturn width_in_pixels * height_in_pixels") == []
    assert leaked_lines(instr + "\nnote: width_in_pixels: int = 100,", sig) == ["width_in_pixels: int = 100,"]


def test_evaluate_reward_track1_formula(tmp_path: Path):
    def run(outcomes, f2p, p2p):
        report = {"tests": [{"nodeid": k, "outcome": v} for k, v in outcomes.items()]}
        (tmp_path / "r.json").write_text(json.dumps(report))
        (tmp_path / "f.json").write_text(json.dumps(f2p))
        (tmp_path / "p.json").write_text(json.dumps(p2p))
        rc = evaluate_main(str(tmp_path / "r.json"), str(tmp_path / "f.json"), str(tmp_path / "p.json"), str(tmp_path))
        return rc, float((tmp_path / "reward.txt").read_text())

    base = {"f1": "passed", "f2": "failed", "f3": "passed", "f4": "passed", "r1": "passed", "r2": "passed"}
    assert run(base, ["f1", "f2", "f3", "f4"], ["r1", "r2"]) == (0, 0.75)        # share of feature tests
    assert run(base, ["f1", "f3"], ["r1", "r2"]) == (0, 1.0)                     # all feature tests pass
    assert run({**base, "r2": "failed"}, ["f1", "f3"], ["r1", "r2"]) == (0, 0.0) # any regression -> 0
    assert run(base, ["f1", "missing"], ["r1"]) == (0, 0.5)                     # missing counts as failing
    metrics = json.loads((tmp_path / "reward.json").read_text())
    assert set(metrics) == {"reward", "fail_to_pass_rate", "pass_to_pass_failures"}
    assert all(isinstance(v, (int, float)) for v in metrics.values())           # Harbor requires numbers

    # No pytest report (environment crash): no reward file, non-zero exit -> Harbor records null.
    (tmp_path / "reward.txt").unlink()
    rc = evaluate_main(str(tmp_path / "nope.json"), str(tmp_path / "f.json"), str(tmp_path / "p.json"), str(tmp_path))
    assert rc == 1 and not (tmp_path / "reward.txt").exists()


def test_export_scan_flags_local_paths_but_not_windows_fixtures(tmp_path: Path):
    from taskfactory.export import scan
    (tmp_path / "ok.py").write_text('URLS = ["file:///C:/Users/test/f.txt", "C:/Users/x", "file:///home/user/doc.pdf"]\n')
    assert scan(tmp_path) == []
    local = "/" + "Users" + "/someone/project/x.diff"   # built in pieces so this file itself stays clean
    (tmp_path / "bad.json").write_text('{"patch": "%s"}\n' % local)
    assert any("bad.json" in b for b in scan(tmp_path))


def test_task_toml_is_valid_harbor_config_with_separate_verifier():
    import tomllib
    from harbor.models.task.config import TaskConfig
    from taskfactory.config import load_repos
    from taskfactory.task import Task, _task_toml
    spec = load_repos()["click"]
    t = Task(id="x", family="feature", repo="click", ref=spec.ref, sha=spec.base_commit, base_image="i",
             instruction="", start_diff="", solution_diff="", test_tree={}, f2p=["a"], p2p=["b"],
             meta={"spec": {"title": 'T "q"'}, "subsystem": "s", "interaction": "k"})
    raw = tomllib.loads(_task_toml(t, spec))
    cfg = TaskConfig.model_validate(raw)
    assert "base_commit" not in raw and cfg.metadata["base_commit"] == spec.base_commit  # lint-clean placement
    assert cfg.verifier.environment_mode.value == "separate"
    assert cfg.artifacts == ["/tmp/agent.patch"]
    assert cfg.verifier.collect[0].command.endswith("-- src > /tmp/agent.patch")
    assert cfg.verifier.network_mode.value == "no-network"


def test_source_dirs_never_empty(monkeypatch, tmp_path):
    import dataclasses
    import pytest
    from taskfactory import config
    from taskfactory.config import load_repos
    from taskfactory.task import collect_command, source_dirs
    spec = load_repos()["click"]
    assert source_dirs(spec) == ["src"] and collect_command(spec).endswith("-- src > /tmp/agent.patch")
    bare = dataclasses.replace(spec, source_dirs=(), name="nosuchrepo")
    monkeypatch.setattr(config, "BUILD_DIR", tmp_path)   # no exported tree available
    with pytest.raises(RuntimeError, match="source folders"):
        source_dirs(bare)
