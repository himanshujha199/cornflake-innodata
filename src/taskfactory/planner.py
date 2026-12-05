"""Feature portfolio planner: from one repository, choose N features that are substantively different.

Track 1 asks for 5 distinct tasks from a single repository that differ in behaviour, rules or
interactions (rewording/renaming doesn't count). Instead of hoping random picks differ, we plan:

1. Survey: the planner model reads the repository's full source and proposes a pool of candidate
   feature requests, each tagged with the subsystem it lives in, the KIND of change (new capability,
   new rule/validation, opt-in change to existing behaviour, new interaction between existing
   components), the modules it touches, its public interface and why it is non-trivial.
2. Select: greedy pick that never repeats a subsystem and spreads change kinds, preferring
   multi-module, higher-difficulty candidates.
3. Distinctness check: an independent judge model reviews the selected set pair by pair; any pair it
   finds not substantively different is replaced from the reserve. The verdict is kept as evidence.

Previously generated titles are passed back to the planner, so repeated runs keep producing new work.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from . import judge, llm
from .config import BUILD_DIR, RUNS_DIR, RepoSpec
from .profiles import profile_for

KINDS = [
    "new capability",
    "new rule or validation",
    "opt-in change to existing behaviour",
    "new interaction between existing components",
]

SURVEY_HEAD = """You are a maintainer of an open-source Python library triaging realistic feature requests.
Propose feature requests that users of this library could plausibly file and a maintainer could accept.

Every candidate must be:
- realistic and useful, consistent with the library's design and style;
- NOT already implemented in the code you are given, and not a trivial alias of something that exists;
- substantial: a real feature, not a one-line switch. It must define at least 4 distinct rules or
  behaviours (including edge cases and error handling) and interact with at least 2 existing features of
  the library (e.g. defaults, env vars, multiple values, prompts, help output, shell completion, error
  messages, the testing runner). Prefer features that touch 2-3 modules; aim for roughly 80-250 changed
  lines of library code. Rate difficulty honestly (5 = a strong engineer needs real design work);
- backwards compatible: existing behaviour only changes when the new feature is explicitly used;
- testable deterministically with pytest and the library's own testing tools (no network, no real
  terminal/TTY, no real time/randomness, no credentials, no security exploits).
"""

SURVEY_SCHEMA_BASE = {   'type': 'object',
    'properties': {   'candidates': {   'type': 'array',
                                        'minItems': 8,
                                        'items': {   'type': 'object',
                                                     'properties': {   'title': {'type': 'string'},
                                                                       'user_story': {   'type': 'string',
                                                                                         'description': 'who '
                                                                                                        'needs '
                                                                                                        'it '
                                                                                                        'and '
                                                                                                        'why, '
                                                                                                        'as '
                                                                                                        'in '
                                                                                                        'a '
                                                                                                        'feature '
                                                                                                        'request'},
                                                                       'behaviour': {   'type': 'string',
                                                                                        'description': 'the '
                                                                                                       'observable '
                                                                                                       'behaviour '
                                                                                                       'and '
                                                                                                       'rules, '
                                                                                                       'precisely'},
                                                                       'subsystem': {'type': 'string'},
                                                                       'kind': {   'type': 'string',
                                                                                   'enum': [   'new '
                                                                                               'capability',
                                                                                               'new rule or '
                                                                                               'validation',
                                                                                               'opt-in '
                                                                                               'change to '
                                                                                               'existing '
                                                                                               'behaviour',
                                                                                               'new '
                                                                                               'interaction '
                                                                                               'between '
                                                                                               'existing '
                                                                                               'components']},
                                                                       'modules': {   'type': 'array',
                                                                                      'items': {   'type': 'string'},
                                                                                      'description': 'repo-relative '
                                                                                                     'source '
                                                                                                     'files '
                                                                                                     'it '
                                                                                                     'touches '
                                                                                                     '(1-3)'},
                                                                       'public_interface': {'type': 'string'},
                                                                       'why_nontrivial': {'type': 'string'},
                                                                       'difficulty': {   'type': 'integer',
                                                                                         'enum': [   1,
                                                                                                     2,
                                                                                                     3,
                                                                                                     4,
                                                                                                     5]}},
                                                     'required': [   'title',
                                                                     'user_story',
                                                                     'behaviour',
                                                                     'subsystem',
                                                                     'kind',
                                                                     'modules',
                                                                     'public_interface',
                                                                     'why_nontrivial',
                                                                     'difficulty']}}},
    'required': ['candidates']}


def _survey_system(subsystems: list[str]) -> str:
    """Prompt text. With a configured subsystem list the text is fixed per repo (stable cache keys)."""
    if subsystems:
        tag = f"""Tag each with exactly one subsystem from: {json.dumps(subsystems)}
