from taskfactory import judge, spec_repair
from taskfactory.judge import quote_found


def _render(sj: dict) -> str:
    return "# T\n\n## Requirements\n" + "\n".join(f"- {r}" for r in sj["requirements"]) + "\n"


def test_finalize_revises_until_judge_passes(monkeypatch):
    calls = {"check": 0, "revise": 0}

    def fake_check(instruction, tests, salt=""):
        calls["check"] += 1
        ok = "empty input returns ''" in instruction
        return {"pass": ok, "unsupported": [] if ok else [{"test": "t", "assertion": "f([]) == ''",
                                                           "missing": "empty input"}]}

    def fake_revise(instruction, tests, verdict, salt=""):
        calls["revise"] += 1
        assert verdict["unsupported"][0]["missing"] == "empty input"
        return {"requirements": ["joins items", "empty input returns ''"], "examples": []}

    monkeypatch.setattr(judge, "check", fake_check)
    monkeypatch.setattr(judge, "revise_spec", fake_revise)
    instr, sj, log = spec_repair.finalize(_render, {"requirements": ["joins items"], "examples": []},
                                          "return ', '.join(items)", {"t": "def t(): ..."}, salt="s")
    assert "empty input returns ''" in instr
    assert calls == {"check": 2, "revise": 1}
    assert [r["g8_pass"] for r in log] == [False, True]


def test_finalize_feeds_leaks_back(monkeypatch):
    seen = {}
    monkeypatch.setattr(judge, "check", lambda i, t, salt="": {"pass": True, "unsupported": []})

    def fake_revise(instruction, tests, verdict, salt=""):
        seen["gaps"] = verdict["unsupported"]
        return {"requirements": ["combine the parts with a comma"], "examples": []}

    monkeypatch.setattr(judge, "revise_spec", fake_revise)
    code = "result = separator.join(parts_list_here)"
    instr, _, log = spec_repair.finalize(_render, {"requirements": [f"do {code}"], "examples": []},
                                         code, {"t": "x"}, salt="s")
    assert "copied implementation code" in seen["gaps"][0]["assertion"]
    assert code not in instr and log[-1]["leaks"] == 0


def test_quote_found_tolerates_formatting_only():
    instr = 'Two items return "A and B"; an empty iterable returns `""`.\nUses `\\r\\n` -> `\\n`.'
    assert quote_found("Two items return 'A and B'", instr)
    assert quote_found("an empty iterable returns ''", instr)
    assert quote_found("Uses \\\\r\\\\n -> \\\\n", instr)
    assert quote_found("Two items return ... an empty iterable", instr)
    assert not quote_found("Three items return 'A, B and C'", instr)
    assert not quote_found("ok", instr)  # too short to count as evidence
    examples = '- [] -> ""\n- [""] -> ""\n- 0 -> "0"'
    assert quote_found("[] -> ''", examples) and quote_found("[''] -> ''", examples)
    assert quote_found("0 -> '0'", examples) and not quote_found("1 -> '1'", examples)
