"""One week's collection: GitHub activity plus tracker tasks, written to the run directory."""

import json
from pathlib import Path

from . import db, paths
from .collect import collect
from .trackers import NotConfigured, TrackerError, fetch_tasks


def run_collect(conn, since: str, until: str) -> dict:
    """GitHub (required) + tracker tasks (best effort). Raises CollectError if GitHub fails."""
    members = db.list_members(conn)
    settings = db.get_settings(conn)
    out = collect(members, settings, since, until)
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


def save(data: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return path


def default_gh_path(since: str) -> Path:
    return paths.runs_dir(since) / "gh.json"


def default_text_path(since: str) -> Path:
    return paths.runs_dir(since) / "text.json"
