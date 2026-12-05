"""G5 mutation testing: are the hidden tests strong enough to reject wrong solutions?

Two mutant sources, both applied to the *solved* code, only inside the lines the solution adds:
- AST mutants (cheap, systematic): flip comparison/arithmetic/boolean operators, nudge constants,
  negate conditions, replace return values.
- LLM mutants (strong, realistic): "plausible but wrong" implementations that violate the spec subtly.
A mutant is killed if at least one fail-to-pass test does not pass. A control run of the unmutated
solution through the same path must pass, so harness errors are never counted as kills.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import diffutil, llm
from .config import BUILD_DIR, ROOT, RUNS_DIR, load_repos
from .edits import EditError, apply_edits
from .mapper import source_files
from .runner import PASS, run_tests
from .task import Task
from .testsrc import node_file

MAX_AST_MUTANTS = 8
N_LLM_MUTANTS = 3


@dataclass
class Mutant:
    kind: str       # ast:<operator> | llm
    desc: str
    files: dict     # path -> mutated content


def materialize(task: Task) -> Path:
    """Base tree + start_diff + solution_diff + hidden tests, in a temp dir."""
    root = Path(tempfile.mkdtemp(prefix=f"tf-solved-{task.id[:30]}-"))
    shutil.copytree(BUILD_DIR / task.repo / "src", root, dirs_exist_ok=True)
    for name, diff in (("start", task.start_diff), ("solution", task.solution_diff)):
        if diff.strip():
            p = root / f".{name}.diff"
            p.write_text(diff)
            subprocess.run(["git", "apply", "--whitespace=nowarn", p.name], cwd=root, check=True,
                           capture_output=True)
            p.unlink()
    for rel, content in task.test_tree.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    return root


def changed_lines(solution_diff: str) -> dict[str, set[int]]:
    """New-file line numbers of '+' lines per path."""
    out: dict[str, set[int]] = {}
    path, line = None, 0
    for l in solution_diff.splitlines():
        if l.startswith("+++ "):
            path = None if l.endswith("/dev/null") else l[6:]
            out.setdefault(path, set()) if path else None
        elif l.startswith("@@"):
            m = re.search(r"\+(\d+)", l)
            line = int(m.group(1)) if m else 0
        elif path and l.startswith("+"):
            out[path].add(line)
            line += 1
        elif path and not l.startswith("-"):
            line += 1
    return out


_CMP_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
             ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
_BIN_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv, ast.Div: ast.Mult,
             ast.FloorDiv: ast.Mult, ast.Mod: ast.FloorDiv}


def _segment_replace(text: str, node: ast.AST, new_src: str) -> str:
    lines = text.splitlines(keepends=True)
    s, e = node.lineno - 1, node.end_lineno - 1
    before = "".join(lines[:s]) + lines[s][:node.col_offset]
    after = lines[e][node.end_col_offset:] + "".join(lines[e + 1:])
    return before + new_src + after


def ast_mutants(path: str, text: str, lines: set[int], rng: random.Random) -> list[Mutant]:
    tree = ast.parse(text)
    skip: set[int] = set()  # docstrings and f-string internals: mutating them is pointless or fragile
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
        if isinstance(node, ast.JoinedStr):
            skip.update(id(n) for n in ast.walk(node))
    cands: list[tuple[str, ast.AST, str]] = []
    for node in ast.walk(tree):
        ln = getattr(node, "lineno", None)
        if ln is None or ln not in lines or getattr(node, "end_lineno", ln) != ln or id(node) in skip:
            continue  # single-line nodes inside the solution only (keeps replacement exact)
        try:
            if isinstance(node, ast.Compare) and type(node.ops[0]) in _CMP_SWAP:
                m = copy.deepcopy(node)
                m.ops[0] = _CMP_SWAP[type(node.ops[0])]()
                cands.append(("cmp", node, ast.unparse(m)))
            elif isinstance(node, ast.BinOp) and type(node.op) in _BIN_SWAP:
                m = copy.deepcopy(node)
                m.op = _BIN_SWAP[type(node.op)]()
                cands.append(("arith", node, ast.unparse(m)))
            elif isinstance(node, ast.BoolOp):
                m = copy.deepcopy(node)
                m.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
                cands.append(("bool", node, ast.unparse(m)))
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
                cands.append(("not", node, f"({ast.unparse(node.operand)})"))
            elif isinstance(node, ast.Constant) and type(node.value) is int:
                cands.append(("const", node, repr(node.value + 1)))
            elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
                cands.append(("const", node, repr(not node.value)))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value and len(node.value) < 40:
                cands.append(("const", node, repr(node.value + "X")))
            elif isinstance(node, ast.If):
                pass  # handled via test expression below
            elif isinstance(node, ast.Return) and node.value is not None:
                cands.append(("return", node, "return None"))
        except Exception:
            continue
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While)) and node.test.lineno in lines and node.test.end_lineno == node.test.lineno:
            cands.append(("negate", node.test, f"not ({ast.unparse(node.test)})"))
    # Round-robin across operator kinds (seeded) so every kind gets a turn before any repeats.
    by_kind: dict[str, list] = {}
    for c in cands:
        by_kind.setdefault(c[0], []).append(c)
    kinds = sorted(by_kind)
    rng.shuffle(kinds)
    for k in kinds:
        rng.shuffle(by_kind[k])
    picked = []
    while len(picked) < MAX_AST_MUTANTS and any(by_kind.values()):
        for k in kinds:
            if by_kind[k] and len(picked) < MAX_AST_MUTANTS:
                picked.append(by_kind[k].pop())
    out = []
    for kind, node, new in picked:
        mutated = _segment_replace(text, node, new)
        try:
            ast.parse(mutated)
        except SyntaxError:
            continue
        if mutated != text:
            out.append(Mutant(f"ast:{kind}", f"{path}:{node.lineno} -> {new[:60]}", {path: mutated}))
    return out


LLM_SYSTEM = """You create realistic WRONG implementations to test the strength of a test suite.
Given a task spec and the correct solution, produce subtly incorrect variants a competent but careless
engineer might write: off-by-one, a missed edge case from the spec, wrong default, wrong boundary,
wrong ordering, wrong exception type. Each variant must violate the spec, still be valid Python, and
look plausible. Express each as search/replace edits on the solved code ("search" must be an exact,
unique snippet of the solved file)."""

LLM_SCHEMA = {
    "type": "object",
    "properties": {"mutants": {"type": "array", "minItems": 1, "maxItems": N_LLM_MUTANTS, "items": {
        "type": "object",
        "properties": {
            "bug": {"type": "string", "description": "which spec requirement it violates"},
            "edits": {"type": "array", "minItems": 1, "items": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "search": {"type": "string"},
                               "replace": {"type": "string"}},
                "required": ["path", "search", "replace"]}},
        },
        "required": ["bug", "edits"]}}},
    "required": ["mutants"],
}


def llm_mutants(task: Task, root: Path, src_prefixes: tuple[str, ...], syntax_error=None,
                extensions: tuple[str, ...] = (".py",)) -> list[Mutant]:
    prompt = f"""## Task spec
{task.instruction}

