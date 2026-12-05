from taskfactory.baseline import FLAKY, SKIPPED, STABLE_FAIL, STABLE_PASS, UNSTABLE_ID, classify
from taskfactory.config import load_repos
from taskfactory.runner import ERROR, FAIL, PASS, SKIP, parse_report


def test_classify_labels():
    runs = [
        {"a": PASS, "b": FAIL, "c": PASS, "d": SKIP, "e": ERROR},
        {"a": PASS, "b": ERROR, "c": FAIL, "d": SKIP, "e": ERROR},
        {"a": PASS, "b": FAIL, "c": PASS, "d": SKIP},  # "e" missing in run 3
    ]
    assert classify(runs) == {
        "a": STABLE_PASS,
        "b": STABLE_FAIL,
        "c": FLAKY,
        "d": SKIPPED,
        "e": UNSTABLE_ID,  # disappearing tests are not trustworthy
    }


def test_parse_report_maps_outcomes_and_collection_errors():
    report = {
        "tests": [
            {"nodeid": "t.py::ok", "outcome": "passed"},
            {"nodeid": "t.py::bad", "outcome": "failed"},
            {"nodeid": "t.py::xf", "outcome": "xfailed"},
            {"nodeid": "t.py::xp", "outcome": "xpassed"},
        ],
        "collectors": [
            {"nodeid": "broken.py", "outcome": "failed"},
            {"nodeid": "", "outcome": "passed"},
        ],
    }
    assert parse_report(report) == {
        "t.py::ok": PASS,
        "t.py::bad": FAIL,
        "t.py::xf": SKIP,
        "t.py::xp": PASS,
        "broken.py": ERROR,
    }


def test_repos_config_is_track1_compliant():
    repos = load_repos()
    submission = {n for n, r in repos.items() if r.role == "submission"}
    assert submission == {"click"}  # Track 1: exactly one of click / zod / jsoncpp
    assert all(r.holdout for n, r in repos.items() if r.role != "submission")  # demos never run by default
    r = repos["click"]
    assert len(r.base_commit) == 40 and all(c in "0123456789abcdef" for c in r.base_commit)
    assert r.url == "https://github.com/pallets/click.git" and r.upstream == "main"
    assert r.image == f"taskfactory-env-click:{r.base_commit[:12]}"
