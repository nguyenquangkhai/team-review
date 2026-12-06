"""Maintenance tags on PRs: security fixes, dependency upgrades, cost savings."""

from datetime import date

import pytest

from team_review import collect, db, insights
from team_review.importer import import_week
from team_review.kinds import classify, compile_rules, tally

from .test_cycle import gh

WEEK = ("2026-11-23", "2026-11-29")


@pytest.mark.parametrize("title,labels,branch,author,want", [
    ("chore(deps): bump axios from 1.6.0 to 1.7.4", [], "dependabot/npm_and_yarn/axios-1.7.4", "dependabot[bot]", ["deps"]),
    ("Feat/upgrade to nestjs 12", [], "", "", ["deps"]),
    ("upgrade nextjs version to fix cve issues", [], "", "", ["security", "deps"]),
    ("resolve dependabot chatbox FE", [], "", "", ["security", "deps"]),
    ("fix: sanitize html in widget preview", [], "", "", ["security"]),
    ("Reduce CloudWatch log volume for workers", [], "", "", ["cost"]),
    ("Anything at all", ["Security"], "", "", ["security"]),
    ("Anything at all", [], "finops/rightsizing", "", ["cost"]),
    ("chore(main): release 1.4.0", [], "release-please--branches--main", "", []),
    ("bump the chatbot frontend version", [], "", "", []),
    ("upgrade i18next", [], "", "", []),
    ("clear dependent select", [], "", "", []),
    ("inject curated JS libraries", [], "", "", []),
    ("reduce render cost of the table", [], "", "", []),
])
def test_classify(title, labels, branch, author, want):
    assert classify(title, labels, branch, author) == want


def test_team_patterns_extend_the_defaults():
    rules = compile_rules({"security": ["pentest"]})
    assert classify("Fix pentest finding #12", rules=rules) == ["security"]
    assert classify("Fix pentest finding #12") == []


def test_collect_keeps_labels_and_branch():
    assert "headRefName" in collect.PR_NODE and "labels(first: 10)" in collect.PR_NODE


def merged_week(since=WEEK[0], until=WEEK[1]):
    g = gh(since, until)
    e = g["engineers"]["ada"]
    e["merged"] = [
        {"repo": "api", "title": "chore(deps): bump axios to 1.7.4", "url": "https://gh/1", "lines": 4, "cycle_hours": 2,
         "labels": ["dependencies"], "branch": "dependabot/npm/axios"},
        {"repo": "api", "title": "Fix XSS in preview", "url": "https://gh/2", "lines": 30, "cycle_hours": 5},
        {"repo": "api", "title": "Add export button", "url": "https://gh/3", "lines": 90, "cycle_hours": 8},
    ]
    e["metrics"]["prs_merged"] = 3
    e["reviewed"] = [{"repo": "web", "title": "Cut idle worker cost", "url": "https://gh/4", "author": "bob", "comments": 1}]
    return g


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "k.db")
    db.add_member(c, "Ada", "ada")
    return c


def test_import_tags_items_counts_them_and_mentions_them(conn):
    import_week(conn, merged_week(), {})
    d = db.digests_for_week(conn, WEEK[0])[0]
    assert [p["kinds"] for p in d["merged"]] == [["deps"], ["security"], []]
    assert d["reviewed"][0]["kinds"] == ["cost"]
    assert d["metrics"]["kinds"] == {"security": 1, "deps": 1, "cost": 0}
    assert d["metrics"]["reviewed_kinds"] == {"security": 0, "deps": 0, "cost": 1}
    assert "(1 security fix, 1 dependency upgrade)" in d["summary"]
    assert tally(d["merged"])["deps"] == 1


def test_setting_patterns_apply_on_import(conn):
    db.put_settings(conn, {"pr_kinds": {"cost": ["export button"]}})
    import_week(conn, merged_week(), {})
    assert db.digests_for_week(conn, WEEK[0])[0]["merged"][2]["kinds"] == ["cost"]


def test_range_prep_and_evidence_show_maintenance(conn):
    import_week(conn, merged_week(), {})
    mid = db.list_members(conn)[0]["id"]
    rg = insights.range_view(conn, mid, *WEEK)
    assert [p["url"] for p in rg["maintenance"]["merged"]] == ["https://gh/1", "https://gh/2"]
    assert rg["maintenance"]["review_counts"]["cost"] == 1 and rg["weeks"][0]["kinds"]["security"] == 1
    assert len(insights.prep(conn, mid, today=date(2026, 11, 30))["maintenance"]["merged"]) == 2

    ev = insights.evidence(conn, mid, "2026-H2")
    q = [e for e in ev["evidence"]["quality"] if e["src"] == "Maintenance"]
    assert q[0]["text"] == "Merged 1 security fix, 1 dependency upgrade."
    assert {e["url"] for e in q[1:]} == {"https://gh/1", "https://gh/2"}
    assert not any(e["src"] == "Maintenance" for e in ev["evidence"]["impact"])   # reviewing cost work isn't their cost saving


def test_setup_flag_validates_patterns(capsys):
    from team_review import cli, paths
    db.connect(paths.db_path())
    assert cli.main(["setup", "--pr-kinds", '{"security": "pentest"}']) in (0, None)
    assert db.get_settings(db.connect(paths.db_path()))["pr_kinds"] == {"security": ["pentest"]}
    for bad in ('{"perf": ["x"]}', '{"cost": ["("]}', "[1]"):
        with pytest.raises(SystemExit):
            cli.main(["setup", "--pr-kinds", bad])
