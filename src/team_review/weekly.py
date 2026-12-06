"""One week's collection: GitHub activity plus tracker tasks, written to the run directory."""

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from . import db, paths
from .collect import bounds, collect, fetch_all, summarize_week
from .importer import import_availability, import_one_on_ones, import_reports, import_week
from .trackers import NotConfigured, TrackerError, fetch_tasks


def run_collect(conn, since: str, until: str) -> dict:
    """GitHub (required) + tracker tasks (best effort). Raises CollectError if GitHub fails."""
    members = db.list_members(conn)
    settings = db.get_settings(conn)
    return add_tasks(collect(members, settings, since, until), settings, members, since, until)


def add_tasks(out: dict, settings: dict, members: list[dict], since: str, until: str) -> dict:
    try:
        tasks, status = fetch_tasks(settings, members, since, until)
        out["tasks_status"] = {"ok": True, "source": settings["tasks"]["source"], "message": status}
    except NotConfigured as e:
        tasks = {}
        out["tasks_status"] = {"ok": False, "source": settings["tasks"]["source"], "message": f"skipped: {e}",
                               "agent_should_fetch": settings["tasks"]["source"] not in ("none", "github")}
    except TrackerError as e:
        tasks = {}
        out["tasks_status"] = {"ok": False, "source": settings["tasks"]["source"], "message": f"error: {e}",
                               "agent_should_fetch": True}
    for login, eng in out["engineers"].items():
        eng["tasks"] = tasks.get(login)
    return out


def cycle_start(cycle: str) -> date:
    """2026-H2 -> 2026-07-01."""
    year, half = cycle.split("-H")
    return date(int(year), 1 if half == "1" else 7, 1)


def weeks_between(start: date, end: date) -> list[tuple[str, str]]:
    """Monday–Sunday weeks from the week containing `start` through the last week that ends on or before `end`."""
    mon = start - timedelta(days=start.weekday())
    out = []
    while mon + timedelta(days=6) <= end:
        out.append((mon.isoformat(), (mon + timedelta(days=6)).isoformat()))
        mon += timedelta(days=7)
    return out


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def has_daily(gh: dict) -> bool:
    return bool(gh) and all("daily" in e for e in gh.get("engineers", {}).values())


def backfill(conn, start: date, end: date, refetch: bool = False, log: Callable[[str], None] = print) -> list[dict]:
    """Collect and import every week in [start, end].

    Weeks whose gh.json already has daily counts are re-imported from disk (keeping text.json and
    reports.json); the rest are collected from GitHub in one pass and split into weeks.
    Raises CollectError if GitHub fails.
    """
    members = db.list_members(conn)
    settings = db.get_settings(conn)
    weeks = weeks_between(start, end)
    todo = [w for w in weeks if refetch or not has_daily(load_json(default_gh_path(w[0])))]
    prs = issues = None
    if todo:
        log(f"Fetching GitHub activity since {todo[0][0]} for {len(todo)} week(s)...")
        prs, issues = fetch_all(settings, bounds(settings, todo[0][0], todo[0][1])[0])
    results = []
    for since, until in weeks:
        if (since, until) in todo:
            gh = add_tasks(summarize_week(members, settings, prs, issues, since, until), settings, members, since, until)
            save(gh, default_gh_path(since))
            source = "github"
        else:
            gh, source = load_json(default_gh_path(since)), "disk"
        text = load_json(default_text_path(since))
        extras = import_extras(conn, since, until)
        names = import_week(conn, gh, text)
        reports = extras["reports"]
        tasks = gh.get("tasks_status", {})
        results.append({"week": since, "until": until, "source": source, "members": len(names), "text": bool(text),
                        "reports": reports, "tasks": tasks.get("message", ""), "agent_should_fetch": bool(tasks.get("agent_should_fetch"))
                        and not any("tasks_done" in v for v in (text or {}).values() if isinstance(v, dict))})
        log(f"  {since}..{until}  {source:<6}  {len(names)} members  text.json {'yes' if text else 'no '}  reports {reports}")
    return results


def import_extras(conn, since: str, until: str) -> dict:
    """Load a week's agent-written side files: daily reports, time away and 1:1 notes.
    Run it before import_week, so leave weeks don't raise activity flags."""
    out = {"reports": 0, "availability": 0, "one_on_ones": (0, 0)}
    if (p := default_reports_path(since)).exists():
        out["reports"] = import_reports(conn, load_json(p))
    if (p := default_availability_path(since)).exists():
        out["availability"] = import_availability(conn, load_json(p), (since, until))
    if (p := default_oneonones_path(since)).exists():
        out["one_on_ones"] = import_one_on_ones(conn, load_json(p))
    return out


def describe_extras(x: dict) -> str:
    bits = []
    if x["reports"]:
        bits.append(f"daily reports {x['reports']} days")
    if x["availability"]:
        bits.append(f"time away {x['availability']} entries")
    if any(x["one_on_ones"]):
        bits.append(f"1:1s {x['one_on_ones'][0]} new, {x['one_on_ones'][1]} updated")
    return ", ".join(bits)


def save(data: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return path


def default_gh_path(since: str) -> Path:
    return paths.runs_dir(since) / "gh.json"


def default_text_path(since: str) -> Path:
    return paths.runs_dir(since) / "text.json"


def default_reports_path(since: str) -> Path:
    return paths.runs_dir(since) / "reports.json"


def default_availability_path(since: str) -> Path:
    return paths.runs_dir(since) / "availability.json"


def default_oneonones_path(since: str) -> Path:
    return paths.runs_dir(since) / "oneonones.json"
