import json

import pytest
from fastapi.testclient import TestClient

from team_review import db
from team_review.cli import last_week
from team_review.importer import import_week, week_label
from team_review.server import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "t.db", verify_github=False))


def gh_week(login="octo"):
    return {"window": {"since": "2026-11-23", "until": "2026-11-29", "tz": "+07:00"}, "engineers": {login: {
        "name": "Octo", "metrics": {"prs_opened": 2, "prs_merged": 1, "prs_open_now": 1, "prs_stale": 1, "median_pr_lines": 900,
                                     "avg_cycle_hours": 5.0, "avg_first_review_hours": 30.0, "reviews_given": 4, "prs_reviewed": 3,
                                     "review_comments": 7, "issues_closed": 1, "issues_open": 2, "issues_stale": 0},
        "merged": [{"repo": "r", "title": "t", "url": "https://github.com/x/r/pull/1", "lines": 900, "cycle_hours": 5.0, "reviewers": []}],
        "opened": [], "open_prs": [{"repo": "r", "title": "o", "url": "https://github.com/x/r/pull/2", "lines": 3, "age_days": 6.2, "draft": False, "reviews_received": 0}],
        "reviewed": [{"repo": "r", "title": "z", "url": "https://github.com/x/r/pull/3", "author": "b", "comments": 2, "states": ["APPROVED"]}],
        "issues_closed": [], "issues_open": [],
        "flags": ["1 PR(s) open ≥5 days", "1 PR(s) waited >24h for first review", "1 merged PR(s) ≥800 lines"]}}}


def test_week_helpers():
    assert week_label("2026-11-23", "2026-11-29") == "W48 (Nov 23–29)"
    assert week_label("2026-11-30", "2026-12-06") == "W49 (Nov 30–Dec 6)"
    from datetime import date
    assert last_week(date(2026, 11, 30)) == ("2026-11-23", "2026-11-29")


def test_member_lifecycle(client):
    r = client.post("/api/members", json={"name": "Octo", "github": "octo", "role": "BE"})
    assert r.status_code == 201
    mid = r.json()["member"]["id"]
    assert client.post("/api/members", json={"name": "Dup", "github": "OCTO"}).status_code == 409
    assert client.post("/api/members", json={"name": "Bad", "github": "no spaces"}).status_code == 422
    assert client.delete(f"/api/members/{mid}").status_code == 409          # must remove first
    client.post(f"/api/members/{mid}/archive")
    boot = client.get("/api/bootstrap").json()
    assert boot["members"][0]["active"] is False
    r = client.post("/api/members", json={"name": "Octo Cat", "github": "octo"})  # re-add restores
    assert r.json()["member"]["id"] == mid and r.json()["member"]["active"] is True
    client.post(f"/api/members/{mid}/archive")
    assert client.delete(f"/api/members/{mid}").status_code == 200
    assert client.get("/api/bootstrap").json()["members"] == []


def test_import_preserves_manager_data(client, tmp_path):
    mid = client.post("/api/members", json={"name": "Octo", "github": "octo"}).json()["member"]["id"]
    conn = db.connect(tmp_path / "t.db")
    text = {"octo": {"summary": "Good week", "questions": ["Q1"], "discuss": True,
                     "tasks_attention": [{"name": "T", "url": "https://x", "why": "due Nov 11"}], "flags": ["Overdue tasks"]}}
    assert import_week(conn, gh_week(), text) == ["Octo"]
    d = client.get("/api/team/2026-11-23").json()["digests"][0]
    assert d["discuss"] is True and d["summary"] == "Good week"
    assert set(d["flags"]) == {"Stale PRs", "Slow first review", "Large PRs", "Overdue tasks"}
    assert d["metrics"]["reviews"] == 4 and d["metrics"]["overdue_tasks"] == 1
    client.patch(f"/api/digests/{d['id']}", json={"discuss": False})
    client.post("/api/notes", json={"member_id": mid, "kind": "win", "text": "shipped", "date": "2026-11-28", "week": "2026-11-23"})
    client.put(f"/api/reviews/{mid}/2026-H2", json={"impact": {"level": "Exceeds"}})
    import_week(conn, gh_week(), {"octo": {"summary": "Refreshed", "discuss": True}})   # re-run the same week
    p = client.get(f"/api/members/{mid}").json()
    assert p["digests"][0]["summary"] == "Refreshed" and p["digests"][0]["discuss"] is False   # toggle kept
    assert len(p["notes"]) == 1 and p["review"]["impact"]["level"] == "Exceeds"


