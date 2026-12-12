"""Read-only snapshot of the app for Cloudflare: the manager sees everything, each engineer only their own page.

`build()` writes a Worker project into ~/.team-review/publish/:
  worker.js, wrangler.jsonc   the Worker (copied from cloud/) and its config
  public/                     the UI (static/) plus `_data/`, the API responses as JSON files

The Worker serves every request itself (`run_worker_first`). It verifies the Cloudflare Access login, maps the email to
a viewer and serves `_data/<scope>/<api path>.json`. Scopes:
  m/       the manager: every endpoint the UI calls, as `team-review serve` would answer it today
  e/<id>/  engineer <id>: only their own member page, range presets, review draft and evidence, without the manager's
           private notes, suggested 1:1 questions or the "discuss" marker
  day/<id>/  one file per day, the same for both (only the day's activity, report and week summary)
Nothing else is reachable: a path outside the viewer's scope is a 404.
"""

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

from . import db, insights, paths

CLOUD = Path(__file__).parent / "cloud"
STATIC = Path(__file__).parent / "static"


def out_dir() -> Path:
    return paths.home() / "publish"


def _cycle_bounds(cycle: str) -> tuple[str, str]:
    return tuple(insights.cycle_bounds(cycle))


def _prev_cycle(cycle: str) -> str:
    y, h = cycle.split("-H")
    return f"{int(y) - 1}-H2" if h == "1" else f"{y}-H1"


def presets(person: dict, settings: dict, as_of: str) -> dict[str, tuple[str, str]]:
    """The range presets the person page offers, computed as app.js presetRange() does on `as_of`."""
    t = date.fromisoformat(as_of)
    ones = person["one_on_ones"]
    since = ones[0]["date"] if ones else (t - timedelta(days=settings["one_on_one_days"])).isoformat()
    return {"since": (since, as_of), "3m": ((t - timedelta(days=91)).isoformat(), as_of),
            "cycle": _cycle_bounds(person["cycle"]), "prev": _cycle_bounds(_prev_cycle(person["cycle"]))}


def review_cycles(cycle: str) -> list[str]:
    return [cycle, _prev_cycle(cycle), _prev_cycle(_prev_cycle(cycle))]


# ---- redaction for an engineer's own view ---------------------------------

NOTE_KINDS = {"win", "concern", "feedback", "1:1", "other"}  # the manager's private notes (`notes` table)


def _digest_for_member(g: dict) -> dict:
    return g | {"questions": [], "discuss": False}


def redact_person(p: dict) -> dict:
    return p | {"notes": [], "digests": [_digest_for_member(g) for g in p["digests"]]}


def redact_range(rg: dict) -> dict:
    return rg | {"events": [e for e in rg["events"] if e["kind"] not in NOTE_KINDS],
                 "weeks": [w | {"discuss": False} for w in rg["weeks"]]}


def redact_evidence(ev: dict) -> dict:
    items = {k: [e for e in xs if e["src"] != "Note"] for k, xs in ev["evidence"].items()}
    return ev | {"evidence": items, "thin": {k: len(xs) < 2 for k, xs in items.items()}, "counts": ev["counts"] | {"notes": 0}}


# ---- build ----------------------------------------------------------------

def _write(root: Path, rel: str, data) -> None:
    f = root / f"{rel}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str))


def _person(conn, m: dict, settings: dict) -> dict:
    cycle = settings["review_cycle"]
    mid = m["id"]
    return {"member": m, "digests": db.digests_for_member(conn, mid), "notes": db.list_notes(conn, mid),
            "goals": db.list_goals(conn, mid), "review": db.get_review(conn, mid, cycle), "cycle": cycle,
            "cycle_bounds": insights.cycle_bounds(cycle), "one_on_ones": db.list_one_on_ones(conn, mid)}


