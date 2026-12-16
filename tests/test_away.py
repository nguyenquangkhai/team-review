"""Time away (leave, on-call, incidents) and 1:1s imported from meeting notes."""

import json
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from team_review import db, insights, paths, weekly
from team_review.importer import import_availability, import_one_on_ones, import_reports, import_week
from team_review.server import create_app

from .test_cycle import gh

WEEK = ("2026-11-23", "2026-11-29")


def quiet(since=WEEK[0], until=WEEK[1]):
    """A week with no GitHub activity."""
    g = gh(since, until)
    e = g["engineers"]["ada"]
    e["metrics"] |= {"prs_merged": 0, "reviews_given": 0, "prs_reviewed": 0}
    e["flags"] = ["No GitHub activity in the tracked repos this week"]
    return g


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "c.db")
    db.add_member(c, "Ada", "ada")
    return c


def mid(conn):
    return db.list_members(conn)[0]["id"]


def test_quiet_week_without_leave_is_flagged(conn):
    import_week(conn, quiet(), {})
    d = db.digests_for_week(conn, WEEK[0])[0]
    assert d["flags"] == ["No activity"] and d["discuss"] and d["metrics"]["days_off"] == 0


def test_leave_week_drops_activity_flags_and_explains_the_summary(conn):
    off = [{"date": f"2026-11-{x}", "kind": "off", "note": "Annual leave"} for x in (23, 24, 25)]
    import_availability(conn, {"ADA": off + [{"date": "2026-11-26", "kind": "oncall"}, {"date": "2026-11-26", "kind": "incident", "note": "SEV2"}]})
    import_week(conn, quiet(), {})
    d = db.digests_for_week(conn, WEEK[0])[0]
    assert d["flags"] == [] and not d["discuss"] and d["signals"] == []
    assert (d["metrics"]["days_off"], d["metrics"]["oncall_days"], d["metrics"]["incidents"]) == (3, 1, 1)
    assert "Context: 3 workdays off, on call 1 day, 1 incident." in d["summary"]


def test_non_working_reports_and_half_days_count_as_time_off(conn):
    import_reports(conn, {"ada": [{"date": "2026-11-23", "status": "Non Working Day"}, {"date": "2026-11-24", "status": "Non Working Day"}]})
    import_availability(conn, {"ada": [{"date": "2026-11-25", "kind": "off", "hours": 4}, {"date": "2026-11-28", "kind": "off"}]})  # 28th is a Saturday
    assert db.days_off(conn, mid(conn), *WEEK) == {"2026-11-23": 1.0, "2026-11-24": 1.0, "2026-11-25": 0.5}
    import_week(conn, quiet(), {})
    assert db.digests_for_week(conn, WEEK[0])[0]["flags"] == ["No activity"]   # 2.5 days is not a leave week
    import_availability(conn, {"ada": [{"date": "2026-11-25", "kind": "off"}]})
    import_week(conn, quiet(), {})
    assert db.digests_for_week(conn, WEEK[0])[0]["flags"] == []


def test_week_file_replaces_entries_and_bad_kind_is_rejected(conn):
    import_availability(conn, {"ada": [{"date": "2026-11-23", "kind": "off"}, {"date": "2026-11-24", "kind": "off"}]}, WEEK)
    import_availability(conn, {"ada": [{"date": "2026-11-24", "kind": "off", "note": "sick"}]}, WEEK)
    assert [(a["date"], a["note"]) for a in db.availability_between(conn, mid(conn), *WEEK)] == [("2026-11-24", "sick")]
    with pytest.raises(ValueError):
        import_availability(conn, {"ada": [{"date": "2026-11-24", "kind": "vacation"}]})


