import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("check_conventional", Path(__file__).parents[1] / "scripts" / "check_conventional.py")
cc = importlib.util.module_from_spec(spec); spec.loader.exec_module(cc)


@pytest.mark.parametrize("header", [
    "feat(cli): add weekly command", "fix: keep roster highlight", "feat!: drop python 3.14",
    "refactor(trackers/notion): split query", "chore(deps): bump API client", "Merge branch 'main' into x",
])
def test_valid(header):
    assert cc.problems(header) == []


@pytest.mark.parametrize("header,needle", [
    ("Add stuff", "expected"), ("Feat: x", "lowercase"), ("feature: x", "unknown type"),
    ("fix: Capitalized description", "start lowercase"), ("fix: ends with period.", "period"),
    ("fix: " + "x" * 70, "72"), ("fix(Scope): x", "expected"),
])
def test_invalid(header, needle):
    assert any(needle in p for p in cc.problems(header))
