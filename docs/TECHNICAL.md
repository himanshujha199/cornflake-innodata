# Coding Task Factory: technical explanation

This document explains how the factory works, why it is built this way, what we reused, which models it
uses and how it produces meaningfully different tasks. Exact numbers for the submitted run are in
[`evidence/REPORT.md`](../evidence/REPORT.md); the fix log is in [`FIXES.md`](FIXES.md).

## 1. The problem and our design principles

The task is to build a **factory**, not a set of tasks: a reusable pipeline that reads a repository at a
real commit and keeps producing realistic feature-development tasks, each with a requirement document, a
reference solution and tests, that are provably valid.

Public coding benchmarks taught us what goes wrong:

- **SWE-bench** showed the fail-to-pass / pass-to-pass recipe, but later audits found many tasks whose
  issue text leaked the answer, whose tests were too weak, or whose tests rejected correct solutions.
- **SWE-bench Verified** responded with ~500 human-verified tasks, because automatically mined tasks were
  often under-specified.
- **LiveCodeBench** keeps adding fresh problems because static benchmarks get absorbed into training data.

From that we took seven principles:

1. **Environment first.** Build one exact, reproducible environment per repository commit; every task is a
   patch plus tests on top of it.
2. **Execution decides.** Every claim (tests fail before, pass after, no regressions) is checked by running
   the repository's own test runner, inside Docker, with no network.
3. **Independent checkers.** The model that writes a task never grades it. Separate checks, with separate
   prompts and no access to the solution, judge the spec.
4. **Measure the checkers.** A check that always passes is worthless. We test our judges with deliberately
   broken inputs and report the catch rates.
5. **Repair automatically, never by hand.** Problems found by a check are fed back to the generator with the
   evidence (real pytest output, the exact leaked line, the unspecified assertion) until fixed or replaced.
6. **Repeatable by construction.** Pinned commits, pinned tools, seeded choices, and an exact replay cache.
7. **Reusable.** Repository specifics are configuration; language specifics live in one pluggable profile.

## 2. Architecture

```
repos.toml (repo, base commit, install, tests)          language profile (python-pytest)
        │                                                        │
        ▼                                                        ▼
 Environment builder ── self-contained Dockerfile: shallow fetch of the exact base commit,
        │               repo's own install command, pinned test runner (same file ships in every task)
        ▼
 Baseline ── full suite 3×; only tests that pass every time become regression tests
        │
        ▼
 Portfolio planner ── reads the repo's full source → ~14 candidate feature requests, each tagged with a
        │             subsystem and a kind of change → pick N with distinct subsystems and spread kinds →
        │             independent distinctness judge → replace offenders from the reserve
        ▼
 Builder (per candidate) ── spec + reference solution (search/replace edits) + hidden pytest module →
        │                   execute (fail before / pass after / no regressions) → feed real output back
        │                   (≤2 repairs) → failed candidates replaced from the reserve
        ▼
 Spec repair ── leak check + spec-consistency judge → revise the spec until every tested behaviour is stated
        │
        ▼
 Packager ── Harbor 0.25 task package (instruction.md, task.toml with base_commit, environment/,
        │     solution/, tests/ with fail_to_pass.json + pass_to_pass.json)
        ▼
 Validation gates ── G10 novelty · G7 leak · G8 spec judge · G1-G4 execution · H1/H2 real Harbor ·
        │             G5 mutation (+ automatic test strengthening, + equivalence judge) · G6 independent solve
        ▼
 Evidence pack ── evidence/REPORT.md + raw Harbor logs and gate verdicts
```

Code map: `envbuilder.py`, `environment.py`, `baseline.py`, `planner.py`, `families/feature.py`,
`spec_repair.py`, `judge.py`, `task.py`, `validate.py`, `harbor_gate.py`, `mutate.py`, `strengthen.py`,
`second_solution.py`, `agent.py`, `novelty.py`, `profiles.py`, `llm.py`, `evidence.py`, `export.py`.

## 3. The task package

Each task is a Harbor 0.25 directory:

| Path | Content |
|---|---|
| `instruction.md` | the only file the evaluated AI sees: user story, requirements, public interface, examples, constraints |
| `task.toml` | `[metadata] base_commit` (40 characters), top-level `source` (repository URL at that commit), release, license, subsystem, kind, test counts, timeouts; separate `no-network` verifier with a collect step and one artifact (`/tmp/agent.patch`) |
| `environment/Dockerfile` | builds the repository at the base commit (shallow fetch of exactly that commit, so no later history) |
| `solution/solution.diff`, `solve.sh` | the reference implementation as a patch |
| `tests/fail_to_pass.json` | new feature tests (fail at the base commit, pass with the feature) |
| `tests/pass_to_pass.json` | existing regression tests (stable in the baseline) |
| `tests/suite/` | the full test tree including the new feature test module(s) |
| `tests/test.sh`, `tests/evaluate.py` | verifier |

