"""Standalone verifier scorer (stdlib only; copied into every task's tests/ dir).

usage: evaluate.py REPORT_JSON FAIL_TO_PASS_JSON PASS_TO_PASS_JSON OUT_DIR

Track 1 reward:
  - any pass_to_pass (regression) test not passing -> 0.0
  - else share of fail_to_pass (feature) tests passing (1.0 when all pass)
  - no pytest report (environment crash) -> no reward file, exit 1 (Harbor records null)
Writes OUT_DIR/reward.txt (the number), reward.json (labeled metrics), results.json (per-test detail).
"""

import json
import sys
from pathlib import Path

PASSING = {"passed", "xpassed"}


def score(outcomes: dict, f2p: list, p2p: list) -> dict:
    f2p_res = {t: outcomes.get(t, "missing") for t in f2p}
    p2p_failed = {t: outcomes.get(t, "missing") for t in p2p if outcomes.get(t) not in PASSING}
    f2p_pass = sum(o in PASSING for o in f2p_res.values())
    share = f2p_pass / len(f2p) if f2p else 1.0
    reward = 0.0 if p2p_failed else round(share, 4)
    return {"reward": reward, "f2p": f2p_res, "p2p_failed": p2p_failed, "f2p_pass": f2p_pass,
            "f2p_total": len(f2p), "p2p_total": len(p2p)}


def main(report_path: str, f2p_path: str, p2p_path: str, out_dir: str) -> int:
    out = Path(out_dir)
    try:
        report = json.loads(Path(report_path).read_text())
    except (OSError, ValueError):
        print("no pytest report: environment error, reward left null", file=sys.stderr)
        return 1
    outcomes = {t["nodeid"]: t.get("outcome", "error") for t in report.get("tests", [])}
    s = score(outcomes, json.loads(Path(f2p_path).read_text()), json.loads(Path(p2p_path).read_text()))
    (out / "reward.txt").write_text(f"{s['reward']}\n")
    (out / "reward.json").write_text(json.dumps({
        "reward": s["reward"],
        "fail_to_pass_rate": round(s["f2p_pass"] / s["f2p_total"], 4) if s["f2p_total"] else 1.0,
        "pass_to_pass_failures": len(s["p2p_failed"]),
    }))
    (out / "results.json").write_text(json.dumps({
        "report_found": True, "f2p": s["f2p"], "p2p_failed": s["p2p_failed"], "p2p_total": s["p2p_total"],
    }))
    print(f"reward={s['reward']} feature={s['f2p_pass']}/{s['f2p_total']} regressions={len(s['p2p_failed'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
