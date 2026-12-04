"""A public build starts with nobody's dates, people, missions or tax forms."""
import ast
from pathlib import Path

COS = Path(__file__).resolve().parent.parent / "basil" / "cos"


def test_the_shipped_seed_lists_are_empty() -> None:
    for module, name in (("keydates", "SEED"), ("people", "SEED"), ("missions", "SEEDS"), ("taxdocs", "DEFAULT_EXPECTED")):
        tree = ast.parse((COS / f"{module}.py").read_text(encoding="utf-8"))
        values = [n.value for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == name]
        assert len(values) == 1 and ast.literal_eval(values[0]) in ([], ()), (module, name)
