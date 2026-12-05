from taskfactory import diffutil, planner
from taskfactory.novelty import new_identifiers


def _c(i, sub, kind, diff=3, mods=2):
    return {"id": i, "title": f"t{i}", "subsystem": sub, "kind": kind, "difficulty": diff,
            "modules": [f"m{j}.py" for j in range(mods)]}


def test_select_distinct_subsystems_and_spread_kinds():
    S = [f"subsystem {i}" for i in range(8)]
    K = planner.KINDS
    cands = [_c(0, S[0], K[0], 5), _c(1, S[0], K[1], 5), _c(2, S[1], K[0], 4), _c(3, S[2], K[0], 4),
             _c(4, S[3], K[0], 4), _c(5, S[4], K[2], 2), _c(6, S[5], K[3], 2), _c(7, S[6], K[1], 1)]
    chosen = planner.select(cands, 5, seed=0)
    assert len(chosen) == 5
    assert len({c["subsystem"] for c in chosen}) == 5            # never repeats a subsystem
    assert max([c["kind"] for c in chosen].count(k) for k in K) <= 2  # no kind dominates
    assert chosen[0]["difficulty"] == 5                          # harder candidates first
    again = planner.select(cands, 5, seed=0, exclude={chosen[0]["id"]})
    assert chosen[0]["id"] not in {c["id"] for c in again}


def test_new_identifiers_from_solution_diff():
    old = "def echo(message=None):\n    pass\n"
    new = ('def echo(message=None):\n    pass\n\n\ndef echo_table(\n    rows,\n    max_width: int = 80,\n):\n'
           '    """x"""\n    return "--table-style"\n\n\nclass TableStyle:\n    pass\n')
    names = new_identifiers(diffutil.modify("src/click/utils.py", old, new))
    assert {"echo_table", "TableStyle", "max_width", "--table-style"} <= set(names)
    assert "echo" not in names


def test_upstream_pin_survives_refetch(tmp_path):
    import subprocess
    from taskfactory.novelty import _git, _upstream_ref
    up, clone = tmp_path / "up", tmp_path / "clone"
    run = lambda *a, cwd: subprocess.run(a, cwd=cwd, check=True, capture_output=True)
    up.mkdir(); run("git", "init", "-q", "-b", "main", cwd=up)
    for i in range(2):
        (up / "f.txt").write_text(str(i)); run("git", "add", "-A", cwd=up)
        run("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"c{i}", cwd=up)
    first = _git(up, "rev-parse", "HEAD~1").strip()
    run("git", "clone", "-q", str(up), str(clone), cwd=tmp_path)
    assert _git(clone, "rev-parse", "origin/main").strip() != first        # clone sees the latest head
    _upstream_ref(str(clone), "main", first)
    run("git", "fetch", "-q", "origin", cwd=clone)                          # something re-fetches...
    ref = _upstream_ref(str(clone), "main", first)                          # ...the pin is re-applied
    assert _git(clone, "rev-parse", ref).strip() == first
