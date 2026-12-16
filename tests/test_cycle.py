"""Daily activity, backfill, daily reports, 1:1 windows and the views built on them."""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from team_review import db, insights, weekly
from team_review.collect import summarize
from team_review.importer import import_reports, import_week
from team_review.server import create_app

TZ = timezone(timedelta(hours=7))
TH = {"stale_pr_days": 5, "slow_first_review_hours": 24, "big_pr_lines": 800, "stale_task_days": 14}


def pr(number, created, merged=None, closed=None, author="ada", reviews=(), repo="api", lines=10):
    return {"number": number, "title": f"PR {number}", "url": f"https://github.com/acme/{repo}/pull/{number}", "state": "MERGED" if merged else "OPEN",
            "isDraft": False, "createdAt": created, "mergedAt": merged, "closedAt": closed or merged, "updatedAt": merged or created,
            "additions": lines, "deletions": 0, "author": {"login": author}, "repo": repo,
            "reviews": {"nodes": [{"author": {"login": who}, "state": "APPROVED", "submittedAt": at, "comments": {"totalCount": 1}} for who, at in reviews]}}


def test_summarize_counts_per_day_and_open_as_of_week_end():
    lo, hi = datetime(2026, 11, 23, tzinfo=TZ), datetime(2026, 11, 30, tzinfo=TZ)
    now = datetime(2026, 12, 20, tzinfo=TZ)
    prs = [
        pr(1, "2026-11-23T02:00:00Z", merged="2026-11-24T20:00:00Z"),            # merged Nov 25 local (UTC+7)
        pr(2, "2026-11-10T02:00:00Z", merged="2026-12-10T02:00:00Z"),            # open during the week, merged later
        pr(3, "2026-11-20T02:00:00Z", author="bob", reviews=[("ada", "2026-11-26T03:00:00Z"), ("ada", "2026-11-26T05:00:00Z")], repo="web"),
    ]
    out = summarize({"github": "ada"}, prs, [], TH, lo, hi, now)
    assert out["daily"] == {"2026-11-23": {"merged": 0, "opened": 1, "reviews": 0},
                            "2026-11-25": {"merged": 1, "opened": 0, "reviews": 0},
                            "2026-11-26": {"merged": 0, "opened": 0, "reviews": 2}}
    assert out["areas"] == {"api": {"authored": 1, "reviewed": 0}, "web": {"authored": 0, "reviewed": 1}}
    stale = [p for p in out["open_prs"] if p["age_days"] >= 5]
    assert [p["url"][-1] for p in out["open_prs"]] == ["2"] and stale[0]["age_days"] == pytest.approx(19.6, abs=0.1)   # Nov 10 09:00 → Nov 30 00:00 local


def gh(since, until, login="ada", daily=None, tasks=None):
    m = {"prs_opened": 0, "prs_merged": 1, "prs_open_now": 0, "prs_stale": 0, "median_pr_lines": 10, "avg_cycle_hours": 10.0,
         "avg_first_review_hours": 2.0, "reviews_given": 3, "prs_reviewed": 2, "review_comments": 0, "issues_closed": 0,
         "issues_open": 0, "issues_stale": 0}
    return {"window": {"since": since, "until": until, "tz": "+07:00"}, "engineers": {login: {
        "name": "Ada", "metrics": m, "merged": [], "opened": [], "open_prs": [], "reviewed": [], "issues_closed": [], "issues_open": [],
        "flags": ["1 merged PR(s) ≥800 lines"], "daily": daily or {}, "areas": {"api": {"authored": 1, "reviewed": 2}}, "tasks": tasks}}}


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "c.db")
    db.add_member(c, "Ada", "ada")
    return c


