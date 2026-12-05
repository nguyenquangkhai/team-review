"""Turn collector output + a hand-written text file into weekly digests in the database.

TEXT file format, keyed by GitHub login (case-insensitive):
{
  "<login>": {
    "summary": "2-4 sentences",
    "signals": ["..."], "questions": ["..."],
    "discuss": true,                       # only applied when the digest is first created
    "link_url": "https://...",             # optional: a page with more detail (tracker, doc)
    "tasks_done": [{"name": "...", "url": "https://..."}],
    "tasks_attention": [{"name": "...", "url": "https://...", "why": "in review since Nov 18"}],
    "flags": ["Overdue tasks", "Stuck in review"]   # extra flags from task-tracker checks
  }
}
Any field left out falls back to what `collect` gathered: tracker tasks and flags, the
GitHub flags as signals, and an automatic factual summary. Give done tasks a "date" (YYYY-MM-DD,
when they were completed) so they show on the right day of the activity calendar.

REPORTS file format (daily reports, e.g. from Notion), keyed by GitHub login:
{
  "<login>": [
    {"date": "2026-12-01", "status": "Done", "url": "https://...",          # status only is fine (backfill)
     "new_items": ["Paired with Jordan on the migration script"],          # only what GitHub/tracker don't show
     "blocked": ["Waiting on staging DB access"],
     "topics": ["staging db access", "engine v3 migration"],              # short, stable keys for repeat detection
     "restated": 3, "total": 5}                                            # lines that repeat GitHub/tracker data, all lines
  ]
}
A status-only entry keeps text imported earlier for that day.
"""

import json
from datetime import date

from . import db

FLAG_RULES = [
    ("open ≥", "Stale PRs"),
    ("first review", "Slow first review"),
    ("lines", "Large PRs"),
    ("no reviews", "No reviews given"),
    ("No GitHub activity", "No activity"),
    ("idle", "Stale tasks"),
]

TASK_FLAGS = {"Overdue tasks", "Stuck in review", "Stale tasks"}


def week_label(since: str, until: str) -> str:
    d0, d1 = date.fromisoformat(since), date.fromisoformat(until)
    end = f"{d1.day}" if d0.month == d1.month else f"{d1:%b} {d1.day}"
    return f"W{d0.isocalendar().week} ({d0:%b} {d0.day}–{end})"


def auto_summary(name: str, g: dict, tasks_done: list, attention: list) -> str:
    """Plain factual summary used when no agent-written summary exists (e.g. unattended runs)."""
    m = g["metrics"]
    parts = []
    if m["prs_merged"] or m["prs_opened"]:
        parts.append(f"merged {m['prs_merged']} PR{'s' * (m['prs_merged'] != 1)} and opened {m['prs_opened']}")
    if m["reviews_given"]:
        parts.append(f"gave {m['reviews_given']} review{'s' * (m['reviews_given'] != 1)} on {m['prs_reviewed']} PR{'s' * (m['prs_reviewed'] != 1)}")
    done = len(tasks_done) + m["issues_closed"]
    if done:
        parts.append(f"finished {done} task{'s' * (done != 1)}")
    first = f"{name} " + (", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]) + "." if parts \
        else f"No activity from {name} in the tracked repos or tracker this week."
    rest = []
    if m["prs_stale"]:
        rest.append(f"{m['prs_stale']} PR{'s' * (m['prs_stale'] != 1)} open for a while")
    if attention:
        rest.append(f"{len(attention)} task{'s' * (len(attention) != 1)} needing attention")
    return first + (f" Watch: {', '.join(rest)}." if rest else "")


def import_week(conn, gh: dict, text: dict) -> list[str]:
    """Write one week's digests. Text (agent-written) overrides tracker data field by field."""
    since, until = gh["window"]["since"], gh["window"]["until"]
    label = week_label(since, until)
    text = {k.lower(): v for k, v in text.items()}
    members = {m["github"].lower(): m for m in db.list_members(conn, include_archived=True)}
    done = []
    for login, g in gh["engineers"].items():
        m = members.get(login.lower())
        if not m:
            continue
        t = text.get(login.lower(), {})
        tr = g.get("tasks") or {}
        tasks_done = t.get("tasks_done", tr.get("tasks_done", []))
        attention = t.get("tasks_attention", tr.get("tasks_attention", []))
        if not t.get("summary") and not tr:  # automatic re-run without tracker data: keep what the agent supplied
            prev = conn.execute("SELECT tasks_done, tasks_attention, flags FROM digests WHERE member_id = ? AND week = ? AND prose_source = 'agent'",
                                (m["id"], since)).fetchone()
            if prev:
                tasks_done = tasks_done or json.loads(prev["tasks_done"])
                attention = attention or json.loads(prev["tasks_attention"])
                tr = {"flags": [f for f in json.loads(prev["flags"]) if f in TASK_FLAGS]}
        mt = g["metrics"]
        flags = ({lab for f in g["flags"] for key, lab in FLAG_RULES if key in f}
                 | set(tr.get("flags", [])) | set(t.get("flags", [])))
        db.upsert_digest(
            conn, m["id"], since, until, label, prose_source="agent" if t.get("summary") else "auto",
            metrics={
                "prs_merged": mt["prs_merged"], "prs_opened": mt["prs_opened"], "prs_open": mt["prs_open_now"],
                "prs_stale": mt["prs_stale"], "reviews": mt["reviews_given"], "prs_reviewed": mt["prs_reviewed"],
                "review_comments": mt["review_comments"], "issues_closed": mt["issues_closed"],
                "issues_open": mt["issues_open"], "tasks_done": len(tasks_done),
                "overdue_tasks": sum(1 for a in attention if a.get("why", "").startswith("due")),
                "avg_cycle_hours": mt["avg_cycle_hours"], "avg_first_review_hours": mt["avg_first_review_hours"],
                "median_pr_lines": mt["median_pr_lines"],
            },
            flags=sorted(flags),
            summary=t.get("summary") or auto_summary(m["name"], g, tasks_done, attention),
            signals=t.get("signals", g["flags"]),
            questions=t.get("questions", []),
            merged=[{k: p[k] for k in ("repo", "title", "url", "lines", "cycle_hours")} for p in g["merged"]],
            open_prs=sorted(({"repo": p["repo"], "title": p["title"], "url": p["url"], "age_days": round(p["age_days"]),
                              "draft": p["draft"], "reviews": p["reviews_received"]} for p in g["open_prs"]),
                            key=lambda p: -p["age_days"]),
            reviewed=[{k: p.get(k) for k in ("repo", "title", "url", "author", "comments")} for p in g["reviewed"]],
            tasks_done=tasks_done,
            tasks_attention=attention,
            link_url=t.get("link_url") or t.get("notion_url", ""),
            discuss=t.get("discuss", "No activity" in flags),
        )
        db.put_week_activity(conn, m["id"], since, until, g.get("daily", {}), tasks_done, g.get("areas", {}))
        done.append(m["name"])
    return done


def import_reports(conn, data: dict) -> int:
    """Load daily reports. Returns how many days were written."""
    members = {m["github"].lower(): m for m in db.list_members(conn, include_archived=True)}
    n = 0
    for login, days in data.items():
        m = members.get(login.lower())
        if not m:
            continue
        for d in days:
            text = {k: d[k] for k in db.REPORT_TEXT_FIELDS if k in d}
            if "new" in d and "new_items" not in text:
                text["new_items"] = d["new"]
            db.put_report(conn, m["id"], d["date"], d.get("status", ""), d.get("url", ""), **text)
            n += 1
    return n
