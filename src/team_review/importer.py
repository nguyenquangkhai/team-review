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

AVAILABILITY file format (time away and invisible work, e.g. from a leave calendar, on-call schedule or
incident tool), keyed by GitHub login:
{
  "<login>": [
    {"date": "2026-12-01", "kind": "off", "note": "Annual leave"},                # whole day off
    {"date": "2026-12-02", "kind": "off", "hours": 4, "note": "Half day"},        # part of a day
    {"date": "2026-12-03", "kind": "oncall", "note": "Primary on-call"},
    {"date": "2026-12-03", "kind": "incident", "note": "SEV2: API latency", "url": "https://..."},
    {"date": "2026-12-04", "kind": "other", "note": "Interview loop, 3 h"}
  ]
}
Kinds: off, oncall, incident, other. Import it before the week's digests: a week with 3+ workdays off
drops the "No activity" and "No reviews given" flags and isn't marked to discuss.

ONEONONES file format (1:1 meeting notes, e.g. a Notion meeting-notes database), keyed by GitHub login:
{
  "<login>": [
    {"date": "2026-12-04", "url": "https://...",               # the url identifies the meeting on re-import
     "notes": "Short summary: topics, decisions, feedback given",
     "followups": ["Son: list Table improvements for next time", "Khai: ..."]}
  ]
}
Re-importing a meeting updates its notes and adds new follow-ups; follow-ups already ticked off stay ticked.
"""

import json
from datetime import date

from . import db
from .kinds import classify, compile_rules, tally

FLAG_RULES = [
    ("open ≥", "Stale PRs"),
    ("first review", "Slow first review"),
    ("lines", "Large PRs"),
    ("no reviews", "No reviews given"),
    ("No GitHub activity", "No activity"),
    ("idle", "Stale tasks"),
]

TASK_FLAGS = {"Overdue tasks", "Stuck in review", "Stale tasks"}
LEAVE_DAYS = 3                                     # workdays off that make it a leave week
LEAVE_QUIET_FLAGS = {"No activity", "No reviews given"}  # expected in a leave week, so not raised


def week_label(since: str, until: str) -> str:
    d0, d1 = date.fromisoformat(since), date.fromisoformat(until)
    end = f"{d1.day}" if d0.month == d1.month else f"{d1:%b} {d1.day}"
    return f"W{d0.isocalendar().week} ({d0:%b} {d0.day}–{end})"


KIND_WORDS = {"security": ("security fix", "security fixes"), "deps": ("dependency upgrade", "dependency upgrades"),
              "cost": ("cost saving", "cost savings")}


def kinds_note(counts: dict) -> str:
    return ", ".join(f"{n} {KIND_WORDS[k][n != 1]}" for k, n in counts.items() if n)


def tag(items: list[dict], rules) -> list[dict]:
    """Add maintenance kinds to PR items (merged or reviewed). Works on run files collected before labels were read."""
    return [{**p, "kinds": classify(p.get("title", ""), p.get("labels"), p.get("branch", ""), p.get("author", ""), rules)}
            for p in items]


def away_note(off: float, oncall: int, incidents: int) -> str:
    bits = []
    if off:
        bits.append(f"{off:g} workday{'s' * (off != 1)} off")
    if oncall:
        bits.append(f"on call {oncall} day{'s' * (oncall != 1)}")
    if incidents:
        bits.append(f"{incidents} incident{'s' * (incidents != 1)}")
    return ", ".join(bits)


def auto_summary(name: str, g: dict, tasks_done: list, attention: list, away: str = "", kinds: str = "") -> str:
    """Plain factual summary used when no agent-written summary exists (e.g. unattended runs)."""
    m = g["metrics"]
    parts = []
    if m["prs_merged"] or m["prs_opened"]:
        parts.append(f"merged {m['prs_merged']} PR{'s' * (m['prs_merged'] != 1)}" + (f" ({kinds})" if kinds else "")
                     + f" and opened {m['prs_opened']}")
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
    return first + (f" Context: {away}." if away else "") + (f" Watch: {', '.join(rest)}." if rest else "")


def import_week(conn, gh: dict, text: dict) -> list[str]:
    """Write one week's digests. Text (agent-written) overrides tracker data field by field."""
    since, until = gh["window"]["since"], gh["window"]["until"]
    label = week_label(since, until)
    text = {k.lower(): v for k, v in text.items()}
    members = {m["github"].lower(): m for m in db.list_members(conn, include_archived=True)}
    rules = compile_rules(db.get_settings(conn)["pr_kinds"])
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
        merged_items = tag(g["merged"], rules)
        reviewed_items = tag(g["reviewed"], rules)
        flags = ({lab for f in g["flags"] for key, lab in FLAG_RULES if key in f}
                 | set(tr.get("flags", [])) | set(t.get("flags", [])))
        off = sum(db.days_off(conn, m["id"], since, until).values())
        away = db.availability_between(conn, m["id"], since, until)
        oncall = len({a["date"] for a in away if a["kind"] == "oncall"})
        incidents = sum(1 for a in away if a["kind"] == "incident")
        leave_week = off >= LEAVE_DAYS
        if leave_week:
            flags -= LEAVE_QUIET_FLAGS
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
                "days_off": off, "oncall_days": oncall, "incidents": incidents,
                "kinds": tally(merged_items), "reviewed_kinds": tally(reviewed_items),
            },
            flags=sorted(flags),
            summary=t.get("summary") or auto_summary(m["name"], g, tasks_done, attention, away_note(off, oncall, incidents),
                                                        kinds_note(tally(merged_items))),
            signals=t.get("signals", [f for f in g["flags"] if not (leave_week and "No GitHub activity" in f)]),
            questions=t.get("questions", []),
            merged=[{k: p[k] for k in ("repo", "title", "url", "lines", "cycle_hours", "kinds")} for p in merged_items],
            open_prs=sorted(({"repo": p["repo"], "title": p["title"], "url": p["url"], "age_days": round(p["age_days"]),
                              "draft": p["draft"], "reviews": p["reviews_received"]} for p in g["open_prs"]),
                            key=lambda p: -p["age_days"]),
            reviewed=[{k: p.get(k) for k in ("repo", "title", "url", "author", "comments", "kinds")} for p in reviewed_items],
            tasks_done=tasks_done,
            tasks_attention=attention,
            link_url=t.get("link_url") or t.get("notion_url", ""),
            discuss=t.get("discuss", "No activity" in flags and not leave_week),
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


def by_member(conn, data: dict):
    members = {m["github"].lower(): m for m in db.list_members(conn, include_archived=True)}
    for login, items in data.items():
        m = members.get(login.lower())
        if m:
            yield m, items


def import_availability(conn, data: dict, window: tuple[str, str] | None = None) -> int:
    """Load time away. With a week `window`, each listed member's entries in that week are replaced."""
    return sum(db.put_availability(conn, m["id"], items, replace=window) for m, items in by_member(conn, data))


def import_one_on_ones(conn, data: dict, source: str = "notes") -> tuple[int, int]:
    """Load 1:1s from meeting notes. Returns (created, updated). Oldest first, so follow-ups carry forward."""
    created = updated = 0
    for m, items in by_member(conn, data):
        for o in sorted(items, key=lambda x: x["date"]):
            fus = [f if isinstance(f, str) else f.get("text", "") for f in o.get("followups", [])]
            row, new = db.upsert_imported_one_on_one(conn, m["id"], o["date"][:10], o.get("notes", "").strip(),
                                                     [f.strip() for f in fus if f.strip()], o.get("url", ""), o.get("source", source))
            if not row:  # the manager deleted this one
                continue
            created += new
            updated += not new
    return created, updated
