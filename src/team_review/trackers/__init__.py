"""Task-tracker adapters: read each member's tasks for a week and classify them.

Every adapter returns normalized tasks:
  {"assignee": <tracker user id>, "name": str, "url": str,
   "state": "done" | "review" | "open", "due": "YYYY-MM-DD" | None,
   "completed": ISO datetime | None, "updated": ISO datetime}

Tokens come from environment variables (or ~/.team-review/.env), never from the database.
"""

import json
import os
import urllib.error
import urllib.request
from datetime import date

from .. import paths


class TrackerError(RuntimeError):
    pass


class NotConfigured(TrackerError):
    """The adapter lacks a token or required config; the agent may fetch tasks another way."""


def http_json(method: str, url: str, headers: dict, body: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Accept": "application/json", "Content-Type": "application/json",
                                          "User-Agent": "team-review", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise TrackerError(f"{method} {url.split('?')[0]} -> HTTP {e.code}: {detail}") from None
    except urllib.error.URLError as e:
        raise TrackerError(f"Can't reach {url.split('/')[2]}: {e.reason}") from None


def env(name: str) -> str:
    paths.load_env()
    v = os.environ.get(name, "")
    if not v:
        raise NotConfigured(f"{name} is not set (export it, or add it to {paths.env_file()})")
    return v


def need(config: dict, *keys: str) -> None:
    missing = [k for k in keys if not config.get(k)]
    if missing:
        raise NotConfigured(f"tasks.config is missing {', '.join(missing)}: team-review setup --tasks-config '{{...}}'")


def _day(s: str | None) -> date | None:
    if not s:
        return None
    return date.fromisoformat(s[:10])


def classify(tasks: list[dict], since: date, until: date, today: date, th: dict) -> dict[str, dict]:
    """Group normalized tasks by assignee into done-in-window and needs-attention, plus flags."""
    out: dict[str, dict] = {}
    rank = {"due": 0, "in review since": 1, "untouched since": 2}
    for t in tasks:
        a = out.setdefault(t["assignee"], {"tasks_done": [], "tasks_attention": [], "flags": set()})
        item = {"name": t["name"], "url": t["url"]}
        if t["state"] == "done":
            c = _day(t.get("completed")) or _day(t.get("updated"))
            if c and since <= c <= until:
                a["tasks_done"].append({**item, "date": c.isoformat()})
            continue
        due, upd = _day(t.get("due")), _day(t.get("updated"))
        idle = (today - upd).days if upd else 0
        why = None
        if due and due < today:
            why = f"due {due.isoformat()}"; a["flags"].add("Overdue tasks")
        if t["state"] == "review" and idle >= th.get("stuck_review_days", 7):
            why = why or f"in review since {upd.isoformat()}"; a["flags"].add("Stuck in review")
        elif idle >= th.get("stale_task_days", 14):
            why = why or f"untouched since {upd.isoformat()}"; a["flags"].add("Stale tasks")
        if why:
            a["tasks_attention"].append({**item, "why": why})
    for a in out.values():
        a["tasks_attention"].sort(key=lambda x: rank.get(x["why"].rsplit(" ", 1)[0], 9))
        a["tasks_attention"] = a["tasks_attention"][:15]
        a["flags"] = sorted(a["flags"])
    return out


def adapter(source: str):
    from . import jira, linear, notion
    return {"notion": notion.fetch, "jira": jira.fetch, "linear": linear.fetch}.get(source)


def fetch_tasks(settings: dict, members: list[dict], since: str, until: str, today: date | None = None) -> tuple[dict, str]:
    """Return ({github_login: {tasks_done, tasks_attention, flags}}, status message)."""
    src = settings["tasks"]["source"]
    fn = adapter(src)
    if fn is None:
        return {}, {"none": "no task tracker configured", "github": "tasks are GitHub issues (already collected)",
                    "other": "tracker 'other': the agent reads it using tasks.notes"}.get(src, f"unknown tracker {src!r}")
    ids = {m["tracker_id"]: m["github"] for m in members if m.get("tracker_id")}
    if not ids:
        raise NotConfigured("no member has a tracker id: team-review member edit <login> --tracker-id <id>")
    tasks = fn(settings["tasks"]["config"], list(ids), since, until)
    by_id = classify(tasks, date.fromisoformat(since), date.fromisoformat(until), today or date.today(), settings["thresholds"])
    by_login = {ids[i]: v for i, v in by_id.items() if i in ids}
    return by_login, f"{src}: {len(tasks)} tasks read for {len(by_login)} of {len(ids)} members"


