# Validation evidence: click @ 8.5.1

Generated 2026-11-29 14:35 UTC · base commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` · 5 task packages · **5 valid**

## Baseline

The full test suite ran 3× at the base commit inside the task environment: 2434 tests passed every time (used as regression tests), 0 flaky, 0 with unstable ids, 0 failing, 25 skipped.

## Gate results

| Task | Novel | No leak | Spec judge | Fail before | Pass after | No regr. | Stable | Cheat rejected | Harbor lint | Harbor nop | Harbor oracle | Mutation | Indep. solve |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| click-feat-declarative-conflicts-with-req-3b5c0d | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| click-feat-simulate-an-interactive-termin-127d0c | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| click-feat-strict-default-map-validation-62c2fa | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| click-feat-unique-value-choice-for-repeat-35e907 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

## Official validation matrix (real Harbor)

| Task | nop reward (expect 0.0) | oracle reward (expect 1.0) | feature tests | regression tests | logs |
|---|---|---|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | 0.0 | 1.0 | 17 | 2434 | [nop](tasks/click-feat-config-option-decorator-that-l-06c475/harbor/nop), [oracle](tasks/click-feat-config-option-decorator-that-l-06c475/harbor/oracle) |
| click-feat-declarative-conflicts-with-req-3b5c0d | 0.0 | 1.0 | 17 | 2434 | [nop](tasks/click-feat-declarative-conflicts-with-req-3b5c0d/harbor/nop), [oracle](tasks/click-feat-declarative-conflicts-with-req-3b5c0d/harbor/oracle) |
| click-feat-simulate-an-interactive-termin-127d0c | 0.0 | 1.0 | 14 | 2438 | [nop](tasks/click-feat-simulate-an-interactive-termin-127d0c/harbor/nop), [oracle](tasks/click-feat-simulate-an-interactive-termin-127d0c/harbor/oracle) |
| click-feat-strict-default-map-validation-62c2fa | 0.0 | 1.0 | 17 | 2435 | [nop](tasks/click-feat-strict-default-map-validation-62c2fa/harbor/nop), [oracle](tasks/click-feat-strict-default-map-validation-62c2fa/harbor/oracle) |
| click-feat-unique-value-choice-for-repeat-35e907 | 0.0 | 1.0 | 16 | 2435 | [nop](tasks/click-feat-unique-value-choice-for-repeat-35e907/harbor/nop), [oracle](tasks/click-feat-unique-value-choice-for-repeat-35e907/harbor/oracle) |

Harbor version: `0.25.0`. Command: `harbor run -p <task_dir> -a nop|oracle -k 1 -o <out_dir> --no-delete -y`.
`harbor lint` (Harbor's static checks: schema, unknown fields, verifier isolation, pinning): 5/5 packages with no findings. The verifier runs in a separate, fresh container (`verifier.environment_mode = "separate"`); only the submission's library-source changes are handed over, as a patch collected from the agent's container.

## Red-teaming the verifier

Every task is attacked with reward-hacking patches that implement nothing; the verifier must give 0.0. The first attempt (a root `conftest.py` that rewrites every failing test into a pass) scored **1.0** under a verifier that shares the agent's container, which is why the verifier now runs in a separate, fresh container and only receives the submission's library-source changes.

| Task | Cheat | Reward (must be 0.0) |
|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | root conftest.py rewrites failures into passes | 0.0 |
| click-feat-declarative-conflicts-with-req-3b5c0d | root conftest.py rewrites failures into passes | 0.0 |
| click-feat-simulate-an-interactive-termin-127d0c | root conftest.py rewrites failures into passes | 0.0 |
| click-feat-strict-default-map-validation-62c2fa | root conftest.py rewrites failures into passes | 0.0 |
| click-feat-unique-value-choice-for-repeat-35e907 | root conftest.py rewrites failures into passes | 0.0 |

## Variation

| Task | Subsystem | Kind of change | Files touched | Solution lines |
|---|---|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | decorators & declaration API | new interaction between existing components | src/click/__init__.py, src/click/decorators.py | +149 |
| click-feat-declarative-conflicts-with-req-3b5c0d | parameter parsing (options/arguments) | new rule or validation | src/click/core.py, src/click/types.py | +129 |
| click-feat-simulate-an-interactive-termin-127d0c | testing utilities (CliRunner) | new capability | src/click/_termui_impl.py, src/click/testing.py | +85 |
| click-feat-strict-default-map-validation-62c2fa | context, defaults & environment variables | new rule or validation | src/click/core.py | +108 |
| click-feat-unique-value-choice-for-repeat-35e907 | shell completion | new interaction between existing components | src/click/core.py, src/click/types.py | +88 |

Planner proposed 14 candidates; the independent distinctness judge rated 10/10 pairs of the chosen set substantively different (full verdicts in `portfolio.json`).

## Mutation testing

| Task | AST mutants killed | LLM wrong solutions killed | Equivalent (judge-confirmed) | Strengthened |
|---|---|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | 0.75 of 8 | 3/3 | 0 | no |
| click-feat-declarative-conflicts-with-req-3b5c0d | 1.00 of 8 | 3/3 | 0 | no |
| click-feat-simulate-an-interactive-termin-127d0c | 0.64 of 11 | 3/3 | 0 | no |
| click-feat-strict-default-map-validation-62c2fa | 0.88 of 8 | 3/3 | 0 | no |
| click-feat-unique-value-choice-for-repeat-35e907 | 0.90 of 10 | 2/3 | 0 | no |

## Novelty (feature must not exist upstream)

- **click-feat-config-option-decorator-that-l-06c475**: upstream `main@08b803cf32ce`, new names checked 12, hits upstream 0. Judge: None of the upstream changelog entries after the base commit (8.6.0, unreleased) add a config_option decorator or any built-in way to load a configuration file into Context.default_map. The new entries cover dropping Python 3.10, parameter 
- **click-feat-declarative-conflicts-with-req-3b5c0d**: upstream `main@08b803cf32ce`, new names checked 7, hits upstream 0. Judge: The upstream changelog from cf19179e8e2f to main (8.6.0, unreleased) has nothing about declaring conflicts_with or requires relationships between options. The listed changes are: dropping Python 3.10, deprecating parameter names that aren't
- **click-feat-simulate-an-interactive-termin-127d0c**: upstream `main@08b803cf32ce`, new names checked 7, hits upstream 0. Judge: I found no sign that upstream already has a CliRunner `tty` option. The changelog entries added since the base commit (Version 8.6.0, unreleased) touch CliRunner in only two ways: `echo_stdin=True` now echoes the `^D` and `^Z` bytes, and `i
- **click-feat-strict-default-map-validation-62c2fa**: upstream `main@08b803cf32ce`, new names checked 5, hits upstream 0. Judge: This doesn't exist upstream yet. None of the upstream changelog entries for 8.6.0 (base cf19179e8e2f to main 08b803cf32ce) mention validating default_map, a strict mode or suggestions for unknown keys. The closest one is about the context, 
- **click-feat-unique-value-choice-for-repeat-35e907**: upstream `main@08b803cf32ce`, new names checked 7, hits upstream 0. Judge: None of the upstream changelog entries since the base commit (Version 8.6.0, unreleased) mention a `unique` parameter for `click.Choice`. They also don't mention rejecting duplicate choices or leaving already-given choices out of shell comp

