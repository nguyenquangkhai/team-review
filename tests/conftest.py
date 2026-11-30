import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Never touch the real ~/.team-review or tracker tokens during tests."""
    home = tmp_path / "home"
    monkeypatch.setenv("TEAM_REVIEW_HOME", str(home))
    monkeypatch.delenv("TEAM_REVIEW_DB", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    for k in ("NOTION_TOKEN", "JIRA_EMAIL", "JIRA_API_TOKEN", "LINEAR_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    return home
