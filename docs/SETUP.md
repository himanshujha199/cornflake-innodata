# Setup guide (step by step)

This guide assumes no prior setup. It takes about 15 minutes, most of it downloads.

## 1. Install the tools

| Tool | Why | How |
|---|---|---|
| **Docker** | every task builds and runs in a container | [Docker Desktop](https://docs.docker.com/get-docker/) (macOS, Windows) or Docker Engine (Linux). Start it, then check: `docker run --rm hello-world` |
| **Git** | clones the target repository | [git-scm.com/downloads](https://git-scm.com/downloads); check: `git --version` |
| **uv** | installs Python and this project's dependencies | `curl -LsSf https://astral.sh/uv/install.sh \| sh` (or `brew install uv`); check: `uv --version` |

You do **not** need to install Python yourself: uv downloads a suitable version (3.12+) automatically.

**Windows:** use WSL2 (Ubuntu) with Docker Desktop's WSL integration enabled, and run every command inside the
WSL terminal.

**Linux:** if `docker run` says "permission denied", add yourself to the docker group
(`sudo usermod -aG docker $USER`, then log out and back in).

## 2. Get the code

```bash
git clone <this repository's URL> coding-task-factory
cd coding-task-factory
```

(Or download the ZIP from GitHub and unzip it, then `cd` into the folder.)

## 3. Install the project

```bash
uv sync
```

This creates a local `.venv/` with everything needed, including Harbor 0.25 and the Anthropic SDK. Run every command
with `uv run …` from the project folder; you never need to activate the environment.

## 4. Configure (optional for replay)

```bash
cp .env.example .env
```

Open `.env` in any editor. The only value most people set is:

```
ANTHROPIC_API_KEY=sk-ant-...
```

Without a key everything still works in **replay** mode (the shipped results, no model calls). Never upload or commit
your `.env`; it is listed in `.gitignore`.

## 5. Check the setup

```bash
uv run factory doctor          # add --ping to make one tiny live model call (needs a key)
```

| Line | Meaning |
|---|---|
| docker daemon | Docker is installed and running |
| harbor | Harbor 0.25 is available through uv |
| .env | your settings file was found |
| LLM backend | `anthropic` (your key), `claude-cli` (local Claude Code) or `replay` (no model access) |
| response cache | how many recorded responses are available for replays |
| independent solver | Claude Code is installed (optional; enables gate G6 and the model ladder for new tasks) |
| proxy CA | extra certificates for networks with a TLS-inspecting proxy (usually none) |

## 6. Run something

```bash
# Official Harbor checks on the submitted tasks (no key needed)
uv run factory harbor tasks/click/* --agent nop      # every reward 0.0
uv run factory harbor tasks/click/* --agent oracle   # every reward 1.0

# The full pipeline without model access: rebuilds the same tasks and re-runs every gate
TASKFACTORY_LLM_BACKEND=replay uv run factory run -n 5

# New tasks with your key (about 60-90 minutes, roughly $10-15)
uv run factory run --seed 1 -n 5
```

The first run clones click into `.cache/repos/` and builds the Docker image (1-2 minutes); later runs reuse both.
Results and logs go to `tasks/` and `runs/`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `docker daemon ... not reachable` | Start Docker Desktop (or `sudo systemctl start docker`) and wait until it says it is running |
| `permission denied` on `/var/run/docker.sock` (Linux) | `sudo usermod -aG docker $USER`, then log out and back in |
| Image build fails with SSL / certificate errors during `git fetch` or `pip install` | Your network inspects TLS traffic. Put its root CA as a `.crt` file in `docker/certs/` and re-run. It is only copied into temporary build folders, never into task packages |
| `harbor: command not found` | Use `uv run harbor …` (Harbor is installed inside the project's environment) |
| `replay backend: no cached response …` | A setting that changes prompts differs from the shipped run. Use the defaults (`TASKFACTORY_MODEL=opus`, `TASKFACTORY_JUDGE_MODEL=opus`), unset `TASKFACTORY_LLM_FRESH`, keep `-n 5` and seed 0 |
| `API authentication failed` | Check `ANTHROPIC_API_KEY` in `.env` (no quotes needed, no spaces), then `uv run factory doctor --ping` |
| `rate limited` | Lower parallelism: add `--workers 2` |
| `API rejected the request` mentioning `fallbacks` | Your gateway doesn't support server-side fallbacks: set `TASKFACTORY_FALLBACKS=off` in `.env` |
| Gate G6 shows "skipped" | Claude Code isn't installed and there is no recorded run for that task. Optional: `npm install -g @anthropic-ai/claude-code` |
| Disk space warnings | The Docker images use about 1-2 GB. `docker image prune` frees old ones |
| Slow first run on Apple Silicon or Intel Macs | Normal: images build natively; later runs reuse them |

Still stuck? Run `uv run factory doctor` and include its output when you ask for help.
