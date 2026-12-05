"""G8 spec ↔ test consistency judge.

The judge sees ONLY the instruction and the hidden tests (never the solution). For every
assertion it must say whether the instruction specifies the asserted behaviour, and quote the
supporting text. Quotes are then verified programmatically: an assertion only counts as
supported if its quote really occurs in the instruction. This stops a judge from "supporting"
behaviour from its own memory of a popular library, or from a hallucinated sentence.

Measured on deliberately weakened instructions (negative controls) before trusting it.
"""

from __future__ import annotations

import os
import re

from . import llm

JUDGE_MODEL = os.environ.get("TASKFACTORY_JUDGE_MODEL", "opus")
MAX_TEST_LINES = 450
MIN_QUOTE_CHARS = 5

SYSTEM = """You audit coding-task specifications against the hidden tests that will grade them.
Assume you have NEVER seen this library: ignore anything you know about it. The engineer
doing the task knows only the instruction text plus the code already in the repo.

For EACH assert (or pytest.raises / expected exception) in the tests, decide:
- supported: the instruction text states this behaviour (the value, format, exception type,
  default, boundary rule, name...), or it follows by plain logic from stated rules.
  Give the exact supporting text from the instruction in "quote", copied character for character
  (a short contiguous excerpt is best).
- unsupported: the engineer would have to guess or use outside knowledge of this library.
  Put "" in quote and say what is missing.
Calling, constructing or importing the function named in the Interface section is always supported.
Be strict and literal."""

SCHEMA = {
    "type": "object",
    "properties": {
        "assertions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "test": {"type": "string"},
                    "assertion": {"type": "string", "description": "the assert / raises line, abbreviated"},
                    "verdict": {"type": "string", "enum": ["supported", "unsupported"]},
                    "quote": {"type": "string"},
                    "missing": {"type": "string"},
                },
                "required": ["test", "assertion", "verdict", "quote", "missing"],
            },
        }
    },
    "required": ["assertions"],
}


def _norm(s: str) -> str:
    """Normalise formatting noise: quote styles, backticks, escapes, whitespace, case."""
    s = s.replace("`", "").replace("\\", "")
    s = re.sub(r"[‘’“”\"']", "'", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_found(quote: str, instruction: str) -> bool:
    q = _norm(quote).strip(" .")
    if len(q) < MIN_QUOTE_CHARS:
        return False
    hay = _norm(instruction)
    if q in hay:
        return True
    # Allow an elided quote ("A ... B"): every fragment must appear in order.
    parts = [p.strip(" .") for p in re.split(r"\.\.\.|…", q) if p.strip(" .")]
    pos = 0
    for p in parts:
        i = hay.find(p, pos)
        if len(p) < 4 or i < 0:
            return False
        pos = i + len(p)
    return bool(parts)


REVISE_SYSTEM = """You revise a coding-task specification so it fully specifies the behaviour its hidden tests check.
Keep everything that is correct; add or sharpen requirements to cover the listed gaps, stating
the concrete values/formats/keys the tests expect. Plain language only; never include
implementation code and never mention the tests."""

REVISE_SCHEMA = {
    "type": "object",
    "properties": {
        "requirements": {"type": "array", "items": {"type": "string"}, "minItems": 2},
        "examples": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["requirements", "examples"],
}


def revise_spec(instruction: str, tests: dict[str, str], verdict: dict, salt: str = "") -> dict:
    """Ask the writer model to close the gaps the judge found. Returns new requirements/examples."""
    block, _, _ = _pack_tests(tests)
    gaps = "\n".join(f"- {u['test']}: {u['assertion']} -> {u['missing']}" for u in verdict["unsupported"])
    return llm.complete(
        f"## Current instruction\n{instruction}\n\n## Hidden tests\n```python\n{block}\n```\n\n"
        f"## Gaps found by a reviewer\n{gaps}",
        REVISE_SYSTEM, schema=REVISE_SCHEMA, salt=f"revise:{salt}")


def _pack_tests(tests: dict[str, str]) -> tuple[str, int, int]:
    """Deduplicate by source (parametrized ids share code); cap total size."""
    seen: dict[str, str] = {}
    for nodeid, src in tests.items():
        seen.setdefault(src, nodeid.split("[", 1)[0])
    blocks, used = [], 0
    for src, name in seen.items():
        n = src.count("\n") + 1
        if used + n > MAX_TEST_LINES and blocks:
            break
        blocks.append(f"# {name}\n{src}")
        used += n
    return "\n\n".join(blocks), len(blocks), len(seen)


def check(instruction: str, tests: dict[str, str], salt: str = "") -> dict:
    """tests: nodeid -> test function source. Returns the G8 gate verdict."""
    if not tests:
        return {"pass": False, "reason": "no test sources found", "unsupported": []}
    block, judged, total = _pack_tests(tests)
    prompt = f"""## Instruction
{instruction}

## Hidden tests
```python
{block}
```

Audit every assertion above."""
    out = llm.complete(prompt, SYSTEM, schema=SCHEMA, model=JUDGE_MODEL, salt=f"v2:{salt}")
    rows = out.get("assertions", [])
    bad = []
    for r in rows:
        if r.get("verdict") != "supported":
            bad.append({"test": r["test"], "assertion": r.get("assertion", ""), "why": "judged unsupported",
                        "missing": r.get("missing", "")})
        elif not quote_found(r.get("quote", ""), instruction):
            bad.append({"test": r["test"], "assertion": r.get("assertion", ""), "why": "quote not in instruction",
                        "missing": f"claimed support {r.get('quote', '')[:120]!r} not found in instruction"})
    return {
        "pass": bool(rows) and not bad,
        "judge_model": JUDGE_MODEL,
        "tests_judged": judged,
        "tests_total": total,
        "assertions": len(rows),
        "unsupported": bad,
    }