def test_import_writes_daily_activity_and_reimport_replaces_it(conn):
    tasks = {"tasks_done": [{"name": "T", "url": "https://t", "date": "2026-11-24"}], "tasks_attention": [], "flags": []}
    import_week(conn, gh("2026-11-23", "2026-11-29", daily={"2026-11-24": {"merged": 1, "opened": 0, "reviews": 3}}, tasks=tasks), {})
    mid = db.list_members(conn)[0]["id"]
    assert db.daily_activity(conn, mid, "2026-11-23", "2026-11-29") == [
        {"date": "2026-11-24", "merged": 1, "opened": 0, "reviews": 3, "tasks_done": 1}]
    import_week(conn, gh("2026-11-23", "2026-11-29", daily={"2026-11-25": {"merged": 2, "opened": 0, "reviews": 0}}), {})
    assert [a["date"] for a in db.daily_activity(conn, mid, "2026-11-23", "2026-11-29")] == ["2026-11-25"]
    assert db.repo_activity(conn, mid, "2026-11-23", "2026-11-23") == [{"week": "2026-11-23", "repo": "api", "authored": 1, "reviewed": 2}]


def test_reports_keep_text_when_status_only_update_and_find_repeats(conn):
    mid = db.list_members(conn)[0]["id"]
    days = [(date(2026, 11, 2) + timedelta(days=i)).isoformat() for i in range(12) if (date(2026, 11, 2) + timedelta(days=i)).weekday() < 5]
    import_reports(conn, {"ADA": [{"date": d, "status": "Done", "topics": ["Staging DB access", "v3"], "blocked": ["waiting on DB"] if i < 3 else [],
                                   "new": [f"note {i}"], "restated": 2, "total": 4} for i, d in enumerate(days)]})
    import_reports(conn, {"ada": [{"date": days[0], "status": "Non Working Day"}]})
    r = db.reports_between(conn, mid, days[0], days[0])[0]
    assert r["status"] == "Non Working Day" and r["new_items"] == ["note 0"] and r["topics"] == ["staging db access", "v3"]
    reps = insights.repeats(db.reports_between(conn, mid, days[0], days[-1]), 7)
    assert [x["topic"] for x in reps] == ["staging db access", "v3"] and reps[0]["days"] == 10 and reps[0]["blocked"]
    assert insights.overlap(db.reports_between(conn, mid, days[0], days[-1]))["ratio"] == 0.5


def test_prep_merges_flags_since_last_one_on_one_and_carries_followups(conn):
    mid = db.list_members(conn)[0]["id"]
    for mon in ("2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"):
        until = (date.fromisoformat(mon) + timedelta(days=6)).isoformat()
        import_week(conn, gh(mon, until), {"ada": {"summary": "s", "questions": [f"q {mon}"]}})
    db.add_one_on_one(conn, mid, "2026-11-08", "talked", [{"text": "split PRs", "done": True}, {"text": "hand off reviews"}])
    p = insights.prep(conn, mid, today=date(2026, 11, 30))
    assert p["window"]["start"] == "2026-11-09" and p["window"]["due"] == "2026-12-08"
    assert [w["week"] for w in p["weeks"]] == ["2026-11-09", "2026-11-16", "2026-11-23"]
    assert p["points"][0]["title"] == "Large PRs" and len(p["points"][0]["weeks"]) == 3
    assert p["followups"] == [{"text": "hand off reviews", "done": False}]
    assert p["questions"][0] == "q 2026-11-23"
    rows = insights.checkin(conn, today=date(2026, 11, 30))
    assert rows[0]["last"] == "2026-11-08" and rows[0]["points"] == 1 and rows[0]["open_followups"] == 1
    assert [w["status"] for w in rows[0]["weeks"]] == ["ask"] * 3
    assert rows[0]["met_this_month"] and not insights.checkin(conn, today=date(2026, 12, 1))[0]["met_this_month"]