def test_settings_and_goals(client):
    s = client.put("/api/settings", json={"repos": ["b", " a ", "", "b"], "thresholds": {"stale_pr_days": 3}}).json()
    assert s["repos"] == ["a", "b"] and s["thresholds"]["stale_pr_days"] == 3
    mid = client.post("/api/members", json={"name": "Octo", "github": "octo"}).json()["member"]["id"]
    g = client.post("/api/goals", json={"member_id": mid, "text": "Lead rollout"}).json()
    client.patch(f"/api/goals/{g['id']}", json={"status": "done"})
    assert client.get(f"/api/members/{mid}").json()["goals"][0]["status"] == "done"
    assert client.post("/api/notes", json={"member_id": 999, "kind": "win", "text": "x", "date": "2026-11-28"}).status_code == 404


def test_cli_setup_members_repos(tmp_path, capsys):
    from team_review.cli import main
    dbp = str(tmp_path / "c.db")
    run = lambda *a: main(["--db", dbp, *a])
    run("setup", "--org", "acme", "--tz", "-05:00", "--tasks-source", "jira", "--tasks-notes", "project ENG", "--stale-pr-days", "3")
    s = db.get_settings(db.connect(dbp))
    assert s["owner"] == "acme" and s["tz"] == "-05:00" and s["tasks"] == {"source": "jira", "config": {}, "notes": "project ENG"}
    assert s["thresholds"]["stale_pr_days"] == 3 and s["thresholds"]["big_pr_lines"] == 800
    assert s["review_cycle"].startswith("20")
    run("member", "add", "Ada Lovelace", "ada", "--role", "BE")
    run("member", "edit", "ada", "--tracker-id", "J-1")
    run("repos", "add", "api", "acme/web", "api")
    run("repos", "remove", "web")
    capsys.readouterr()
    run("tracker-ids"); assert json.loads(capsys.readouterr().out) == {"ada": "J-1"}
    run("repos", "list"); assert capsys.readouterr().out.split() == ["api"]
    run("member", "remove", "ada")
    with pytest.raises(SystemExit):
        run("member", "delete", "ada")          # needs --yes
    run("member", "delete", "ada", "--yes")
    assert db.list_members(db.connect(dbp), include_archived=True) == []


def test_migrates_old_column_names(tmp_path):
    import sqlite3
    p = tmp_path / "old.db"
    old = sqlite3.connect(p)
    old.executescript("""CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
        github TEXT NOT NULL UNIQUE COLLATE NOCASE, notion_id TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, archived_at TEXT);
        CREATE TABLE digests (id INTEGER PRIMARY KEY, member_id INTEGER, week TEXT, week_end TEXT, label TEXT,
        notion_url TEXT NOT NULL DEFAULT '', created_at TEXT, updated_at TEXT);
        INSERT INTO members(name, github, notion_id, created_at) VALUES ('Ada', 'ada', 'N-1', 'x');""")
    old.commit(); old.close()
    conn = db.connect(p)
    assert db.list_members(conn)[0]["tracker_id"] == "N-1"
    assert "link_url" in {r[1] for r in conn.execute("PRAGMA table_info(digests)")}


def test_concurrent_requests_share_the_connection_safely(client):
    from concurrent.futures import ThreadPoolExecutor
    mid = client.post("/api/members", json={"name": "Octo", "github": "octo"}).json()["member"]["id"]

    def note(i):
        return client.post("/api/notes", json={"member_id": mid, "kind": "1:1", "text": f"n{i}", "date": "2026-12-01", "week": None}).status_code

    def read(_):
        return client.get(f"/api/members/{mid}").status_code

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: note(i) if i % 2 else read(i), range(60)))
    assert set(codes) <= {200, 201}
    assert len(client.get(f"/api/members/{mid}").json()["notes"]) == 30