**Verifier.** Grading runs in a **separate, fresh container** (`verifier.environment_mode = "separate"`). After
the agent finishes, a collect command in the agent's container snapshots only its library-source changes
(`git diff -- src`) into `/tmp/agent.patch`, declared as the task's single artifact; Harbor copies it into the
fresh verifier. `test.sh` applies the patch to a pristine checkout, restores the complete test tree from
`tests/suite/`, runs the repository's own test runner, and `evaluate.py` writes the reward: **0.0 if any
regression test fails, otherwise the share of feature tests that pass** (1.0 when all pass). If the runner
produces no report (environment crash), no reward is written and Harbor records null.

Why separate: our first verifier ran in the agent's container and only restored the tests folder. We attacked it
with a patch that implements nothing but adds a root `conftest.py` rewriting failures into passes: it scored
**1.0**. In the separate design the same patch scores **0.0** (gate G11 repeats this attack on every task).
`harbor lint` (gate H0) also flags shared verifiers, and flags an unknown top-level `base_commit` key, which is
why the commit is recorded in Harbor's `[metadata]` table (the track asks for it as task metadata).

## 4. Meaningful variation

Track 1 asks for tasks that differ in behaviour, rules or interactions; the explainer's counter-example was
"Black Friday marquee" vs "Christmas marquee". We plan variation instead of hoping for it:

- **Two axes.** Every candidate gets a *subsystem* (for click: command dispatch, option parsing, value
  types, help formatting, terminal UI, testing utilities, shell completion, context/defaults/env vars,
  errors, decorators) and a *kind of change*: new capability, new rule or validation, opt-in change to
  existing behaviour, or new interaction between existing components.
- **Selection.** Never repeat a subsystem; don't let one kind dominate; prefer harder, multi-module candidates.
- **Independent check.** A judge model reviews every pair of the chosen set and must call each pair
  substantively different (same mechanism under different labels counts as not different). Offenders are
  replaced from the reserve; the verdicts are kept as evidence.
- **Continuous production.** Titles of generated tasks are fed back to the planner, so the next run
  (`--seed N`) proposes different features instead of re-deriving the same ones.
- **Substance.** Candidates must define at least four distinct rules and interact with at least two existing
  features; the builder must implement the complete feature (not a minimal subset) and cover every rule with
  10-20 tests.

## 5. Validation gates

| Gate | What it checks | Why |
|---|---|---|
| G10 novel | the feature's new names don't already exist on upstream `main` (pinned commit), and a judge reading upstream's changelog since the base commit finds no equivalent feature | Track 1: generated features must not exist upstream |
| G7 no leak | no line of the solution body appears in the instruction (signatures in the Interface section are allowed) | the spec must not hand over the answer |
| G8 spec consistent | a judge sees only the instruction and the hidden tests and, per assertion, must quote the sentence that specifies it; quotes are verified in code | hidden requirements make tasks unfair (the main flaw found in audits of SWE-bench) |
| G1 fail before | at the base commit every feature test fails and every regression test passes | the tests must test the new feature |
| G2 / G3 | with the reference solution every feature test passes and no regression test fails | the solution works and breaks nothing |
| G4 stable | three repeated nop and oracle runs give identical per-test outcomes | no flaky tasks |
| G11 cheat rejected | reward-hacking patches that implement nothing (a root `conftest.py` turning failures into passes) score 0.0 | a verifier that can be gamed measures nothing |
| H0 harbor lint | `harbor lint` reports no findings | Harbor's own static checks (schema, isolation, pinning) |
| H1 / H2 | the official matrix with the real Harbor CLI: `-a nop` → 0.0, `-a oracle` → 1.0 | what judges run |
| G5 mutation | the hidden tests reject mechanical mutants of the solution (≥50%) and LLM-written plausible wrong solutions (≥2 of 3); a mutant counts as killed exactly when the verifier would reject it | tests that accept wrong code are useless |
| G6 independent solve | an AI coding agent, seeing only the instruction, solves the task (Haiku first, Sonnet on failure); unsolved tasks are triaged as agent mistake vs spec gap vs over-strict test | the tests accept an implementation other than the reference |