## Correct solution (unified diff against the starting code)
```diff
{task.solution_diff[:12000]}
```

Produce {N_LLM_MUTANTS} distinct wrong variants."""
    out = llm.complete(prompt, LLM_SYSTEM, schema=LLM_SCHEMA, salt=f"mutants:{task.id}")
    muts = []
    for m in out.get("mutants", [])[:N_LLM_MUTANTS]:
        try:
            files = apply_edits(root, m["edits"], allowed_prefixes=src_prefixes,
                                syntax_error=syntax_error, extensions=extensions)
        except (EditError, KeyError):
            continue
        muts.append(Mutant("llm", m.get("bug", "")[:200], {p: new for p, (_, new) in files.items()}))
    return muts


def _patch_for(task: Task, root: Path, mutated: dict[str, str]) -> str:
    """Diff from the base env image to (solved tree + mutation + hidden tests)."""
    base = BUILD_DIR / task.repo / "src"
    touched = set(changed_lines(task.solution_diff)) | set(mutated)
    parts = []
    for rel in sorted(touched):
        new = mutated.get(rel, (root / rel).read_text())
        old = (base / rel).read_text() if (base / rel).exists() else None
        parts.append(diffutil.add(rel, new) if old is None else diffutil.modify(rel, old, new))
    for rel, content in task.test_tree.items():
        old = (base / rel).read_text() if (base / rel).exists() else None
        if old != content:
            parts.append(diffutil.add(rel, content) if old is None else diffutil.modify(rel, old, content))
    return diffutil.join(*parts)


def mutation_gate(task: Task, seed: int = 0) -> dict:
    spec = load_repos()[task.repo]
    root = materialize(task)
    try:
        from .profiles import profile_for
        prof = profile_for(spec)
        base = BUILD_DIR / task.repo / "src"
        src_files = [str(p.relative_to(base)) for p in prof.source_files(base)]
        src_prefixes = tuple(sorted({p.split("/")[0] + "/" for p in src_files}))
        exts = tuple(sorted({Path(p).suffix for p in src_files if Path(p).suffix})) or (".py",)
        rng = random.Random(f"{seed}:{task.id}")
        muts: list[Mutant] = []
        for rel, lines in changed_lines(task.solution_diff).items():
            if (root / rel).exists():
                muts += prof.ast_mutants(rel, (root / rel).read_text(), lines, rng)
        muts += llm_mutants(task, root, src_prefixes, prof.syntax_error, exts)
        work = RUNS_DIR / task.repo / "mutation" / task.id
        # Same rule as the verifier: a submission is rejected if ANY f2p or p2p test fails.
        # So run the full suite (2-7 s here) and count a mutant as killed on any such failure.
        graded = set(task.f2p) | set(task.p2p)
        equivalent = set(task.meta.get("equivalent_mutants", []))

        def killed(name: str, files: dict) -> bool | None:
            p = work / f"{name}.diff"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(_patch_for(task, root, files))
            r = run_tests(spec, work / name, patches=[p])
            if not r.patch_applied or not r.outcomes:
                return None
            return any(r.outcomes.get(t) != PASS for t in graded)

        if killed("control", {}) is not False:
            return {"pass": False, "reason": "control (unmutated solution) did not pass via mutation harness"}
        rows = []
        for i, m in enumerate(muts):
            name = f"m{i:02d}"
            k = killed(name, m.files)
            mdiff = diffutil.join(*(diffutil.modify(p, (root / p).read_text(), new) for p, new in m.files.items()))
            row = {"name": name, "kind": m.kind, "desc": m.desc, "killed": k,
                   "patch": str((work / f"{name}.diff").relative_to(ROOT)), "mutant_diff": mdiff[:3000]}
            if k is False and hashlib.sha1(row["mutant_diff"].encode()).hexdigest()[:16] in equivalent:
                row.update(killed=None, equivalent=True)  # confirmed equivalent earlier by the judge
            rows.append(row)
        result = score(rows)
        result["equivalent_excluded"] = sum(1 for r in rows if r.get("equivalent"))
        return result
    finally:
        shutil.rmtree(root, ignore_errors=True)


def score(rows: list[dict]) -> dict:
    """Gate verdict from per-mutant kill results (shared with test strengthening)."""
    ast_rows = [r for r in rows if r["kind"].startswith("ast") and r["killed"] is not None]
    llm_rows = [r for r in rows if r["kind"] == "llm" and r["killed"] is not None]
    ast_rate = sum(r["killed"] for r in ast_rows) / len(ast_rows) if ast_rows else None
    llm_killed = sum(r["killed"] for r in llm_rows)
    ok_ast = ast_rate is None or len(ast_rows) < 3 or ast_rate >= 0.5
    ok_llm = not llm_rows or llm_killed >= min(2, len(llm_rows))
    return {
        "pass": ok_ast and ok_llm,
        "ast_kill_rate": None if ast_rate is None else round(ast_rate, 3),
        "ast_mutants": len(ast_rows),
        "llm_killed": llm_killed, "llm_mutants": len(llm_rows),
        "survivors": [r for r in rows if r["killed"] is False],
        "killed_rows": [{k: r[k] for k in ("name", "kind", "desc")} for r in rows if r["killed"]],
    }
