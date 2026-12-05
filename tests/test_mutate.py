import ast
import random

from taskfactory import diffutil
from taskfactory.mutate import ast_mutants, changed_lines

OLD = "def f(x):\n    raise NotImplementedError\n"
NEW = '''def f(x):
    """Doc string here."""
    if x < 0 or x == 10:
        return -1
    total = x + 2
    return f"v={total}"
'''


def test_changed_lines_maps_new_file_lines():
    d = diffutil.join(diffutil.modify("pkg/m.py", OLD, NEW), diffutil.add("pkg/n.py", "A = 1\nB = 2\n"))
    cl = changed_lines(d)
    assert cl["pkg/m.py"] == {2, 3, 4, 5, 6}
    assert cl["pkg/n.py"] == {1, 2}


def test_ast_mutants_only_touch_solution_lines_and_skip_docstrings():
    muts = ast_mutants("pkg/m.py", NEW, {3, 4, 5, 6}, random.Random(0))
    kinds = {m.kind for m in muts}
    assert {"ast:cmp", "ast:bool", "ast:arith"} <= kinds
    for m in muts:
        new = m.files["pkg/m.py"]
        ast.parse(new)
        assert new != NEW
        assert '"""Doc string here."""' in new          # docstring never mutated
        assert 'f"v={total}"' in new or "return None" in new  # f-string internals untouched
    # No mutants when the solution lines exclude everything
    assert ast_mutants("pkg/m.py", NEW, {1}, random.Random(0)) == []