def test_api_range_day_prep_evidence_and_one_on_ones(tmp_path):
    c = TestClient(create_app(tmp_path / "a.db", verify_github=False))
    mid = c.post("/api/members", json={"name": "Ada", "github": "ada"}).json()["member"]["id"]
    conn = db.connect(tmp_path / "a.db")
    import_week(conn, gh("2026-11-23", "2026-11-29", daily={"2026-11-24": {"merged": 1, "opened": 0, "reviews": 3}}), {})
    import_reports(conn, {"ada": [{"date": "2026-11-24", "status": "Done", "new_items": ["Paired with Bob on the script"], "topics": ["x"]}]})
    r = c.get(f"/api/members/{mid}/range", params={"start": "2026-11-23", "end": "2026-11-29"}).json()
    day = next(x for x in r["days"] if x["date"] == "2026-11-24")
    assert day["merged"] == 1 and day["reviews"] == 3 and day["report"] == "Done" and len(r["days"]) == 7
    assert r["areas"][0]["repo"] == "api" and r["coverage"]["weeks"] == 1
    assert c.get(f"/api/members/{mid}/range", params={"start": "2026-12-01", "end": "2026-11-01"}).status_code == 422
    assert c.get(f"/api/members/{mid}/day/2026-11-24").json()["report"]["new_items"] == ["Paired with Bob on the script"]
    ev = c.get(f"/api/members/{mid}/evidence", params={"cycle": "2026-H2"}).json()
    assert ev["start"] == "2026-07-01" and any("Paired" in e["text"] for e in ev["evidence"]["collab"])
    assert c.get(f"/api/members/{mid}/evidence", params={"cycle": "nope"}).status_code == 422
    o = c.post("/api/one-on-ones", json={"member_id": mid, "date": "2026-12-01", "notes": "n", "followups": [{"text": "a"}]}).json()
    c.patch(f"/api/one-on-ones/{o['id']}", json={"followups": [{"text": "a", "done": True}]})
    assert c.get(f"/api/members/{mid}").json()["one_on_ones"][0]["followups"] == [{"text": "a", "done": True}]
    assert c.get(f"/api/members/{mid}/prep").json()["window"]["start"] == "2026-12-02"
    assert c.get("/api/checkin").json()["rows"][0]["member"]["github"] == "ada"
    assert c.put("/api/settings", json={"one_on_one_days": 28}).json()["one_on_one_days"] == 28
    c.put(f"/api/reviews/{mid}/2026-H1", json={"impact": {"level": "Meets", "text": "t"}})
    assert c.get(f"/api/reviews/{mid}/2026-H1").json()["impact"]["level"] == "Meets"


def test_backfill_fetches_once_and_reuses_run_files(conn, monkeypatch):
    db.put_settings(conn, {"owner": "acme", "repos": ["api"], "tz": "+07:00"})
    calls = []
    monkeypatch.setattr(weekly, "fetch_all", lambda s, lo: calls.append(lo) or ([pr(1, "2026-07-07T02:00:00Z", merged="2026-07-08T02:00:00Z")], []))
    assert weekly.weeks_between(date(2026, 7, 1), date(2026, 7, 19)) == [("2026-06-29", "2026-07-05"), ("2026-07-06", "2026-07-12"), ("2026-07-13", "2026-07-19")]
    res = weekly.backfill(conn, date(2026, 7, 1), date(2026, 7, 19), log=lambda _: None)
    assert len(calls) == 1 and [r["source"] for r in res] == ["github"] * 3
    mid = db.list_members(conn)[0]["id"]
    act = {a["date"]: a for a in db.daily_activity(conn, mid, "2026-07-01", "2026-07-19")}
    assert act["2026-07-07"]["opened"] == 1 and act["2026-07-08"]["merged"] == 1
    res = weekly.backfill(conn, date(2026, 7, 1), date(2026, 7, 19), log=lambda _: None)
    assert len(calls) == 1 and [r["source"] for r in res] == ["disk"] * 3
    assert len(db.weeks(conn)) == 3


def test_cli_oneonone_log_carries_open_followups(capsys):
    from team_review import cli, paths
    c = db.connect(paths.db_path())
    mid = db.add_member(c, "Ada", "ada")["id"]
    db.add_one_on_one(c, mid, "2026-11-01", "", [{"text": "done one", "done": True}, {"text": "still open"}])
    assert cli.main(["oneonone", "log", "ada", "--date", "2026-12-01", "--followup", "new one"]) in (0, None)
    assert [f["text"] for f in db.last_one_on_one(c, mid)["followups"]] == ["still open", "new one"]