def test_range_prep_and_evidence_show_time_away(conn):
    import_availability(conn, {"ada": [{"date": f"2026-11-{x}", "kind": "off", "note": "Annual leave"} for x in (23, 24, 25)]
                               + [{"date": "2026-11-27", "kind": "incident", "note": "SEV2: API latency", "url": "https://inc/1"},
                                  {"date": "2026-11-27", "kind": "oncall"}]})
    import_week(conn, quiet(), {})
    import_week(conn, quiet("2026-11-16", "2026-11-22"), {})
    rg = insights.range_view(conn, mid(conn), *WEEK)
    day = {x["date"]: x for x in rg["days"]}
    assert day["2026-11-23"]["off"] and day["2026-11-23"]["away_note"] == "Annual leave"
    assert day["2026-11-27"]["away"] == [{"kind": "incident", "note": "SEV2: API latency"}, {"kind": "oncall", "note": ""}]
    assert rg["coverage"]["off_days"] == 3 and rg["coverage"]["incidents"] == 1
    assert [e["kind"] for e in rg["events"]] == ["away-off", "away-incident", "away-oncall"]

    p = insights.prep(conn, mid(conn), today=date(2026, 11, 30))
    assert [w["status"] for w in p["weeks"]] == ["discuss", "leave"]
    assert p["weeks"][1]["away"] == "3 workdays off, on call 1 day, 1 incident"
    assert p["points"][0]["title"] == "No activity" and "had leave" not in p["points"][0]["detail"]   # only the non-leave week was flagged
    assert [a["kind"] for a in p["away"]] == ["off", "incident", "oncall"] and p["away"][0]["days"] == 3

    ev = insights.evidence(conn, mid(conn), "2026-H2")
    on_call = [e for e in ev["evidence"]["impact"] if e["src"] == "On call"]
    assert "on call 1 day, 1 incident" in on_call[0]["text"] and on_call[1]["url"] == "https://inc/1"
    assert any("3 workdays off" in g for g in ev["gaps"])


def test_one_on_one_import_carries_merges_and_keeps_ticks(conn):
    m = mid(conn)
    db.add_one_on_one(conn, m, "2026-11-01", "manual", [{"text": "old open"}, {"text": "old done", "done": True}])
    data = {"ada": [{"date": "2026-12-04T07:00:00Z", "url": "https://notion/1", "notes": "Table focus", "followups": ["Ada: list Table ideas"]}]}
    assert import_one_on_ones(conn, data) == (1, 0)
    o = db.last_one_on_one(conn, m)
    assert o["date"] == "2026-12-04" and o["url"] == "https://notion/1" and o["source"] == "notes"
    assert [f["text"] for f in o["followups"]] == ["old open", "Ada: list Table ideas"]

    db.set_followups(conn, o["id"], [{"text": "old open", "done": True}, {"text": "Ada: list Table ideas", "done": False}])
    data["ada"][0]["followups"].append("Khai: share roadmap")
    assert import_one_on_ones(conn, data) == (0, 1)
    o = db.last_one_on_one(conn, m)
    assert o["followups"] == [{"text": "old open", "done": True}, {"text": "Ada: list Table ideas", "done": False},
                              {"text": "Khai: share roadmap", "done": False}]
    assert len(db.list_one_on_ones(conn, m)) == 2
    assert insights.prep(conn, m, today=date(2026, 12, 6))["window"]["start"] == "2026-12-05"


def test_imported_one_on_one_joins_a_manual_one_on_the_same_day(conn):
    m = mid(conn)
    db.add_one_on_one(conn, m, "2026-12-04", "", [{"text": "typed in the app"}])
    assert import_one_on_ones(conn, {"ada": [{"date": "2026-12-04", "url": "https://notion/2", "notes": "from notes", "followups": ["x"]}]}) == (0, 1)
    [o] = db.list_one_on_ones(conn, m)
    assert o["notes"] == "from notes" and [f["text"] for f in o["followups"]] == ["typed in the app", "x"]


def test_old_one_on_ones_table_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript("""CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL DEFAULT '', github TEXT NOT NULL UNIQUE,
                           tracker_id TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, archived_at TEXT);
                         CREATE TABLE one_on_ones (id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL, date TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
                           followups TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL);
                         INSERT INTO members(name, github, created_at) VALUES ('Ada', 'ada', 'x');
                         INSERT INTO one_on_ones(member_id, date, created_at) VALUES (1, '2026-11-01', 'x');""")
    raw.commit(); raw.close()
    c = db.connect(path)
    o = db.last_one_on_one(c, 1)
    assert o["url"] == "" and o["source"] == "app" and o["edited_at"] == ""


