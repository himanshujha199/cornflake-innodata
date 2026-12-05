"""LLM access for the factory, with three interchangeable backends and an exact-replay cache.

Backends (TASKFACTORY_LLM_BACKEND, default "auto"):
  anthropic   Claude API via the official `anthropic` SDK. Credentials come from the environment
              (ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN, optional ANTHROPIC_BASE_URL).
  claude-cli  the local Claude Code CLI, headless and isolated (used for development on this laptop).
  replay      no model access at all: every request must be answered from the cache.
  auto        anthropic if an API credential is set, else claude-cli if `claude` is on PATH, else replay.

Model aliases (TASKFACTORY_MODEL for the generator, TASKFACTORY_JUDGE_MODEL for judges):
  opus -> claude-opus-5-5, sonnet -> claude-sonnet-5-5, haiku -> claude-haiku-5-5 (full IDs pass through).

Every response is cached on disk under a hash of (model alias, system, prompt, schema, salt). The key
does not depend on the backend, so a run generated with one backend replays byte-for-byte with any
other, including `replay` with no API key. TASKFACTORY_LLM_FRESH=1 bypasses the cache.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .config import CACHE, ROOT

LLM_CACHE = CACHE / "llm"
REPLAY_CACHE = ROOT / "replay_cache"   # shipped, read-only: responses needed to replay the submitted run
DEFAULT_MODEL = os.environ.get("TASKFACTORY_MODEL", "opus")
MODEL_IDS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}
# $ per million tokens (input, output, cache read) for the spend estimate on the API backend.
PRICES = {"claude-opus-5-5": (4.0, 20.0, 0.20), "claude-sonnet-5-5": (2.0, 10.0, 0.10),
          "claude-haiku-5-5": (0.10, 0.50, 0.01)}
EFFORT = os.environ.get("TASKFACTORY_EFFORT", "high")
# Server-side refusal fallbacks (first-party API only). "off" for gateways that reject the parameter.
FALLBACKS = os.environ.get("TASKFACTORY_FALLBACKS", "default")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_UNSUPPORTED_KEYWORDS = ("minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum",
                         "multipleOf", "uniqueItems")

_NEUTRAL_CWD = Path(tempfile.gettempdir()) / "taskfactory-llm"
_lock = threading.Lock()
_spend = {"usd": 0.0, "calls": 0, "cached": 0, "near": 0}
_client = None


class LLMError(RuntimeError):
    pass


def spend() -> dict:
    return dict(_spend)


def _trace(key: str) -> None:
    """TASKFACTORY_LLM_TRACE=<file>: append every request key (used to export a minimal replay cache)."""
    f = os.environ.get("TASKFACTORY_LLM_TRACE")
    if f:
        with _lock, open(f, "a") as fh:
            fh.write(key + "\n")


def backend() -> str:
    b = os.environ.get("TASKFACTORY_LLM_BACKEND", "auto")
    if b != "auto":
        return b
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "anthropic"
    return "claude-cli" if shutil.which("claude") else "replay"


def model_id(alias: str) -> str:
    return MODEL_IDS.get(alias, alias)


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:24]


def complete(
    prompt: str,
    system: str,
    schema: dict | None = None,
    model: str = DEFAULT_MODEL,
    salt: str = "",
    timeout: float = 900,
) -> dict | str:
    """Return structured output (dict) if `schema` is given, else text."""
    schema_s = json.dumps(schema, sort_keys=True) if schema else ""
    key = _key(model, system, prompt, schema_s, salt)
    path = LLM_CACHE / f"{key}.json"
    _trace(key)
    if not os.environ.get("TASKFACTORY_LLM_FRESH"):
        for f in (path, REPLAY_CACHE / f"{key}.json"):
            if f.exists():
                with _lock:
                    _spend["cached"] += 1
                return json.loads(f.read_text())["output"]

    which = backend()
    if which == "replay":
        near, why = _nearest_recorded(model, system, prompt, schema_s, salt)
        if near is not None:
            ratio, output = near
            print(f"  replay: no exact match for {salt or model}; using the recorded response for the same step "
                  f"({ratio:.1%} of the request is identical)", flush=True)
            with _lock:
                _spend["cached"] += 1
                _spend["near"] += 1
            return output
        _save_miss(key, model, salt, prompt)
        raise LLMError(f"replay backend: no cached response for request {key} (model={model}, salt={salt!r}, "
                       f"{why})")
    if which == "anthropic":
        output, cost, used = _call_anthropic(prompt, system, schema, model, timeout)
    elif which == "claude-cli":
        output, cost, used = _call_claude_cli(prompt, system, schema, schema_s, model, timeout)
    else:
        raise LLMError(f"unknown TASKFACTORY_LLM_BACKEND={which!r}")
    if schema:
        _check_constraints(output, schema)

    LLM_CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "model": model, "system": system, "prompt": prompt, "schema": schema, "salt": salt,
        "output": output, "cost_usd": cost, "models_used": used, "backend": which,
    }, indent=2))
    with _lock:
        _spend["usd"] += float(cost or 0)
        _spend["calls"] += 1
    return output


# ---------------------------------------------------------------- replay: nearest recorded response
#
# A repair prompt contains real pytest output. That output can differ slightly between machines (another
# CPU architecture, a newer patch release of the Docker base image), which changes the exact cache key even
# though the step and almost all of the prompt are the same. In replay mode only, a miss therefore falls back
# to the recorded response for the same step (same model, salt, schema and system prompt) when its prompt is
# at least REPLAY_MATCH_MIN identical and clearly the closest one. Anything else still fails closed.

REPLAY_MATCH_MIN = 0.90
REPLAY_MISSES = ROOT / "runs" / "replay_misses"
_step_index: dict[tuple[str, str], list[Path]] | None = None


def _index_steps() -> dict[tuple[str, str], list[Path]]:
    global _step_index
    if _step_index is None:
        idx: dict[tuple[str, str], list[Path]] = {}
        seen: set[str] = set()
        for d in (REPLAY_CACHE, LLM_CACHE):
            for f in sorted(d.glob("*.json")) if d.exists() else []:
                if f.name in seen:
                    continue
                try:
                    e = json.loads(f.read_text())
                except (OSError, ValueError):
                    continue
                if "prompt" in e:
                    seen.add(f.name)
                    idx.setdefault((e.get("model", ""), e.get("salt", "")), []).append(f)
        _step_index = idx
    return _step_index


def _nearest_recorded(model: str, system: str, prompt: str, schema_s: str, salt: str):
    """((similarity, output) or None, reason) for the closest recorded response for this exact step."""
    want = prompt.splitlines()
    scored = []
    for f in _index_steps().get((model, salt), []):
        e = json.loads(f.read_text())
        if e.get("system", system) != system:
            continue
        if (json.dumps(e["schema"], sort_keys=True) if e.get("schema") else "") != schema_s:
            continue
        ratio = difflib.SequenceMatcher(None, want, e["prompt"].splitlines(), autojunk=False).ratio()
        scored.append((ratio, e["output"]))
    scored.sort(key=lambda t: -t[0])
    if not scored:
        return None, "no recorded prompt for this step"
    if scored[0][0] < REPLAY_MATCH_MIN:
        return None, f"closest recording is {scored[0][0]:.1%} identical, needs {REPLAY_MATCH_MIN:.0%}"
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.02:
        return None, "two recordings are about equally close"   # refuse to guess
    return scored[0], "matched"


def _save_miss(key: str, model: str, salt: str, prompt: str) -> None:
    """Keep the prompt of a replay miss so the difference to the recording can be inspected."""
    try:
        REPLAY_MISSES.mkdir(parents=True, exist_ok=True)
        (REPLAY_MISSES / f"{key}.txt").write_text(f"model: {model}\nsalt: {salt}\n\n{prompt}")
    except OSError:
        pass


# ---------------------------------------------------------------- anthropic (official SDK)

def _api_schema(schema: dict) -> dict:
    """Structured outputs need additionalProperties:false on every object and don't support
    numeric/length/array-size constraints; strip those here (they're checked client-side)."""
    s = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            for k in _UNSUPPORTED_KEYWORDS:
                node.pop(k, None)
            if node.get("type") == "object":
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(s)
    return s


def _check_constraints(value, schema: dict, where: str = "$") -> None:
    """Client-side check of the array-size constraints the API doesn't enforce."""
    if isinstance(value, dict) and schema.get("type") == "object":
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                _check_constraints(value[k], sub, f"{where}.{k}")
    elif isinstance(value, list) and schema.get("type") == "array":
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise LLMError(f"{where}: {len(value)} items < minItems {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            del value[schema["maxItems"]:]  # trimming extra items is safe; too few is an error
        for i, item in enumerate(value):
            _check_constraints(item, schema.get("items", {}), f"{where}[{i}]")


def _get_client():
    global _client
    with _lock:
        if _client is None:
            import anthropic  # credentials and ANTHROPIC_BASE_URL are read from the environment
            _client = anthropic.Anthropic(max_retries=4)
        return _client


def _call_anthropic(prompt: str, system: str, schema: dict | None, model: str, timeout: float):
    import anthropic

    mid = model_id(model)
    params = {
        "model": mid,
        "max_tokens": 64000,
        "system": system,
        "messages": [{"role": "user", "content": prompt}],
        "output_config": {"effort": EFFORT},
    }
    if schema:
        params["output_config"]["format"] = {"type": "json_schema", "schema": _api_schema(schema)}
    use_fallback = FALLBACKS != "off" and not mid.startswith("claude-haiku")  # Haiku has no server-side fallback
    client = _get_client().with_options(timeout=timeout)
    try:
        if use_fallback:
            with client.beta.messages.stream(**params, betas=[FALLBACK_BETA], fallbacks=FALLBACKS) as stream:
                msg = stream.get_final_message()
        else:
            with client.messages.stream(**params) as stream:
                msg = stream.get_final_message()
    except anthropic.BadRequestError as e:
        raise LLMError(f"API rejected the request ({mid}): {e.message}") from e
    except anthropic.AuthenticationError as e:
        raise LLMError("API authentication failed: set ANTHROPIC_API_KEY (or use TASKFACTORY_LLM_BACKEND=replay)") from e
    except anthropic.RateLimitError as e:
        raise LLMError(f"rate limited after retries ({mid})") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"API error {e.status_code} ({mid}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError(f"cannot reach the API ({mid}): {e}") from e

    if msg.stop_reason == "refusal":
        cat = getattr(getattr(msg, "stop_details", None), "category", None)
        raise LLMError(f"model refused the request (category={cat})")
    if msg.stop_reason == "max_tokens":
        raise LLMError("response truncated at max_tokens")
    text = "".join(b.text for b in msg.content if b.type == "text")
    if schema:
        try:
            output = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"structured output was not valid JSON: {text[:300]}") from e
    else:
        output = text
    u = msg.usage
    pin, pout, pcache = PRICES.get(msg.model, PRICES.get(mid, (0, 0, 0)))
    cost = ((u.input_tokens + (u.cache_creation_input_tokens or 0)) * pin
            + u.output_tokens * pout + (u.cache_read_input_tokens or 0) * pcache) / 1e6
    return output, round(cost, 6), [msg.model]


# ---------------------------------------------------------------- claude-cli (local development)

def _call_claude_cli(prompt: str, system: str, schema: dict | None, schema_s: str, model: str, timeout: float):
    from .claude_cli import base_cmd
    cmd = base_cmd(model) + ["--tools", "", "--system-prompt", system]
    if schema:
        cmd += ["--json-schema", schema_s]
    _NEUTRAL_CWD.mkdir(exist_ok=True)
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=_NEUTRAL_CWD)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        raise LLMError(f"bad CLI output (rc={proc.returncode}): {proc.stdout[-500:]} {proc.stderr[-500:]}") from e
    if data.get("is_error") or proc.returncode != 0:
        raise LLMError(f"LLM error: {str(data.get('result'))[:500]}")
    output = data.get("structured_output") if schema else data.get("result")
    if schema and output is None:
        try:
            output = json.loads(data.get("result") or "")
        except json.JSONDecodeError as e:
            raise LLMError(f"no structured output: {str(data.get('result'))[:300]}") from e
    return output, data.get("total_cost_usd"), list((data.get("modelUsage") or {}).keys())


# ---------------------------------------------------------------- prompt hygiene for exact replays

_VOLATILE = [
    (re.compile(r"\bin \d+(?:\.\d+)?s\b"), "in <t>s"),                       # pytest durations
    (re.compile(r"\(\d+:\d\d:\d\d\)"), "(<t>)"),                              # long-run durations
    (re.compile(r"0x[0-9a-fA-F]{6,}"), "0x<addr>"),                            # object addresses
    (re.compile(r"/tmp/pytest-of-[^/\s]+/pytest-\d+"), "/tmp/pytest-<n>"),     # pytest tmp_path roots
    (re.compile(r"/(?:private/)?(?:var/folders|tmp)/[^\s'\"]*"), "<tmp>"),    # other temp paths
    (re.compile(r"\b\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?\b"), "<datetime>"),
]


def scrub(text: str) -> str:
    """Remove run-to-run noise (timings, temp paths, addresses) from tool output before it goes into
    a prompt, so the same situation always yields the same prompt and the cache replays exactly."""
    for pat, repl in _VOLATILE:
        text = pat.sub(repl, text)
    return text
