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
"""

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


def week_label(since: str, until: str) -> str:
    d0, d1 = date.fromisoformat(since), date.fromisoformat(until)
    end = f"{d1.day}" if d0.month == d1.month else f"{d1:%b} {d1.day}"
    return f"W{d0.isocalendar().week} ({d0:%b} {d0.day}–{end})"


def import_week(conn, gh: dict, text: dict) -> list[str]:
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
        mt = g["metrics"]
        flags = {lab for f in g["flags"] for key, lab in FLAG_RULES if key in f} | set(t.get("flags", []))
        db.upsert_digest(
            conn, m["id"], since, until, label,
            metrics={
                "prs_merged": mt["prs_merged"], "prs_opened": mt["prs_opened"], "prs_open": mt["prs_open_now"],
                "prs_stale": mt["prs_stale"], "reviews": mt["reviews_given"], "prs_reviewed": mt["prs_reviewed"],
                "review_comments": mt["review_comments"], "issues_closed": mt["issues_closed"],
                "issues_open": mt["issues_open"], "tasks_done": len(t.get("tasks_done", [])),
                "overdue_tasks": sum(1 for a in t.get("tasks_attention", []) if "due" in a.get("why", "")),
                "avg_cycle_hours": mt["avg_cycle_hours"], "avg_first_review_hours": mt["avg_first_review_hours"],
                "median_pr_lines": mt["median_pr_lines"],
            },
            flags=sorted(flags),
            summary=t.get("summary", ""),
            signals=t.get("signals", []),
            questions=t.get("questions", []),
            merged=[{k: p[k] for k in ("repo", "title", "url", "lines", "cycle_hours")} for p in g["merged"]],
            open_prs=sorted(({"repo": p["repo"], "title": p["title"], "url": p["url"], "age_days": round(p["age_days"]),
                              "draft": p["draft"], "reviews": p["reviews_received"]} for p in g["open_prs"]),
                            key=lambda p: -p["age_days"]),
            reviewed=[{k: p.get(k) for k in ("repo", "title", "url", "author", "comments")} for p in g["reviewed"]],
            tasks_done=t.get("tasks_done", []),
            tasks_attention=t.get("tasks_attention", []),
            link_url=t.get("link_url") or t.get("notion_url", ""),
            discuss=t.get("discuss", False),
        )
        done.append(m["name"])
    return done