def export(conn, root: Path, as_of: str | None = None) -> dict:
    """Write every API response the UI needs into root/_data. Returns {"files": n, "members": [...]}."""
    as_of = as_of or date.today().isoformat()
    data = root / "_data"
    if data.exists():
        shutil.rmtree(data)
    settings = db.get_settings(conn)
    members = db.list_members(conn, include_archived=True)
    active = [m for m in members if m["active"]]
    public_settings = {k: settings[k] for k in ("tz", "review_cycle", "one_on_one_days", "thresholds")}
    n = 0

    def w(rel, obj):
        nonlocal n
        _write(data, rel, obj)
        n += 1

    snap = {"as_of": as_of}
    w("m/api/bootstrap", {"members": members, "weeks": db.weeks(conn), "settings": settings,
                          "snapshot": snap | {"viewer": {"role": "manager"}}})
    w("m/api/checkin", {"today": as_of, "rows": insights.checkin(conn)})
    for wk in db.weeks(conn):
        w(f"m/api/team/{wk['week']}", {"digests": db.digests_for_week(conn, wk["week"]), "notes": db.list_notes(conn, week=wk["week"])})

    for m in active:
        mid, p = m["id"], _person(conn, m, settings)
        e = f"e/{mid}/api"
        w(f"m/api/members/{mid}", p)
        w(f"{e}/members/{mid}", redact_person(p))
        w(f"m/api/members/{mid}/prep", insights.prep(conn, mid, date.fromisoformat(as_of)))
        w(f"{e}/bootstrap", {"members": [m], "weeks": [], "settings": public_settings,
                             "snapshot": snap | {"viewer": {"role": "member", "member_id": mid}}})
        first = as_of
        for start, end in set(presets(p, settings, as_of).values()):
            rg = insights.range_view(conn, mid, start, end)
            w(f"m/api/members/{mid}/range/{start}_{end}", rg)
            w(f"{e}/members/{mid}/range/{start}_{end}", redact_range(rg))
            first = min(first, start)
        for c in review_cycles(settings["review_cycle"]):
            ev = insights.evidence(conn, mid, c)
            review = db.get_review(conn, mid, c)
            w(f"m/api/members/{mid}/evidence/{c}", ev)
            w(f"{e}/members/{mid}/evidence/{c}", redact_evidence(ev))
            w(f"m/api/reviews/{mid}/{c}", review)
            w(f"{e}/reviews/{mid}/{c}", review)
        day, last = date.fromisoformat(first), date.fromisoformat(as_of)
        while day <= last:
            w(f"day/{mid}/{day.isoformat()}", insights.day_detail(conn, mid, day.isoformat()))
            day += timedelta(days=1)
    return {"files": n, "members": active}


def viewers(settings: dict, members: list[dict]) -> dict[str, str]:
    """email (lowercase) -> "manager" or the member id. Members without an email can't sign in."""
    out = {e.strip().lower(): "manager" for e in settings["publish"]["managers"] if e.strip()}
    for m in members:
        if m.get("email") and m["email"].strip().lower() not in out:
            out[m["email"].strip().lower()] = str(m["id"])
    return out


def build(conn, as_of: str | None = None) -> dict:
    """Write the Worker project. Returns a summary with the viewers and what's missing before a deploy."""
    settings = db.get_settings(conn)
    pub = settings["publish"]
    root = out_dir()
    public = root / "public"
    if public.exists():
        shutil.rmtree(public)
    (public / "static").mkdir(parents=True)
    for f in ("app.js", "style.css"):
        shutil.copy(STATIC / f, public / "static" / f)
    shutil.copy(STATIC / "index.html", public / "index.html")
    res = export(conn, public, as_of)
    shutil.copy(CLOUD / "worker.js", root / "worker.js")
    who = viewers(settings, res["members"])
    config = {
        "$schema": "node_modules/wrangler/config-schema.json",
        "name": pub["worker_name"],
        "main": "worker.js",
        "compatibility_date": "2026-12-01",
        "workers_dev": not pub["domain"],
        **({"routes": [{"pattern": pub["domain"], "custom_domain": True}]} if pub["domain"] else {}),
        "assets": {"directory": "public", "binding": "ASSETS", "run_worker_first": True},
        "vars": {"ACCESS_TEAM": pub["access_team"], "ACCESS_AUD": pub["access_aud"], "VIEWERS": who},
    }
    (root / "wrangler.jsonc").write_text("// Generated by `team-review publish`; edits are overwritten.\n" + json.dumps(config, indent=2))
    missing = []
    if not pub["managers"]:
        missing.append("your email: team-review setup --publish-managers you@example.com")
    if not pub["access_team"] or not pub["access_aud"]:
        missing.append("the Cloudflare Access team and application AUD: team-review setup --access-team TEAM --access-aud AUD")
    no_email = [m["name"] for m in res["members"] if not m.get("email")]
    return {"dir": str(root), "files": res["files"], "viewers": who, "no_email": no_email, "missing": missing}
