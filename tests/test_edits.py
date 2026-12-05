from pathlib import Path

import pytest

from taskfactory.edits import EditError, apply_edits


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("def a():\n    return 1\n\n\ndef b():\n    return 1\n")
    return tmp_path


def test_modify_and_create(root):
    out = apply_edits(root, [
        {"path": "pkg/m.py", "search": "def a():\n    return 1", "replace": "def a():\n    return 2"},
        {"path": "pkg/new.py", "search": "", "replace": "X = 1"},
    ], allowed_prefixes=("pkg/",))
    assert out["pkg/m.py"][1].startswith("def a():\n    return 2")
    assert out["pkg/new.py"] == (None, "X = 1\n")
    assert (root / "pkg" / "m.py").read_text().count("return 1") == 2  # disk untouched


@pytest.mark.parametrize("edit, msg", [
    ({"path": "pkg/m.py", "search": "return 1", "replace": "return 3"}, "found 2 times"),
    ({"path": "pkg/m.py", "search": "nope", "replace": "x"}, "found 0 times"),
    ({"path": "tests/test_x.py", "search": "", "replace": "x"}, "not editable"),
    ({"path": "../evil.py", "search": "", "replace": "x"}, "bad path"),
    ({"path": "other/x.py", "search": "", "replace": "x"}, "outside the source tree"),
    ({"path": "pkg/m.py", "search": "def a():", "replace": "def a(:"}, "syntax error"),
])
def test_rejects_bad_edits(root, edit, msg):
    with pytest.raises(EditError, match=msg):
        apply_edits(root, [edit], allowed_prefixes=("pkg/",), forbidden_prefixes=("tests/",))
