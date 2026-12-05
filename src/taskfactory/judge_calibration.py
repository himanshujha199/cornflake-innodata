"""Measure the G8 judge itself: does it accept real instructions and reject weakened ones?

For a sample of tasks we judge three instructions against the same hidden tests:
  real  - the task's instruction                                   (expect: pass)
  half  - background + first half of the requirements, no examples (expect: mostly fail)
  bare  - title + interface only                                   (expect: fail)
Reports acceptance on `real` and catch rate on `half` / `bare`.
"""

from __future__ import annotations

import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import judge
from .config import RUNS_DIR
from .config import load_repos
from .profiles import profile_for
from .task import TASKS_DIR, load_task
from .testsrc import test_source


def _sections(instr: str) -> tuple[str, str, list[str], str]:
    title = instr.split("\n", 1)[0]
    head = instr.split("## Requirements")[0]
    reqs = instr.split("## Requirements", 1)[1].split("## Interface", 1)[0].strip().splitlines()
    iface = "## Interface" + instr.split("## Interface", 1)[1].split("## Examples", 1)[0]
    return title, head, reqs, iface


def variants(instr: str) -> dict[str, str]:
    title, head, reqs, iface = _sections(instr)
    half = reqs[: max(1, len(reqs) // 2)]
    return {
        "real": instr,
        "half": head + "## Requirements\n" + "\n".join(half) + "\n\n" + iface,
        "bare": title + "\n\n" + iface,
    }


def run(sample: int = 10, seed: int = 0, workers: int = 5) -> dict:
    dirs = sorted(p.parent for p in TASKS_DIR.glob("*/*/factory.json"))
    rng = random.Random(seed)
    rng.shuffle(dirs)
    dirs = dirs[:sample]

    def one(args):
        d, name = args
        t = load_task(d)
        prof = profile_for(load_repos()[t.repo])
        srcs = {x: s for x in t.f2p if (s := prof.test_source(x, t.test_tree))}
        r = judge.check(variants(t.instruction)[name], srcs)
        return {"task": d.name, "family": t.family, "variant": name, "pass": r["pass"],
                "unsupported": len(r["unsupported"]), "assertions": r.get("assertions", 0)}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(one, [(d, v) for d in dirs for v in ("real", "half", "bare")]))
    stats = {}
    for v in ("real", "half", "bare"):
        rs = [r for r in rows if r["variant"] == v]
        stats[v] = {"n": len(rs), "passed": sum(r["pass"] for r in rs)}
    result = {
        "judge_model": judge.JUDGE_MODEL,
        "accept_rate_real": stats["real"]["passed"] / max(1, stats["real"]["n"]),
        "catch_rate_half": 1 - stats["half"]["passed"] / max(1, stats["half"]["n"]),
        "catch_rate_bare": 1 - stats["bare"]["passed"] / max(1, stats["bare"]["n"]),
        "rows": rows,
    }
    (RUNS_DIR / "judge_calibration.json").write_text(json.dumps(result, indent=2))
    return result
