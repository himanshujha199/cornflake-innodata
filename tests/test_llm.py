import json
from types import SimpleNamespace

import pytest

from taskfactory import llm

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "minLength": 3},
        "items": {"type": "array", "minItems": 2, "maxItems": 3,
                  "items": {"type": "object", "properties": {"x": {"type": "integer", "minimum": 0}},
                            "required": ["x"]}},
    },
    "required": ["title", "items"],
}


def test_api_schema_strips_unsupported_and_closes_objects():
    s = llm._api_schema(SCHEMA)
    assert s["additionalProperties"] is False
    assert s["properties"]["items"]["items"]["additionalProperties"] is False
    blob = json.dumps(s)
    for kw in ("minItems", "maxItems", "minLength", "minimum"):
        assert kw not in blob
    assert "minItems" in json.dumps(SCHEMA)  # original untouched


def test_check_constraints_client_side():
    ok = {"title": "abc", "items": [{"x": 1}, {"x": 2}, {"x": 3}, {"x": 4}]}
    llm._check_constraints(ok, SCHEMA)
    assert len(ok["items"]) == 3  # extra items trimmed to maxItems
    with pytest.raises(llm.LLMError, match="minItems"):
        llm._check_constraints({"title": "abc", "items": [{"x": 1}]}, SCHEMA)


def test_backend_selection(monkeypatch):
    monkeypatch.delenv("TASKFACTORY_LLM_BACKEND", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert llm.backend() == "anthropic"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setattr(llm.shutil, "which", lambda _: None)
    assert llm.backend() == "replay"
    monkeypatch.setenv("TASKFACTORY_LLM_BACKEND", "claude-cli")
    assert llm.backend() == "claude-cli"
    assert llm.model_id("opus") == "claude-opus-5-5" and llm.model_id("claude-x") == "claude-x"


def test_replay_uses_cache_and_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "LLM_CACHE", tmp_path)
    monkeypatch.setenv("TASKFACTORY_LLM_BACKEND", "replay")
    monkeypatch.delenv("TASKFACTORY_LLM_FRESH", raising=False)
    with pytest.raises(llm.LLMError, match="replay backend"):
        llm.complete("p", "s", model="sonnet")
    key = llm._key("sonnet", "s", "p", "", "")
    (tmp_path / f"{key}.json").write_text(json.dumps({"output": "cached answer"}))
    assert llm.complete("p", "s", model="sonnet") == "cached answer"


class _FakeStream:
    def __init__(self, msg, seen, kwargs):
        self.msg, self.seen, self.kwargs = msg, seen, kwargs

    def __enter__(self):
        self.seen.update(self.kwargs)
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


def _fake_client(msg, seen):
    stream = lambda **kw: _FakeStream(msg, seen, kw)
    c = SimpleNamespace(messages=SimpleNamespace(stream=stream),
                        beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    c.with_options = lambda **kw: c
    return c


def _msg(text, stop="end_turn", model="claude-sonnet-5-5"):
    return SimpleNamespace(
        stop_reason=stop, model=model, stop_details=SimpleNamespace(category="cyber"),
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=1000, output_tokens=500, cache_creation_input_tokens=0,
                              cache_read_input_tokens=0))


