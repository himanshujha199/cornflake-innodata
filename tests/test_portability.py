"""Portability: .env loading, shipped replay cache, optional solver."""

import json
import os

from taskfactory import dotenv, llm


def test_dotenv_parse_and_precedence(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# comment\nexport ANTHROPIC_API_KEY="sk-test"\nTASKFACTORY_MODEL=opus  # inline\n'
                 "QUOTED='a b'\nEMPTY=\nnot a line\nALREADY=file\n")
    assert dotenv.parse(f.read_text()) == {"ANTHROPIC_API_KEY": "sk-test", "TASKFACTORY_MODEL": "opus",
                                           "QUOTED": "a b", "EMPTY": "", "ALREADY": "file"}
    for k in ("ANTHROPIC_API_KEY", "TASKFACTORY_MODEL", "QUOTED", "EMPTY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ALREADY", "shell")
    loaded = dotenv.load_dotenv(f)
    assert set(loaded) == {"ANTHROPIC_API_KEY", "TASKFACTORY_MODEL", "QUOTED"}  # empty values skipped
    assert os.environ["ALREADY"] == "shell"                                      # the shell wins
    assert dotenv.load_dotenv(tmp_path / "missing") == []


def test_shipped_replay_cache_is_used_read_only(tmp_path, monkeypatch):
    local, shipped = tmp_path / "local", tmp_path / "replay_cache"
    local.mkdir(); shipped.mkdir()
    monkeypatch.setattr(llm, "LLM_CACHE", local)
    monkeypatch.setattr(llm, "REPLAY_CACHE", shipped)
    monkeypatch.setenv("TASKFACTORY_LLM_BACKEND", "replay")
    monkeypatch.delenv("TASKFACTORY_LLM_FRESH", raising=False)
    key = llm._key("opus", "sys", "prompt", "", "")
    (shipped / f"{key}.json").write_text(json.dumps({"output": "from shipped cache"}))
    assert llm.complete("prompt", "sys", model="opus") == "from shipped cache"
    assert not any(local.iterdir())  # nothing written locally on a replay hit


def test_independent_solve_is_skipped_without_solver(tmp_path, monkeypatch):
    from taskfactory import agent, second_solution
    monkeypatch.setattr(agent, "solver_available", lambda: False)
    monkeypatch.setattr(agent, "task_hash", lambda d: "h")

    class T:
        id = "t"
    g = second_solution.second_solution_gate(T(), tmp_path)
    assert g["pass"] is True and g["skipped"] is True and "Claude Code" in g["reason"]