def test_import_command_loads_side_files_before_digests(capsys):
    from team_review import cli
    c = db.connect(paths.db_path())
    db.add_member(c, "Ada", "ada")
    run = paths.runs_dir(WEEK[0])
    run.mkdir(parents=True, exist_ok=True)
    (run / "gh.json").write_text(json.dumps(quiet()))
    (run / "availability.json").write_text(json.dumps({"ada": [{"date": f"2026-11-{x}", "kind": "off"} for x in (23, 24, 25, 26)]}))
    (run / "oneonones.json").write_text(json.dumps({"ada": [{"date": "2026-11-27", "url": "https://n/3", "notes": "n", "followups": ["f"]}]}))
    assert cli.main(["import", str(run / "gh.json")]) in (0, None)
    out = capsys.readouterr().out
    assert "time away 4 entries" in out and "1:1s 1 new" in out
    assert db.digests_for_week(c, WEEK[0])[0]["flags"] == []
    assert weekly.default_oneonones_path(WEEK[0]).name == "oneonones.json"


def test_api_exposes_time_away_and_one_on_one_links(tmp_path):
    c = TestClient(create_app(tmp_path / "a.db", verify_github=False))
    m = c.post("/api/members", json={"name": "Ada", "github": "ada"}).json()["member"]["id"]
    conn = db.connect(tmp_path / "a.db")
    import_availability(conn, {"ada": [{"date": "2026-11-27", "kind": "oncall", "note": "primary"}]})
    import_one_on_ones(conn, {"ada": [{"date": "2026-11-28", "url": "https://n/4", "notes": "n", "followups": []}]})
    assert c.get(f"/api/members/{m}/day/2026-11-27").json()["away"][0]["note"] == "primary"
    assert c.get(f"/api/members/{m}/prep").json()["last"]["url"] == "https://n/4"
    assert c.get("/api/checkin").json()["rows"][0]["away"] == []


def test_edited_one_on_one_survives_reimport_and_deleted_one_stays_deleted(conn):
    m = mid(conn)
    data = {"ada": [{"date": "2026-12-04", "url": "https://notion/5", "notes": "AI notes, speakers swapped", "followups": ["Khai: wrong owner", "Ada: ship export"]}]}
    import_one_on_ones(conn, data)
    o = db.last_one_on_one(conn, m)
    db.edit_one_on_one(conn, o["id"], notes="fixed", followups=[{"text": "Ada: ship export", "done": True}])
    data["ada"][0]["followups"].append("Ada: a new item in the notes")
    assert import_one_on_ones(conn, data) == (0, 1)
    o = db.last_one_on_one(conn, m)
    assert o["notes"] == "fixed" and o["followups"] == [{"text": "Ada: ship export", "done": True}] and o["edited_at"]

    db.delete_one_on_one(conn, o["id"])
    assert import_one_on_ones(conn, data) == (0, 0) and db.list_one_on_ones(conn, m) == []


def test_api_edits_and_deletes_one_on_ones(tmp_path):
    c = TestClient(create_app(tmp_path / "a.db", verify_github=False))
    m = c.post("/api/members", json={"name": "Ada", "github": "ada"}).json()["member"]["id"]
    import_one_on_ones(db.connect(tmp_path / "a.db"), {"ada": [{"date": "2026-12-04", "url": "https://n/6", "notes": "n", "followups": ["a", "b"]}]})
    o = c.get(f"/api/members/{m}/prep").json()["one_on_ones"][0]
    c.patch(f"/api/one-on-ones/{o['id']}", json={"followups": [{"text": "a", "done": True}, {"text": "b"}]})
    assert c.get(f"/api/members/{m}/prep").json()["last"]["edited_at"] == ""  # ticking isn't an edit
    r = c.patch(f"/api/one-on-ones/{o['id']}", json={"date": "2026-12-05", "notes": "better", "followups": [{"text": "b"}]}).json()
    assert r["date"] == "2026-12-05" and r["notes"] == "better" and [f["text"] for f in r["followups"]] == ["b"] and r["edited_at"]
    assert c.patch("/api/one-on-ones/999", json={"notes": "x"}).status_code == 404
    assert c.patch(f"/api/one-on-ones/{o['id']}", json={"date": "dec 5"}).status_code == 422
    c.delete(f"/api/one-on-ones/{o['id']}")
    assert c.get(f"/api/members/{m}/prep").json()["one_on_ones"] == []
