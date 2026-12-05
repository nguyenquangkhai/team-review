import json
from datetime import date

import pytest

from team_review import db, trackers
from team_review.cli import main
from team_review.context import render
from team_review.importer import import_week
from team_review.trackers import NotConfigured, classify, fetch_tasks

TH = {"stale_task_days": 14, "stuck_review_days": 7}
W = (date(2026, 11, 23), date(2026, 11, 29), date(2026, 11, 30))


def task(state, **kw):
    return {"assignee": "u1", "name": kw.pop("name", "T"), "url": "https://t/1", "state": state,
            "due": None, "completed": None, "updated": "2026-11-28T10:00:00Z"} | kw


def test_classify():
    out = classify([
        task("done", name="shipped", completed="2026-11-25T03:00:00Z"),
        task("done", name="old", completed="2026-10-01T00:00:00Z"),
        task("open", name="late", due="2026-11-20"),
        task("review", name="stuck", updated="2026-11-10T00:00:00Z"),
        task("open", name="stale", updated="2026-11-01T00:00:00Z"),
        task("open", name="fine"),
    ], *W, TH)["u1"]
    assert [t["name"] for t in out["tasks_done"]] == ["shipped"]
    assert [(t["name"], t["why"]) for t in out["tasks_attention"]] == [
        ("late", "due 2026-11-20"), ("stuck", "in review since 2026-11-10"), ("stale", "untouched since 2026-11-01")]
    assert out["flags"] == ["Overdue tasks", "Stale tasks", "Stuck in review"]


def settings_with(source, config):
    return {"tasks": {"source": source, "config": config, "notes": ""}, "thresholds": TH}


def test_fetch_tasks_requires_token_and_ids():
    members = [{"github": "ada", "tracker_id": "u1"}]
    with pytest.raises(NotConfigured, match="NOTION_TOKEN"):
        fetch_tasks(settings_with("notion", {"data_source_id": "ds"}), members, "2026-11-23", "2026-11-29")
    with pytest.raises(NotConfigured, match="tracker id"):
        fetch_tasks(settings_with("jira", {"base_url": "x"}), [{"github": "ada", "tracker_id": ""}], "2026-11-23", "2026-11-29")
    assert fetch_tasks(settings_with("github", {}), members, "2026-11-23", "2026-11-29")[0] == {}


def test_notion_adapter(monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "secret")
    calls = []
    page = lambda title, status, edited, due=None: {"url": f"https://notion.so/{title}", "last_edited_time": edited, "properties": {
        "Name": {"type": "title", "title": [{"plain_text": title}]},
        "Status": {"type": "status", "status": {"name": status}},
        "Owner": {"type": "people", "people": [{"id": "u1"}, {"id": "stranger"}]},
        "Due": {"type": "date", "date": {"start": due} if due else None}}}

    def fake(method, url, headers, body=None, timeout=30):
        calls.append((url, headers, body))
        done_query = any("timestamp" in f for f in body["filter"]["and"])
        return {"results": [page("Ship it", "Done", "2026-11-26T00:00:00Z")] if done_query
                else [page("Review me", "Ready for review", "2026-11-01T00:00:00Z", "2026-11-15")], "has_more": False}
    monkeypatch.setattr(trackers.notion, "http_json", fake)
    s = settings_with("notion", {"data_source_id": "collection://ds1", "review_statuses": ["Ready for review"]})
    by_login, msg = fetch_tasks(s, [{"github": "ada", "tracker_id": "u1"}], "2026-11-23", "2026-11-29", today=date(2026, 11, 30))
    assert calls[0][0].endswith("/data_sources/ds1/query") and calls[0][1]["Authorization"] == "Bearer secret"
    assert by_login["ada"]["tasks_done"] == [{"name": "Ship it", "url": "https://notion.so/Ship it", "date": "2026-11-26"}]
    assert by_login["ada"]["tasks_attention"][0]["why"] == "due 2026-11-15"
    assert "Stuck in review" in by_login["ada"]["flags"] and "2 tasks" in msg


def test_jira_adapter(monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "a@b.c"); monkeypatch.setenv("JIRA_API_TOKEN", "t")
    seen = {}

    def fake(method, url, headers, body=None, timeout=30):
        seen["url"] = url
        return {"isLast": True, "issues": [
            {"key": "ENG-1", "fields": {"summary": "Fix", "status": {"name": "Done", "statusCategory": {"key": "done"}},
                                        "resolutiondate": "2026-11-24T00:00:00Z", "updated": "2026-11-24T00:00:00Z", "assignee": {"accountId": "u1"}}},
            {"key": "ENG-2", "fields": {"summary": "Build", "status": {"name": "In Review", "statusCategory": {"key": "indeterminate"}},
                                        "duedate": "2026-11-20", "updated": "2026-11-28T00:00:00Z", "assignee": {"accountId": "u1"}}}]}
    monkeypatch.setattr(trackers.jira, "http_json", fake)
    s = settings_with("jira", {"base_url": "https://acme.atlassian.net/", "jql": "project = ENG"})
    by_login, _ = fetch_tasks(s, [{"github": "ada", "tracker_id": "u1"}], "2026-11-23", "2026-11-29", today=date(2026, 11, 30))
    assert "/rest/api/3/search/jql?" in seen["url"] and "project+%3D+ENG" in seen["url"]
    assert by_login["ada"]["tasks_done"][0] == {"name": "ENG-1 Fix", "url": "https://acme.atlassian.net/browse/ENG-1", "date": "2026-11-24"}
    assert by_login["ada"]["tasks_attention"][0]["why"] == "due 2026-11-20"


