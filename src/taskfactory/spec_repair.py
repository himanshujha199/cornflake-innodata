"""Generation-time spec repair shared by all families.

Loop (max ROUNDS): render → leak check (G7) + consistency judge (G8) → if problems, ask the
writer to revise requirements/examples with the exact gaps → re-render.
The final instruction is re-judged by the G8 gate at validation (same prompt ⇒ cached verdict).
"""

from __future__ import annotations

from typing import Callable

from . import judge
from .validate import leaked_lines

ROUNDS = 2

_REQ_HEAD = r"## (?:Requirements|Expected behaviour)\n"


def rerender(instruction: str, spec_json: dict) -> str:
    """Family-agnostic re-render: replace the requirements and examples sections in place."""
    import re
    req = "\n".join(f"- {r}" for r in spec_json["requirements"]) + "\n"
    ex = "\n".join(f"- {e}" for e in spec_json.get("examples", [])) or "- (none)"
    out = re.sub(rf"({_REQ_HEAD}).*?(?=\n## )", lambda m: m.group(1) + req, instruction, count=1, flags=re.S)
    out = re.sub(r"(## Examples\n).*?(?=\n## )", lambda m: m.group(1) + ex + "\n", out, count=1, flags=re.S)
    return out


def current_spec(instruction: str) -> dict:
    """Parse requirements/examples bullets back out of a rendered instruction."""
    import re
    def bullets(head: str) -> list[str]:
        m = re.search(rf"{head}(.*?)(?=\n## |\Z)", instruction, flags=re.S)
        return [l[2:].strip() for l in (m.group(1) if m else "").splitlines() if l.startswith("- ")]
    return {"requirements": bullets(_REQ_HEAD), "examples": bullets(r"## Examples\n")}


def finalize(render: Callable[[dict], str], spec_json: dict, solution_code: str,
             tests: dict[str, str], salt: str) -> tuple[str, dict, list[dict]]:
    log: list[dict] = []
    instruction = render(spec_json)
    for rnd in range(ROUNDS + 1):
        leaks = leaked_lines(instruction, solution_code)
        verdict = judge.check(instruction, tests)
        log.append({"round": rnd, "leaks": len(leaks), "unsupported": len(verdict["unsupported"]),
                    "g8_pass": verdict["pass"]})
        if not leaks and verdict["pass"]:
            break
        if rnd == ROUNDS:
            break
        gaps = dict(verdict)
        gaps["unsupported"] = list(verdict["unsupported"]) + [
            {"test": "(instruction text)", "assertion": "copied implementation code",
             "missing": f"Remove this verbatim implementation line and describe it in words: {l}"}
            for l in leaks
        ]
        rev = judge.revise_spec(instruction, tests, gaps, salt=f"{salt}:{rnd}")
        spec_json = {**spec_json, "requirements": rev["requirements"], "examples": rev["examples"]}
        instruction = render(spec_json)
    return instruction, spec_json, log
