# Coding Task Factory

An automated pipeline that reads a software repository at a real commit and produces realistic
**feature-development tasks** for evaluating AI coding systems. Each task comes with a requirement document,
a reference solution, hidden tests and a Docker environment, in the [Harbor 0.25](https://docs.harborframework.com/tasks/overview)
format, and is **proven valid** before it ships: by Harbor's official checks and by 11 more of our own.

| | |
|---|---|
| Track | AI hackathon, Track 1 (Coding Task Factory) |
| Repository | [`pallets/click`](https://github.com/pallets/click) (Python, pytest) at release 8.5.1 |
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`, recorded in every `task.toml` as `[metadata] base_commit` |
| Submitted tasks | 5 feature tasks in [`tasks/click/`](tasks/click/), all passing 13 validation gates |
| Evidence | [`evidence/REPORT.md`](evidence/REPORT.md) (with raw Harbor logs) |
| Live demo | Web UI to browse the tasks and run live checks in replay mode: LIVE_DEMO_URL ([how it is deployed](docs/DEPLOY.md)) |
| Design | [`docs/TECHNICAL.md`](docs/TECHNICAL.md) · fix log: [`docs/FIXES.md`](docs/FIXES.md) · setup help: [`docs/SETUP.md`](docs/SETUP.md) |

## Results at a glance

- **5 substantively different features** on click (5 different subsystems, 4 kinds of change, an independent
  judge rated all 10 pairs distinct): a `config_option` decorator that loads a config file, declarative
  `conflicts_with` / `requires` between options, interactive-terminal simulation in `CliRunner`, strict
  `default_map` validation, and a unique-value `Choice` with shell completion. 85-149 solution lines and 14-17
  hidden feature tests each.
- **Official Harbor matrix**: `nop` → reward 0.0 and `oracle` → reward 1.0 on every task; `harbor lint` clean.
- **Red-teamed verifier**: a patch that implements nothing but adds a `conftest.py` turning failures into passes
  scores 0.0 (it scored 1.0 against our first design, see [`docs/FIXES.md`](docs/FIXES.md)).
- **Mutation testing**: hidden tests caught 64-100% of mechanical mutants and 14 of 15 plausible wrong solutions.
- **Exact reproducibility**: a fresh clone regenerates all task packages byte-for-byte with **no API key**.
- **Reusable**: the same pipeline produced valid tasks for a second repository by configuration only
  ([`reusability-demo/`](reusability-demo/)).

## Web UI

The same checks are available in a browser. Run `./webui/start.sh` and open http://127.0.0.1:8501. It shows the 13 checks for every task, lets you read each task package, and runs the real Harbor, grading and cheat checks live in replay mode, so no API key is needed. [`docs/DEPLOY.md`](docs/DEPLOY.md) explains how to make it public.

---

## Quick start (no API key needed, about 10 minutes)

**1. Install** (once): [Docker Desktop](https://docs.docker.com/get-docker/) (start it), [Git](https://git-scm.com/downloads),
and [uv](https://docs.astral.sh/uv/getting-started/installation/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`).
uv downloads the right Python automatically. On Windows, use WSL2. Step-by-step help: [`docs/SETUP.md`](docs/SETUP.md).

**2. Get the code and install dependencies**

```bash
git clone <this repository's URL> coding-task-factory
cd coding-task-factory
uv sync
```

**3. Check your machine**

```bash
uv run factory doctor
```

Every line should be ✅, apart from optional items marked ⚠️ (for example, no API key yet).

**4. Run the official Harbor checks on the submitted tasks** (about 30 seconds per task; the first run also builds
the Docker image, which takes 1-2 minutes)

```bash
uv run factory harbor tasks/click/* --agent nop      # untouched repository: every reward 0.0
uv run factory harbor tasks/click/* --agent oracle   # reference solution:   every reward 1.0
```

You can also use Harbor directly on any package: `uv run harbor run -p tasks/click/<task> -a oracle -k 1 -o out --no-delete -y`.

**5. (Optional) Reproduce the whole pipeline without any model access**

```bash
TASKFACTORY_LLM_BACKEND=replay uv run factory run -n 5          # about 45-60 minutes, every gate
TASKFACTORY_LLM_BACKEND=replay uv run factory run -n 5 --fast   # about 15 minutes, skips mutation + AI solve
uv run factory summary
```

This rebuilds the same 5 task packages from the shipped responses in `replay_cache/` and re-runs all validation. On a different machine a few repair steps can see slightly different test output. Replay then uses the recorded response for the same step and says so in the log ("by nearest recorded match").

---

## Use your own Claude API key (generate new tasks)

```bash
cp .env.example .env          # then open .env and set ANTHROPIC_API_KEY=...
uv run factory doctor --ping  # makes one tiny API call to confirm the key works
uv run factory run --seed 1 -n 5
```

`--seed 1` plans a new portfolio; titles generated before are passed to the planner, so each run produces
new features. A 5-task run takes about 60-90 minutes and costs roughly $10-15 in model usage (Claude Opus 5.5
for generation and judging). All settings, with explanations, are in [`.env.example`](.env.example).

**Optional: Claude Code** (`npm install -g @anthropic-ai/claude-code`) enables the independent-solve gate (G6)
and the model ladder for new tasks. It reads the same `ANTHROPIC_API_KEY`. Without it, G6 uses the recorded runs
shipped for the submitted tasks, or is skipped.

---

## Try solving a task yourself

```bash
uv run factory workspace tasks/click/click-feat-unique-value-choice-for-repeat-35e907
```

This creates `workspace/<task>/` with the repository exactly as the task starts, the instruction as `TASK.md`, and
`./run_tests.sh` (runs pytest in the sandbox). The hidden tests are not included. Implement the feature in any
editor or with any AI assistant, then:

```bash
uv run factory grade tasks/click/click-feat-unique-value-choice-for-repeat-35e907
```

You get the reward (0.0 on any regression, otherwise the share of feature tests passing) and PASS/FAIL for every
hidden test. Delete the workspace folder to start over.

---

## Commands

| Command | What it does |
|---|---|
| `factory doctor [--ping]` | checks Docker, Git, Harbor, `.env`, model access, optional Claude Code |
| `factory run [repo] -n 5 [--seed N] [--fast]` | end to end: environment, baseline, plan, build, validate, summary |
| `factory summary` | gate results for every task |
| `factory harbor <tasks…> --agent nop\|oracle` | the official Harbor validation matrix |
| `factory harbor <task> --agent claude-code --model anthropic/claude-haiku-5-5` | run an AI agent through Harbor |
| `factory validate <task>` | re-run all gates on a task |
| `factory workspace <task>` / `factory grade <task>` | solve a task yourself and get scored |
| `factory ladder <tasks…> --models haiku,sonnet,opus -k 3` | solve rates per model (needs Claude Code) |
| `factory evidence` | rebuild `evidence/REPORT.md` |
| `factory list` | configured repositories |

Run them as `uv run factory …` from the project folder.

## How it works

1. **Environment**: one self-contained Dockerfile per repository commit (shallow fetch of exactly the base commit,
   the repository's own install command, pinned test tools). The same file ships in every task package.
2. **Baseline**: the full test suite runs three times; only tests that pass every time become regression tests.
3. **Planning**: a model reads the repository's source and proposes ~14 feature requests tagged by subsystem and kind
   of change; five are chosen to never share a subsystem, and an independent judge confirms they are distinct.
4. **Building**: for each feature the model writes the spec, a reference solution and hidden tests; they are executed
   immediately and real test output is fed back until the tests fail without the feature and pass with it.
5. **Validation**: 13 gates, all of which must pass:

| Gate | Check |
|---|---|
| G10 novel | the feature does not already exist upstream (pinned upstream commit) |
| G7 no leak | the instruction contains no line of the solution's code |
| G8 spec consistent | an independent judge finds every tested behaviour stated in the instruction |
| G1 / G2 / G3 | feature tests fail before and pass after; no regression test breaks |
| G4 stable | repeated runs give identical results |
| G11 cheat rejected | a reward-hacking patch that implements nothing scores 0.0 |
| H0 / H1 / H2 | real Harbor: `lint` clean, `nop` → 0.0, `oracle` → 1.0 |
| G5 mutation | hidden tests reject deliberately broken solutions (weak tests are strengthened automatically) |
| G6 independent solve | an AI agent solves the task from the instruction alone |

### Task package (Harbor format)

```
instruction.md                    the only file the evaluated AI sees
task.toml                         metadata: [metadata] base_commit, repository, license, timeouts; separate verifier
environment/Dockerfile            builds the repository at the base commit
solution/solution.diff, solve.sh  reference implementation
tests/fail_to_pass.json           new feature tests     tests/pass_to_pass.json   existing regression tests
tests/test.sh, tests/evaluate.py  verifier              tests/suite/              test tree incl. the new feature tests
```

**Reward**: 0.0 if any regression test fails, otherwise the share of feature tests that pass (1.0 = all). Grading runs
in a separate, fresh container that only receives the submission's library-source changes.

## Adding a repository

Add an entry to [`repos.toml`](repos.toml) (URL, base commit, install command, test paths), then
`uv run factory run <name> -n 5`. Python/pytest repositories need nothing else (see `reusability-demo/`). Another
language needs one profile class in `src/taskfactory/profiles.py`. Details: [`docs/TECHNICAL.md`](docs/TECHNICAL.md) §8.

## Models and tools

| Use | Default |
|---|---|
| Planner, spec/solution/test generator, mutants, test strengthening | Claude Opus 5.5 (`claude-opus-5-5`) |
| Judges (distinctness, spec consistency, novelty, equivalent mutants, failure triage) | Claude Opus 5.5 |
| Independent solver and model ladder | Claude Haiku 5.5, then Claude Sonnet 5.5, via Claude Code |
| Access | Anthropic Python SDK with your API key, or a local Claude Code CLI, or replay (no access) |
| Task format and validation | Harbor 0.25 · Docker · Git · pytest 9.2 · pytest-json-report 1.5 |

This project's code was written with the help of Claude Code.

## Repository layout

```
src/taskfactory/       the pipeline (entry point: `factory`)
tasks/click/           the 5 submitted task packages
evidence/              validation evidence: REPORT.md, Harbor job output, gate verdicts
docs/                  TECHNICAL.md (design) · FIXES.md (fix log) · SETUP.md (setup and troubleshooting)
reusability-demo/      the same pipeline on a second repository (marshmallow), configuration only
replay_cache/          recorded model responses: replays need no API key
runs/agents/           recorded agent runs used by the independent-solve gate during replays
repos.toml             repositories and base commits
.env.example           all settings, documented (copy to .env)
THIRD_PARTY_LICENSES/  licenses of the repositories whose tests are included in task packages
```

## Licenses

The factory's own code is released under the MIT License ([`LICENSE`](LICENSE)). Task packages include tests from click (BSD-3-Clause) and marshmallow (MIT); their licenses are in
[`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES/).
