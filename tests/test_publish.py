"""Published read-only copy: an engineer's files hold only their own page, without the manager's private notes."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from team_review import db, publish
from team_review.cli import main
from team_review.importer import import_week

from .test_cycle import gh

AS_OF = "2026-12-10"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "p.db")
    db.put_settings(c, {"review_cycle": "2026-H2", "tz": "+07:00"})
    ada = db.add_member(c, "Ada", "ada", email="Ada@Acme.io")
    db.add_member(c, "Bob", "bob")
    import_week(c, gh("2026-11-30", "2026-12-06", daily={"2026-12-01": {"merged": 1, "opened": 0, "reviews": 3}}),
                {"ada": {"summary": "Shipped the export.", "questions": ["SECRET-QUESTION?"], "discuss": True}})
    db.add_note(c, ada["id"], "concern", "SECRET-CONCERN", "2026-12-02", "2026-11-30")
    db.add_goal(c, ada["id"], "Lead the export rewrite")
    db.add_one_on_one(c, ada["id"], "2026-12-03", "Talked about the export", [{"text": "Ada: write the RFC", "done": False}])
    db.put_review(c, ada["id"], "2026-H2", {"impact": {"level": "Meets", "text": "Solid half."}})
    return c


def files(root: Path, scope: str) -> dict[str, str]:
    base = root / "_data" / scope
    return {str(f.relative_to(base)): f.read_text() for f in base.rglob("*.json")}


def test_engineer_scope_hides_private_notes_questions_and_discuss(conn, tmp_path):
    publish.export(conn, tmp_path, AS_OF)
    ada = db.list_members(conn)[0]["id"]
    mine = files(tmp_path, f"e/{ada}")
    blob = "\n".join(mine.values())
    assert "SECRET-CONCERN" not in blob and "SECRET-QUESTION" not in blob
    assert '"discuss":true' not in blob
    assert "Shipped the export." in blob and "Lead the export rewrite" in blob and "Ada: write the RFC" in blob and "Solid half." in blob
    # only their own member id appears in paths
    assert all(f"/{ada}" in p or p == "api/bootstrap.json" for p in mine)
    boot = json.loads(mine["api/bootstrap.json"])
    assert [m["name"] for m in boot["members"]] == ["Ada"] and boot["snapshot"]["viewer"] == {"role": "member", "member_id": ada}
    assert "tasks" not in boot["settings"]

    manager = "\n".join(files(tmp_path, "m").values())
    assert "SECRET-CONCERN" in manager and "SECRET-QUESTION" in manager


def test_export_covers_every_range_preset_and_review_cycle(conn, tmp_path):
    publish.export(conn, tmp_path, AS_OF)
    ada = db.list_members(conn)[0]
    person = json.loads((tmp_path / f"_data/m/api/members/{ada['id']}.json").read_text())
    for start, end in publish.presets(person, db.get_settings(conn), AS_OF).values():
        assert (tmp_path / f"_data/e/{ada['id']}/api/members/{ada['id']}/range/{start}_{end}.json").exists()
    # "since last 1:1" starts at the 1:1 date, as app.js does
    assert publish.presets(person, db.get_settings(conn), AS_OF)["since"] == ("2026-12-03", AS_OF)
    for c in ("2026-H2", "2026-H1", "2025-H2"):
        assert (tmp_path / f"_data/e/{ada['id']}/api/members/{ada['id']}/evidence/{c}.json").exists()
        assert (tmp_path / f"_data/e/{ada['id']}/api/reviews/{ada['id']}/{c}.json").exists()
    assert (tmp_path / f"_data/day/{ada['id']}/2026-12-01.json").exists()
    assert not (tmp_path / f"_data/e/{ada['id']}/api/members/{ada['id']}/prep.json").exists()


def test_viewers_map_lowercased_emails_and_managers_win(conn):
    db.put_settings(conn, {"publish": db.get_settings(conn)["publish"] | {"managers": ["boss@acme.io"]}})
    ms = db.list_members(conn)
    assert publish.viewers(db.get_settings(conn), ms) == {"boss@acme.io": "manager", "ada@acme.io": str(ms[0]["id"])}


def test_cli_setup_and_publish_build(conn, tmp_path, capsys, monkeypatch):
    dbp = str(tmp_path / "p.db")
    main(["--db", dbp, "setup", "--publish-managers", "Boss@Acme.io", "--access-team", "acme", "--access-aud", "aud123"])
    main(["--db", dbp, "member", "edit", "bob", "--email", "bob@acme.io"])
    capsys.readouterr()
    main(["--db", dbp, "publish"])
    out = capsys.readouterr().out
    assert "3 people can sign in" in out and "Missing" not in out
    cfg = (publish.out_dir() / "wrangler.jsonc").read_text().split("\n", 1)[1]
    vars_ = json.loads(cfg)["vars"]
    assert vars_["ACCESS_TEAM"] == "acme" and vars_["VIEWERS"]["boss@acme.io"] == "manager"
    assert (publish.out_dir() / "public/static/app.js").exists() and (publish.out_dir() / "worker.js").exists()
    assert json.loads(cfg)["workers_dev"] is True and "routes" not in json.loads(cfg)
    main(["--db", dbp, "setup", "--publish-domain", "team.acme.io"])
    main(["--db", dbp, "publish"])
    cfg = json.loads((publish.out_dir() / "wrangler.jsonc").read_text().split("\n", 1)[1])
    assert cfg["workers_dev"] is False and cfg["routes"] == [{"pattern": "team.acme.io", "custom_domain": True}]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_worker_scopes_paths(tmp_path):
    """The Worker's dataPath() keeps an engineer inside their own files."""
    src = (Path(publish.__file__).parent / "cloud" / "worker.js").read_text().replace("export default", "const _w =")
    script = src + """
const t = (u, v) => dataPath(new URL("https://x" + u), v);
console.log(JSON.stringify([
  t("/api/members/3", "3"), t("/api/members/4", "3"), t("/api/members/4", "manager"),
  t("/api/members/3/day/2026-12-01", "3"), t("/api/members/4/day/2026-12-01", "3"),
  t("/api/members/3/range?start=2026-07-01&end=2026-12-31", "3"), t("/api/members/3/range?start=../x&end=1", "3"),
  t("/api/members/3/evidence?cycle=2026-H2", "3"), t("/api/checkin", "3"), t("/api/../_data/m/api/checkin", "3"),
]));"""
    f = tmp_path / "w.mjs"; f.write_text(script)
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert out == ["e/3/api/members/3", None, "m/api/members/4", "day/3/2026-12-01", None,
                   "e/3/api/members/3/range/2026-07-01_2026-12-31", None, "e/3/api/members/3/evidence/2026-H2",
                   "e/3/api/checkin", None]