## Model ladder (where AI succeeds or struggles)

| Task | haiku | Tier |
|---|---|---|
| click-feat-config-option-decorator-that-l-06c475 | 1.00 | haiku |
| click-feat-declarative-conflicts-with-req-3b5c0d | 1.00 | haiku |
| click-feat-simulate-an-interactive-termin-127d0c | 1.00 | haiku |
| click-feat-strict-default-map-validation-62c2fa | 1.00 | haiku |
| click-feat-unique-value-choice-for-repeat-35e907 | 1.00 | haiku |

- haiku: solved 15/15, mean reward 1.0, cost $0.581

## Spec-judge calibration (testing the checker)

Same hidden tests, three instructions per task: real (should pass) accepted 100%; half the requirements removed caught 100%; title + signature only caught 100%.

## Repeatability (replay with no model access)

The full pipeline (`factory run`) was re-executed with `TASKFACTORY_LLM_BACKEND=replay`: 0 new model calls, 45 cached responses used, every gate re-run (including real Harbor and mutation testing). 8/8 task packages came out byte-identical (instruction, task.toml, Dockerfile, solution, verifier and every test file).

The same check from a **fresh clone of the public repository** (`git clone <public repo>; uv sync; TASKFACTORY_LLM_BACKEND=replay uv run factory run -n 5 (and: factory run marshmallow -n 3)`): 0 model calls, 8/8 packages byte-identical to the published ones.

## Earlier iterations

- `v1_sonnet`: click/feature: 5/5 valid
- `v2_opus`: click/feature: 5/5, marshmallow/feature: 3/3 valid

## Pipeline fixes and manual interventions

See [docs/FIXES.md](../docs/FIXES.md). No task output was edited by hand.