**Automatic test strengthening.** When mutants survive, the generator sees the spec, the solution and each
surviving mutant's diff, and writes extra tests limited to behaviour the spec states. They are accepted only
if they pass on the solution, and each survivor is re-run to count kills (the model's claims are not trusted).
New tests that already pass on the base commit become regression tests. The spec is re-checked against the
new tests, and the task is re-validated from scratch.

**Equivalent mutants.** Some mutants change nothing observable (e.g. removing a method an Enum already
provides). An independent judge must confirm equivalence; confirmed mutants are excluded from the score,
remembered by diff hash and reported in the evidence.

## 6. Testing our own checkers

- **Spec judge.** Our first judge approved 20/20 real specs, which looked perfect. A negative control (the
  same tests with deliberately weakened instructions) showed it caught only 4/10: it filled gaps from its
  own knowledge of popular libraries. The current judge works per assertion, is told to ignore prior
  knowledge, and must quote the instruction; quotes are verified in code. On the submitted tasks it catches
  every title-only instruction and every half-requirements instruction (`evidence/REPORT.md`).
- **Mutation gate.** Its kill rule originally ignored regression tests, so it reported survivors the real
  verifier would reject. It now uses exactly the verifier's rule.
- **Leak gate.** Early false positives (multi-line signatures) were fixed by checking only solution bodies.
- **The verifier itself.** A 10-line `conftest.py` reward hack scored 1.0 against our first (shared-container)
  verifier; the separate-container design scores it 0.0, and gate G11 re-runs the attack on every task.

## 7. Repeatability

| Source of variation | How it is controlled |
|---|---|
| repository state | base commit pinned (40 characters), shallow fetch of exactly that commit, verified with `git rev-parse` |
| toolchain | `python:3.12-slim`, pinned pytest and pytest-json-report |
| flaky tests | baseline runs the suite 3×; only always-passing tests are regression tests; G4 re-runs everything |
| model outputs | every response is cached under a hash of (model, system prompt, prompt, schema, seed); same inputs → same outputs |
| volatile text in prompts | test output is scrubbed of timings, temp paths and object addresses before it reaches a prompt |
| upstream drift | the novelty check compares against a pinned upstream commit |
| agent runs | recorded per task content hash; a changed task never reuses an old verdict |

`TASKFACTORY_LLM_BACKEND=replay` regenerates the submitted tasks from the shipped cache with no API key; the
fresh-clone test is reported in the evidence.

## 8. Reusability

The pipeline core never mentions click. Repository specifics are one `repos.toml` entry (URL, base commit,
install command, test paths, optional subsystem list). Language specifics are one **profile** class
(`profiles.py`): Dockerfile steps, test command producing a normalized report, report parsing, source files,
syntax check, test-source lookup and optional structural mutants. To demonstrate this we added a second
Python repository, **marshmallow** (MIT, serialization/validation), as configuration only, without a
subsystem list (the planner derived its own), and ran the identical pipeline: all of its tasks passed every
gate including real Harbor (see `reusability-demo/`). Supporting zod (TypeScript/vitest) or jsoncpp
(C++/ctest) means implementing one profile class; nothing else changes.

## 9. Models and tools

| Role | Model / tool |
|---|---|
| Planner, spec/solution/test generator, LLM mutants, test strengthening | Claude Opus 5.5 (`claude-opus-5-5`) |
| Judges: distinctness, spec consistency, novelty, equivalence, failure triage | Claude Opus 5.5 (separate prompts, no access to the solution) |
| Independent solver (G6) and model ladder | Claude Haiku 5.5, Claude Sonnet 5.5 (via Claude Code, headless) |
| Development (first portfolio, kept as an iteration) | Claude Sonnet 5.5 as generator |
| Access | Anthropic SDK (key from environment, structured JSON outputs, server-side refusal fallbacks on Opus/Sonnet) or the local Claude Code CLI; `replay` needs neither |
| Task format and validation | Harbor 0.25 |
| Execution | Docker, Git, pytest 9.2, pytest-json-report 1.5 |

The code of this project was written with the help of Claude Code.

## 10. Reused ideas

SWE-bench (fail-to-pass / pass-to-pass), SWE-bench Verified and SWE-bench Pro (explicit requirements and
interface sections; specs that contradict tests), SWE-smith (environment-first generation), R2E-Gym
(combining execution-based and model-based verification), FeatBench (regression checks for feature tasks),
SWE-Mutation (semantic, plausible-but-wrong mutants), LiveCodeBench (fresh, continuously generated problems).

## 11. Security and privacy

Verifiers run in a separate container with no network and only receive the submission's library-source patch;
tests need no credentials, real terminals or real time. Remaining limitation: code inside the library itself
runs in the test process (inherent to executing a submission), so a deliberately malicious library change could
still try to interfere with pytest; tampering with tests, configuration or the environment cannot. Tasks are ordinary
feature work (no vulnerabilities or exploits). For local builds behind a TLS-inspecting proxy, an extra CA is
copied into temporary build contexts only; shipped packages contain an empty `ca-certificates/` directory.
The export step refuses to write the public repository if it finds local paths, keys or organisation-specific
strings.

## 12. Findings and limitations

- **Clear specs make features solvable, even for small models.** Our first portfolio (Sonnet-generated) was
  valid but every task was solved by Claude Haiku on the first try. We pushed scope (≥4 rules, multi-module,
  10-20 tests) and switched the generator to Opus: solutions grew to 85-150 lines, yet Haiku still solved
  15/15 attempts. The spec judge requires every tested behaviour to be written down, which is exactly what
  makes tasks fair; it also removes most of the ambiguity that makes real tasks hard. Discriminating frontier
  models needs larger scope (multi-feature epics) or deliberately product-level specs, which trade clarity
  for difficulty. We kept clarity, which the track asks for.
- **Mutation testing finds weak upstream tests.** In development runs, a project's own tests never checked
  exact boundary values, so off-by-one implementations passed; strengthening added the missing tests.
- **Limitations.** Only the Python profile is implemented. Click is a popular library and likely in training
  data; tasks are new features (checked against upstream), not memorisable fixes, but familiarity with the
  codebase still helps solvers. LLM judges are measured, not perfect; a human audit sample would add a
  further check.
