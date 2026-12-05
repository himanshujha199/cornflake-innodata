# Pipeline fixes and manual interventions

**Manual edits to task outputs: none.** Every task package is produced and validated by the pipeline.
When a check failed, we fixed the pipeline (or its checks) and regenerated, never the output. The list
below is every problem we found by reading pipeline output during development, and what we changed.

## Validity problems the gates caught (pipeline working as intended)

| What happened | Outcome |
|---|---|
| A starting state whose test results changed between runs (set ordering depends on the hash seed) | Rejected by the fail-before / stability gates |
| Upstream tests that never check exact boundary values (an off-by-one passes) | Caught by mutation testing; automatic test strengthening added boundary tests |
| Specs that did not state behaviour the hidden tests check (e.g. how errors are keyed) | Caught by the spec-consistency judge; spec revised automatically |
| Specs that copied a line of the reference solution | Caught by the leak gate; spec rewritten automatically |
| Two near-identical feature ideas in one portfolio | Replaced by the planner's distinctness step |

## Bugs in our own checks (found by inspecting their output)

| Problem | Fix |
|---|---|
| Leak gate flagged function signatures (multi-line parameter lists), which are meant to be shown | Leak check compares only solution body lines and ignores the Interface section |
| Spec judge v1 was too lenient: it accepted 20/20 real specs but caught only 4/10 deliberately weakened ones, because it filled gaps from its own knowledge of popular libraries | v2: per-assertion verdicts, "assume you have never seen this library", and every "supported" verdict must quote the instruction; quotes are verified in code. Re-measured with negative controls (see evidence) |
| Quote verification rejected genuine quotes that differed only in quote style, escaped backslashes, or were short examples like `[] -> ''` | Normalisation of quote styles/backslashes; minimum quote length 5 |
| Mutation gate counted a mutant as killed only when a feature test failed, but the verifier also rejects regressions | Kill rule now matches the verifier exactly (any feature or regression test failing, full suite per mutant) |
| Behaviourally equivalent mutants (e.g. removing a method an Enum already provides) can never be killed and unfairly failed good tests | An independent judge confirms equivalence; confirmed mutants are excluded from the score, remembered by diff hash and reported |
| Strengthening tests that already passed on the unmodified repo broke the fail-before rule | New tests are split by a start-state run: failing ones become feature tests, passing ones regression tests; the spec is re-checked for the new tests |
| A second strengthening pass reused the first pass's test file name, so its patch could not apply | Strengthening file names get a counter |

## Verifier integrity (found by red-teaming our own packages)

| Problem | Fix |
|---|---|
| The verifier ran in the agent's container and only restored the tests folder; a patch adding a root `conftest.py` that rewrites failures into passes scored **1.0** without implementing anything | Separate verifier container (`environment_mode = "separate"`); only the agent's library-source changes are handed over as a patch; the same attack now scores 0.0, and gate G11 repeats it on every task |
| `harbor lint` flagged a shared verifier and an unknown top-level `base_commit` key | Separate verifier; `base_commit` recorded in Harbor's `[metadata]` table (plus a top-level `source` URL); gate H0 runs `harbor lint` on every package |
| Gate H0 then caught an unpinned dependency (`simplejson`) in the reusability-demo repository's install command | Pinned to the exact version in the environment (`simplejson==4.3.0`) |

## Harness and packaging bugs

| Problem | Fix |
|---|---|
| A missing import in one new test file made pytest abort the whole run, so regression tests looked like failures | `--continue-on-collection-errors` everywhere tests run |
| `git apply` rejects an empty patch (feature tasks have no starting-state patch) | Empty patches are skipped |
| task.toml used `network_mode = "none"`, which Harbor 0.25 does not accept | `"no-network"` (verified against Harbor's own config model) |
| Stored artefact paths were absolute local paths | Paths are stored relative to the project root |
| Building behind a TLS-inspecting proxy needs an extra CA, which must never ship | Packages contain an empty `environment/ca-certificates/`; local builds use a temporary copy with the CA added |
| A replay on a second machine (x86_64 Linux, recorded on arm64 macOS) stopped at three repair steps. Their prompts contain real pytest output, which differed slightly, so the exact cache key missed | The shipped replay cache now keeps each prompt. In replay mode only, a miss uses the recorded response for the same step when its prompt is at least 90% identical and clearly the closest. Every such match is logged. Other misses still fail, and their prompts are saved under `runs/replay_misses/` |

## Scope changes

| Change | Reason |
|---|---|
| Dropped task families that start from a modified repository (re-implement a removed function, fix an injected bug, replay a past commit) | Track 1 rules: tasks must be features / behaviour changes, start from an unmodified real commit and not exist upstream. They are not part of this submission |
| v1 portfolio (generated with Claude Sonnet 5.5) was valid but every task was solved by the smallest model on the first try | Harder generation (≥4 interacting rules, interplay with ≥2 existing features, complete implementations, 10-20 tests) and Claude Opus 5.5 as generator; v1 kept under `runs/iterations/` |