and exactly one kind from: {json.dumps(KINDS)}."""
    else:
        tag = f"""First identify 6-10 subsystems of this library (functional areas a user would recognise) and list
them in "subsystems". Tag each candidate with exactly one of those subsystems
and exactly one kind from: {json.dumps(KINDS)}."""
    return SURVEY_HEAD + tag + """
Spread the pool across as many different subsystems and kinds as possible."""


def _survey_schema(subsystems: list[str]) -> dict:
    schema = json.loads(json.dumps(SURVEY_SCHEMA_BASE))
    item = schema["properties"]["candidates"]["items"]["properties"]
    if subsystems:
        item["subsystem"] = {"type": "string", "enum": subsystems}
    else:
        schema["properties"]["subsystems"] = {"type": "array", "items": {"type": "string"}}
        schema["required"] = ["subsystems", "candidates"]
    return schema


DISTINCT_SYSTEM = """You review a planned set of coding tasks for an evaluation benchmark. The tasks must be
substantively different: they must differ in behaviour, rules, or interactions. Two tasks are NOT
substantively different if one is a rewording, renaming or trivial variant of the other, or if they
exercise the same mechanism with different labels. Judge every pair. Be strict."""

DISTINCT_SCHEMA = {
    "type": "object",
    "properties": {
        "pairs": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "a": {"type": "integer"}, "b": {"type": "integer"},
                "substantively_different": {"type": "boolean"},
                "reason": {"type": "string"},
            },
            "required": ["a", "b", "substantively_different", "reason"],
        }},
    },
    "required": ["pairs"],
}

HISTORY = "portfolio_history.json"


def _source_bundle(spec: RepoSpec, root: Path, max_chars: int = 600_000) -> str:
    parts, used = [], 0
    for p in profile_for(spec).source_files(root):
        rel = str(p.relative_to(root))
        if "/_win" in rel or rel.endswith("_compat.py"):
            continue  # platform shims add noise, not feature surface
        text = p.read_text()
        if used + len(text) > max_chars:
            break
        parts.append(f"=== {rel} ===\n{text}")
        used += len(text)
    return "\n\n".join(parts)


def _history(spec: RepoSpec) -> list[str]:
    f = RUNS_DIR / spec.name / HISTORY
    return json.loads(f.read_text()) if f.exists() else []


def record_history(spec: RepoSpec, titles: list[str]) -> None:
    f = RUNS_DIR / spec.name / HISTORY
    f.write_text(json.dumps(sorted(set(_history(spec)) | set(titles)), indent=2))


def survey(spec: RepoSpec, seed: int, pool: int = 14) -> list[dict]:
    root = BUILD_DIR / spec.name / "src"
    # Earlier titles steer LIVE runs toward new features. Replays ignore them: the shipped run was planned
    # with an empty history, so this keeps replays exact even after you've generated tasks yourself.
    avoid = [] if llm.backend() == "replay" else _history(spec)
    prompt = (f"Repository: {spec.name} ({spec.domain}) at {spec.ref}.\n\n{_source_bundle(spec, root)}\n\n"
              f"Propose {pool} candidate feature requests.")
    if avoid:
        prompt += "\nAlready generated earlier (do not repeat or trivially vary these):\n" + \
                  "\n".join(f"- {t}" for t in avoid)
    subsystems = list(spec.subsystems)
    out = llm.complete(prompt, _survey_system(subsystems), schema=_survey_schema(subsystems), salt=f"survey:{seed}")
    allowed = set(subsystems or out.get("subsystems", []))
    known = {str(p.relative_to(root)) for p in profile_for(spec).source_files(root)}
    cands = []
    for i, c in enumerate(out["candidates"]):
        c = dict(c, id=i, modules=[m for m in c["modules"] if m in known][:3])
        if allowed and c["subsystem"] not in allowed:
            c["subsystem"] = "other: " + c["subsystem"]
        if c["modules"]:
            cands.append(c)
    return cands


def _rank_key(c: dict, rng: random.Random) -> tuple:
    return (-c["difficulty"], -len(c["modules"]), rng.random())


def select(cands: list[dict], n: int, seed: int, exclude: set[int] = frozenset()) -> list[dict]:
    """Greedy: one task per subsystem, spread kinds, prefer harder multi-module candidates."""
    rng = random.Random(seed)
    pool = sorted((c for c in cands if c["id"] not in exclude), key=lambda c: _rank_key(c, rng))
    chosen: list[dict] = []
    for c in pool:
        if len(chosen) == n:
            break
        if any(c["subsystem"] == x["subsystem"] for x in chosen):
            continue
        kinds = [x["kind"] for x in chosen]
        if kinds.count(c["kind"]) >= 2 and len(set(kinds)) < len(KINDS):
            continue  # don't let one kind dominate while others are unused
        chosen.append(c)
    for c in pool:  # fill up if constraints were too tight
        if len(chosen) == n:
            break
        if c not in chosen:
            chosen.append(c)
    return chosen


def distinctness(chosen: list[dict], salt: str) -> dict:
    listing = "\n\n".join(
        f"[{i}] {c['title']}\nSubsystem: {c['subsystem']} | Kind: {c['kind']}\nBehaviour: {c['behaviour']}\n"
        f"Interface: {c['public_interface']}" for i, c in enumerate(chosen))
    out = llm.complete(f"Planned tasks:\n\n{listing}\n\nJudge every pair (a<b).", DISTINCT_SYSTEM,
                       schema=DISTINCT_SCHEMA, model=judge.JUDGE_MODEL, salt=f"distinct:{salt}")
    bad = [p for p in out["pairs"] if not p["substantively_different"]]
    return {"pass": not bad, "pairs": out["pairs"], "not_distinct": bad}


def plan(spec: RepoSpec, n: int, seed: int, rounds: int = 3) -> dict:
    """Survey → select → distinctness check, replacing offending picks from the reserve."""
    cands = survey(spec, seed)
    excluded: set[int] = set()
    log = []
    chosen = select(cands, n, seed)
    for rnd in range(rounds):
        verdict = distinctness(chosen, f"{seed}:{rnd}:" + ",".join(str(c["id"]) for c in chosen))
        log.append({"round": rnd, "chosen": [c["id"] for c in chosen], "not_distinct": verdict["not_distinct"]})
        if verdict["pass"]:
            break
        for p in verdict["not_distinct"]:  # drop the later task of each offending pair
            if 0 <= p["b"] < len(chosen):
                excluded.add(chosen[p["b"]]["id"])
        chosen = select(cands, n, seed, exclude=excluded)
    reserve = [c for c in sorted(cands, key=lambda c: _rank_key(c, random.Random(seed)))
               if c not in chosen and c["id"] not in excluded]
    return {"candidates": cands, "chosen": chosen, "reserve": reserve, "distinctness": verdict, "log": log}