def test_linear_adapter(monkeypatch):
    monkeypatch.setenv("LINEAR_API_KEY", "lin")
    monkeypatch.setattr(trackers.linear, "http_json", lambda *a, **k: {"data": {"issues": {"pageInfo": {"hasNextPage": False}, "nodes": [
        {"identifier": "ENG-7", "title": "Ship", "url": "https://linear.app/x/ENG-7", "dueDate": None, "completedAt": "2026-11-27T00:00:00Z",
         "updatedAt": "2026-11-27T00:00:00Z", "state": {"name": "Done", "type": "completed"}, "assignee": {"id": "u1"}},
        {"identifier": "ENG-8", "title": "Dropped", "url": "u", "dueDate": "2026-01-01", "completedAt": None,
         "updatedAt": "2026-01-01T00:00:00Z", "state": {"name": "Canceled", "type": "canceled"}, "assignee": {"id": "u1"}}]}}})
    by_login, _ = fetch_tasks(settings_with("linear", {}), [{"github": "ada", "tracker_id": "u1"}], "2026-11-23", "2026-11-29", today=date(2026, 11, 30))
    assert [t["name"] for t in by_login["ada"]["tasks_done"]] == ["ENG-7 Ship"] and by_login["ada"]["tasks_attention"] == []


def gh_with_tasks():
    from tests.test_app import gh_week
    g = gh_week("ada")
    g["engineers"]["ada"]["tasks"] = {"tasks_done": [{"name": "T1", "url": "https://t/1"}],
                                      "tasks_attention": [{"name": "T2", "url": "https://t/2", "why": "due 2026-11-01"}],
                                      "flags": ["Overdue tasks"]}
    return g


def test_import_uses_tracker_tasks_and_auto_summary():
    conn = db.connect()
    db.add_member(conn, "Ada", "ada")
    import_week(conn, gh_with_tasks(), {})
    d = db.digests_for_week(conn, "2026-11-23")[0]
    assert d["metrics"]["tasks_done"] == 1 and d["metrics"]["overdue_tasks"] == 1 and "Overdue tasks" in d["flags"]
    assert d["summary"].startswith("Ada merged 1 PR and opened 2, gave 4 reviews on 3 PRs and finished 2 tasks.")
    assert "1 task needing attention" in d["summary"] and d["signals"]       # GitHub flags become signals
    import_week(conn, gh_with_tasks(), {"ada": {"summary": "Written by agent", "tasks_done": []}})
    d = db.digests_for_week(conn, "2026-11-23")[0]
    assert d["summary"] == "Written by agent" and d["metrics"]["tasks_done"] == 0


def test_cli_import_defaults_context_and_skill(isolated_home, capsys, tmp_path):
    conn = db.connect()
    db.add_member(conn, "Ada", "ada", tracker_id="u1")
    db.put_settings(conn, {"owner": "acme", "repos": ["api"], "tasks": {"source": "notion", "config": {}, "notes": "db X"}})
    run = isolated_home / "runs" / "2026-11-23"
    run.mkdir(parents=True)
    (run / "gh.json").write_text(json.dumps(gh_with_tasks()))
    (run / "text.json").write_text(json.dumps({"ada": {"summary": "From text.json"}}))
    main(["import", str(run / "gh.json")])
    assert db.digests_for_week(conn, "2026-11-23")[0]["summary"] == "From text.json"   # text.json found next to gh.json
    (isolated_home / "LOCAL.md").write_text("Org chart lives in HR sheet")
    out = render(conn)
    assert "acme" in out and "| Ada | ada |" in out and "Org chart lives in HR sheet" in out
    assert "NOTION_TOKEN" in out and "data_source_id" in out          # tells the agent what's missing
    main(["install-skill"])
    skill = tmp_path / "userhome" / ".claude" / "skills" / "team-review" / "SKILL.md"
    assert "team-review context" in skill.read_text()
    capsys.readouterr()
    main(["guide"]); assert "agent playbook" in capsys.readouterr().out


def test_setup_tasks_config_merges():
    main(["setup", "--tasks-source", "jira", "--tasks-config", '{"base_url": "https://a"}'])
    main(["setup", "--tasks-config", '{"jql": "project = X"}', "--stuck-review-days", "3"])
    s = db.get_settings(db.connect())
    assert s["tasks"]["config"] == {"base_url": "https://a", "jql": "project = X"} and s["tasks"]["source"] == "jira"
    assert s["thresholds"]["stuck_review_days"] == 3


def test_auto_refresh_keeps_agent_prose():
    conn = db.connect()
    db.add_member(conn, "Ada", "ada")
    import_week(conn, gh_with_tasks(), {"ada": {"summary": "Agent wrote this", "questions": ["Q?"], "flags": ["Stuck in review"],
                                                "tasks_done": [{"name": "via connector", "url": "https://x"}]}})
    g = gh_with_tasks(); g["engineers"]["ada"]["tasks"] = None          # adapter not configured on the re-run
    import_week(conn, g, {})                                             # unattended `weekly` re-run
    d = db.digests_for_week(conn, "2026-11-23")[0]
    assert d["summary"] == "Agent wrote this" and d["questions"] == ["Q?"]
    assert d["tasks_done"] == [{"name": "via connector", "url": "https://x"}]
    assert d["prose_source"] == "agent" and d["metrics"]["tasks_done"] == 1
    assert {"Stuck in review", "Overdue tasks"} <= set(d["flags"])     # task flags survive the re-run
    import_week(conn, gh_with_tasks(), {"ada": {"summary": "Newer agent text"}})   # agent text still replaces
    assert db.digests_for_week(conn, "2026-11-23")[0]["summary"] == "Newer agent text"