def test_anthropic_backend_request_and_parse(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "_get_client", lambda: _fake_client(_msg('{"title": "t", "items": [{"x": 1}, {"x": 2}]}'), seen))
    out, cost, used = llm._call_anthropic("prompt", "sys", SCHEMA, "sonnet", 60)
    assert out["title"] == "t" and used == ["claude-sonnet-5-5"]
    assert seen["model"] == "claude-sonnet-5-5" and seen["system"] == "sys"
    assert seen["output_config"]["format"]["type"] == "json_schema"
    assert seen["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert seen["betas"] == [llm.FALLBACK_BETA] and seen["fallbacks"] == "default"
    assert cost == pytest.approx((1000 * 2.0 + 500 * 10.0) / 1e6)


def test_anthropic_backend_haiku_has_no_fallback_and_errors_surface(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "_get_client", lambda: _fake_client(_msg("hello", model="claude-haiku-5-5"), seen))
    out, _, _ = llm._call_anthropic("p", "s", None, "haiku", 60)
    assert out == "hello" and "fallbacks" not in seen
    monkeypatch.setattr(llm, "_get_client", lambda: _fake_client(_msg("", stop="refusal"), {}))
    with pytest.raises(llm.LLMError, match="refused"):
        llm._call_anthropic("p", "s", None, "sonnet", 60)
    monkeypatch.setattr(llm, "_get_client", lambda: _fake_client(_msg("{", stop="max_tokens"), {}))
    with pytest.raises(llm.LLMError, match="truncated"):
        llm._call_anthropic("p", "s", None, "sonnet", 60)


def test_scrub_removes_run_to_run_noise():
    a = "FAILED tests/test_x.py::t - AssertionError\n1 failed, 2433 passed in 4.87s\n<obj at 0x7f3a2b1c9d40> /tmp/pytest-of-root/pytest-3/t0/f.txt"
    b = "FAILED tests/test_x.py::t - AssertionError\n1 failed, 2433 passed in 5.02s\n<obj at 0x7f00aa11bb22> /tmp/pytest-of-root/pytest-7/t0/f.txt"
    assert llm.scrub(a) == llm.scrub(b)
    assert "AssertionError" in llm.scrub(a) and "2433 passed" in llm.scrub(a)


def test_replay_nearest_match_for_same_step_only(monkeypatch, tmp_path):
    """A repair prompt whose pytest output differs slightly on another machine replays the recorded
    response for the same step; a different request, or two equally close recordings, still fail closed."""
    rec, local = tmp_path / "replay", tmp_path / "local"
    rec.mkdir()
    local.mkdir()
    monkeypatch.setattr(llm, "REPLAY_CACHE", rec)
    monkeypatch.setattr(llm, "LLM_CACHE", local)
    monkeypatch.setattr(llm, "REPLAY_MISSES", tmp_path / "misses")
    monkeypatch.setattr(llm, "_step_index", None)
    monkeypatch.setenv("TASKFACTORY_LLM_BACKEND", "replay")
    monkeypatch.delenv("TASKFACTORY_LLM_FRESH", raising=False)
    base = [f"source line {i}" for i in range(200)]
    recorded = "\n".join(base + ["1 failed, 2451 passed, 24 skipped"])
    (rec / "a.json").write_text(json.dumps({"model": "opus", "system": "s", "prompt": recorded, "schema": None,
                                            "salt": "feature:0:c9:build:1", "output": "recorded fix"}))
    on_other_machine = "\n".join(base + ["1 failed, 2450 passed, 25 skipped"])
    assert llm.complete(on_other_machine, "s", model="opus", salt="feature:0:c9:build:1") == "recorded fix"
    with pytest.raises(llm.LLMError, match="replay backend"):   # same text, different step
        llm.complete(on_other_machine, "s", model="opus", salt="feature:0:c3:build:1")
    with pytest.raises(llm.LLMError, match="replay backend"):   # same step, unrelated request
        llm.complete("\n".join(f"other {i}" for i in range(200)), "s", model="opus", salt="feature:0:c9:build:1")
    assert list((tmp_path / "misses").glob("*.txt"))            # misses are kept for inspection
    (rec / "b.json").write_text(json.dumps({"model": "opus", "system": "s", "prompt": recorded, "schema": None,
                                            "salt": "feature:0:c9:build:1", "output": "another fix"}))
    monkeypatch.setattr(llm, "_step_index", None)
    with pytest.raises(llm.LLMError, match="replay backend"):   # two equally close recordings: no guess
        llm.complete(on_other_machine, "s", model="opus", salt="feature:0:c9:build:1")
