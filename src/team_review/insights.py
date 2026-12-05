"""Read-side views built from stored data: a person's range, 1:1 prep, the team check-in, review evidence.

Everything here compares a person only with their own history. Nothing ranks people against each other.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta

from . import db
from .weekly import cycle_start

OFF = "Non Working Day"
TASK_NOTE_KINDS = {"win": "Win", "concern": "Concern", "feedback": "Feedback given", "1:1": "1:1", "other": "Note"}


def d(s: str) -> date:
    return date.fromisoformat(s[:10])


def cycle_bounds(cycle: str) -> tuple[str, str]:
    start = cycle_start(cycle)
    end = date(start.year, 6, 30) if start.month == 1 else date(start.year, 12, 31)
    return start.isoformat(), end.isoformat()


def median(xs: list[float]) -> float:
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else 0


def workdays(start: date, end: date) -> int:
    return sum(1 for i in range((end - start).days + 1) if (start + timedelta(days=i)).weekday() < 5)


# ---- daily reports --------------------------------------------------------

def repeats(reports: list[dict], min_days: int) -> list[dict]:
    """Topics that show up in at least `min_days` reports: the same work (or blocker) dragging on."""
    seen: dict[str, list[str]] = defaultdict(list)
    blocked_topics = set()
    for r in reports:
        for t in set(r["topics"]):
            seen[t].append(r["date"])
        if r["blocked"]:
            blocked_topics |= set(r["topics"])
    out = [{"topic": t, "days": len(ds), "first": min(ds), "last": max(ds), "blocked": t in blocked_topics}
           for t, ds in seen.items() if len(ds) >= min_days]
    return sorted(out, key=lambda x: (-x["days"], x["topic"]))


def overlap(reports: list[dict]) -> dict:
    """How much of the report text restates GitHub/tracker activity (already counted elsewhere)."""
    total = sum(r["total"] for r in reports if r["has_text"])
    restated = sum(r["restated"] for r in reports if r["has_text"])
    return {"restated": restated, "total": total, "ratio": round(restated / total, 2) if total else None}


def blocked_items(reports: list[dict]) -> list[dict]:
    c: Counter = Counter()
    last: dict[str, str] = {}
    for r in reports:
        for b in r["blocked"]:
            c[b] += 1
            last[b] = max(last.get(b, ""), r["date"])
    return [{"text": t, "days": n, "last": last[t]} for t, n in c.most_common()]


# ---- a person's range -----------------------------------------------------

def range_view(conn, member_id: int, start: str, end: str) -> dict:
    s = db.get_settings(conn)
    min_days = int(s["thresholds"]["repeat_report_days"])
    acts = {a["date"]: a for a in db.daily_activity(conn, member_id, start, end)}
    reports = db.reports_between(conn, member_id, start, end)
    rep = {r["date"]: r for r in reports}
    reps = repeats(reports, min_days)
    repeat_topics = {r["topic"] for r in reps}

    days = []
    day, last = d(start), d(end)
    while day <= last:
        k = day.isoformat()
        a, r = acts.get(k, {}), rep.get(k)
        days.append({"date": k, "weekday": day.weekday(), "merged": a.get("merged", 0), "reviews": a.get("reviews", 0),
                     "tasks": a.get("tasks_done", 0), "opened": a.get("opened", 0),
                     "report": r["status"] if r else None, "off": bool(r and r["status"] == OFF),
                     "blocked": bool(r and r["blocked"]), "repeat": bool(r and repeat_topics & set(r["topics"]))})
        day += timedelta(days=1)

    first_monday = (d(start) - timedelta(days=d(start).weekday())).isoformat()  # include a week the range starts inside
    digests = db.digests_between(conn, member_id, first_monday, end)
    weeks = [{"week": g["week"], "label": g["label"], "merged": g["metrics"].get("prs_merged", 0),
              "reviews": g["metrics"].get("reviews", 0),
              "tasks": g["metrics"].get("tasks_done", 0) + g["metrics"].get("issues_closed", 0),
              "cycle_hours": g["metrics"].get("avg_cycle_hours"), "first_review_hours": g["metrics"].get("avg_first_review_hours"),
              "flags": g["flags"], "discuss": g["discuss"], "summary": g["summary"]} for g in digests]

    months: dict[str, Counter] = defaultdict(Counter)
    for a in db.repo_activity(conn, member_id, start, end):
        months[a["repo"]][a["week"][:7]] += a["authored"] + a["reviewed"]
    month_keys = sorted({m for c in months.values() for m in c})
    areas = sorted(({"repo": r, "months": {m: c[m] for m in month_keys}, "total": sum(c.values())} for r, c in months.items()),
                   key=lambda x: -x["total"])

    by_month: dict[str, list] = defaultdict(list)
    for r in reports:
        by_month[r["date"][:7]].append(r)
    overlap_by_month = [{"month": m, **overlap(rs), "reports": len(rs)} for m, rs in sorted(by_month.items())]

    notes = [n for n in db.list_notes(conn, member_id) if start <= n["date"] <= end]
    goals = db.list_goals(conn, member_id)
    ones = [o for o in db.list_one_on_ones(conn, member_id) if start <= o["date"] <= end]
    events = ([{"date": n["date"], "kind": n["kind"], "label": TASK_NOTE_KINDS.get(n["kind"], "Note"), "text": n["text"], "id": n["id"]} for n in notes]
              + [{"date": g["created_at"][:10], "kind": "goal", "label": "Goal", "text": g["text"], "status": g["status"], "id": g["id"]}
                 for g in goals if start <= g["created_at"][:10] <= end]
              + [{"date": o["date"], "kind": "oneonone", "label": "1:1", "text": o["notes"], "id": o["id"]} for o in ones])
    events.sort(key=lambda e: e["date"])

    weeks_total = len({(d(x["date"]) - timedelta(days=d(x["date"]).weekday())).isoformat() for x in days})
    return {
        "start": start, "end": end, "days": days, "weeks": weeks, "areas": areas, "months": month_keys,
        "repeats": reps, "blocked": blocked_items(reports), "overlap": overlap(reports), "overlap_by_month": overlap_by_month,
        "events": events, "one_on_ones": [o["date"] for o in ones],
        "medians": {k: median([w[k] for w in weeks]) for k in ("merged", "reviews", "tasks")},
        "coverage": {"weeks": len(weeks), "weeks_total": weeks_total, "reports": len(reports),
                     "off_days": sum(1 for r in reports if r["status"] == OFF)},
    }


def day_detail(conn, member_id: int, day: str) -> dict:
    """What happened on one day: activity counts, the week's PRs that landed that day, the daily report."""
    a = (db.daily_activity(conn, member_id, day, day) or [{}])[0]
    r = (db.reports_between(conn, member_id, day, day) or [None])[0]
    mon = (d(day) - timedelta(days=d(day).weekday())).isoformat()
    g = (db.digests_between(conn, member_id, mon, mon) or [None])[0]
    return {"date": day, "activity": a, "report": r, "week": g and {"label": g["label"], "summary": g["summary"]}}


# ---- 1:1s -----------------------------------------------------------------

def week_status(g: dict | None, reports: list[dict]) -> str:
    if sum(1 for r in reports if r["status"] == OFF and d(r["date"]).weekday() < 5) >= 3:
        return "leave"
    if not g:
        return "none"
    if g["discuss"]:
        return "discuss"
    return "ask" if g["flags"] else "calm"


def window(conn, member_id: int, today: date) -> dict:
    s = db.get_settings(conn)
    last = db.last_one_on_one(conn, member_id)
    cadence = s["one_on_one_days"]
    start = d(last["date"]) + timedelta(days=1) if last else today - timedelta(days=cadence)
    due = d(last["date"]) + timedelta(days=cadence) if last else today
    return {"last": last, "start": start.isoformat(), "end": today.isoformat(), "due": due.isoformat(),
            "days_until_due": (due - today).days, "cadence": cadence}


def prep(conn, member_id: int, today: date | None = None) -> dict:
    """Everything since the last 1:1: weekly flags merged into talking points, follow-ups, report signals."""
    today = today or date.today()
    s = db.get_settings(conn)
    w = window(conn, member_id, today)
    first_week = (d(w["start"]) - timedelta(days=d(w["start"]).weekday())).isoformat()
    digests = db.digests_between(conn, member_id, first_week, w["end"])
    reports = db.reports_between(conn, member_id, w["start"], w["end"])

    flag_weeks: dict[str, list[str]] = defaultdict(list)
    for g in digests:
        for f in g["flags"]:
            flag_weeks[f].append(g["week"])
    week_ids = [g["week"] for g in digests]
    labels = {g["week"]: g["label"].split(" ")[0] for g in digests}
    points = [{"kind": "flag", "title": f, "weeks": ws, "of": len(week_ids),
               "detail": f"In {len(ws)} of {len(week_ids)} weeks, latest {labels[ws[-1]]}."}
              for f, ws in sorted(flag_weeks.items(), key=lambda x: (-len(x[1]), x[0]))]
    reps = repeats(reports, int(s["thresholds"]["repeat_report_days"]))
    points += [{"kind": "repeat", "title": f"Repeating in daily reports: {r['topic']}", "weeks": [], "of": len(week_ids),
                "detail": f"{r['days']} reports, {r['first']} → {r['last']}" + (" (blocked)" if r["blocked"] else "")} for r in reps]

    questions: list[str] = []
    for g in reversed(digests):
        for q in g["questions"]:
            if q not in questions:
                questions.append(q)
    notes = [n for n in db.list_notes(conn, member_id) if w["start"] <= n["date"] <= w["end"]]
    last = w["last"]
    new_items = [{"date": r["date"], "text": t} for r in reversed(reports) for t in r["new_items"]]
    return {
        "window": {k: w[k] for k in ("start", "end", "due", "days_until_due", "cadence")},
        "last": last, "followups": [f for f in (last["followups"] if last else []) if not f["done"]],
        "all_followups": last["followups"] if last else [],
        "weeks": [{"week": g["week"], "label": g["label"], "merged": g["metrics"].get("prs_merged", 0), "reviews": g["metrics"].get("reviews", 0),
                   "status": week_status(g, [r for r in reports if g["week"] <= r["date"] <= g["week_end"]]),
                   "summary": g["summary"], "id": g["id"], "discuss": g["discuss"]} for g in digests],
        "points": points, "questions": questions[:6],
        "wins": [n for n in notes if n["kind"] == "win"], "notes": notes,
        "reports": {"filed": sum(1 for r in reports if r["status"] and r["status"] != OFF),
                    "expected": workdays(d(w["start"]), d(w["end"])) - sum(1 for r in reports if r["status"] == OFF),
                    "repeats": reps, "blocked": blocked_items(reports), "new_items": new_items[:12], "overlap": overlap(reports)},
    }


def checkin(conn, today: date | None = None) -> list[dict]:
    """One row per active member for the monthly check-in, ordered by when their 1:1 is due."""
    today = today or date.today()
    rows = []
    for m in db.list_members(conn):
        p = prep(conn, m["id"], today)
        rows.append({"member": m, "last": p["last"]["date"] if p["last"] else None, **p["window"],
                     "weeks": [{"label": w["label"], "week": w["week"], "status": w["status"], "merged": w["merged"], "reviews": w["reviews"]}
                               for w in p["weeks"][-6:]],
                     "points": len(p["points"]) + len(p["followups"]),
                     "top": [x["title"] for x in p["points"][:2]],
                     "reports": p["reports"]["filed"], "reports_expected": max(0, p["reports"]["expected"]),
                     "repeating": bool(p["reports"]["repeats"]), "repeat_top": (p["reports"]["repeats"] or [None])[0],
                     "blocked_top": (p["reports"]["blocked"] or [None])[0], "only_in_reports": p["reports"]["new_items"][:2],
                     "overlap": p["reports"]["overlap"]["ratio"],
                     "discuss": any(w["status"] == "discuss" for w in p["weeks"])})
    rows.sort(key=lambda r: (r["due"], r["member"]["name"].lower()))
    return rows


# ---- review evidence ------------------------------------------------------

def evidence(conn, member_id: int, cycle: str) -> dict:
    """Facts for each review section, with their source. The manager writes the judgement."""
    start, end = cycle_bounds(cycle)
    v = range_view(conn, member_id, start, end)
    digests = db.digests_between(conn, member_id, (d(start) - timedelta(days=d(start).weekday())).isoformat(), end)
    merged = sorted((p for g in digests for p in g["merged"]), key=lambda p: -(p.get("lines") or 0))
    tasks = [t for g in digests for t in g["tasks_done"]]
    notes = [e for e in v["events"] if e["kind"] in TASK_NOTE_KINDS]
    goals = db.list_goals(conn, member_id)
    W = v["weeks"]
    tot = lambda k: sum(w[k] for w in W)
    half = len(W) // 2
    trend = lambda k: (median([w[k] for w in W[:half]]), median([w[k] for w in W[half:]])) if half else (None, None)
    ev = {k: [] for k in ("impact", "quality", "collab", "growth")}

    ev["impact"].append({"src": "GitHub", "text": f"{tot('merged')} PRs merged and {tot('tasks')} tasks/issues done over {len(W)} weeks."})
    ev["impact"] += [{"src": "Task", "text": t["name"], "url": t.get("url")} for t in tasks[:5]]
    ev["impact"] += [{"src": "Note", "text": n["text"], "date": n["date"]} for n in notes if n["kind"] == "win"]

    a, b = trend("cycle_hours")
    if a and b:
        ev["quality"].append({"src": "Trend", "text": f"PR cycle time: median {a:.0f} h in the first half of the range, {b:.0f} h in the second."})
    big = [w for w in W if "Large PRs" in w["flags"]]
    if big:
        ev["quality"].append({"src": "GitHub", "text": f"Large PRs flagged in {len(big)} of {len(W)} weeks. Largest: {merged[0]['title']} ({merged[0]['lines']} lines)." if merged else f"Large PRs flagged in {len(big)} weeks."})
    ev["quality"] += [{"src": "Note", "text": n["text"], "date": n["date"]} for n in notes if n["kind"] in ("concern", "feedback")]

    ev["collab"].append({"src": "GitHub", "text": f"{tot('reviews')} reviews given; weekly median {v['medians']['reviews']:.0f}."})
    seen = set()
    for x in (i for r in db.reports_between(conn, member_id, start, end) for i in r["new_items"]):
        if x not in seen and any(k in x.lower() for k in ("pair", "help", "mentor", "support", "unblock", "onboard", "review")):
            seen.add(x)
            ev["collab"].append({"src": "Daily report", "text": x})
        if len(seen) >= 5:
            break

    ev["growth"] += [{"src": "Goal", "text": f"{g['text']} ({g['status']})"} for g in goals]
    if v["areas"] and v["months"]:
        first_month = v["months"][0]
        new = [x["repo"] for x in v["areas"] if not x["months"].get(first_month) and x["total"] >= 3]
        if new:
            ev["growth"].append({"src": "Work areas", "text": f"New areas during the range: {', '.join(new)}."})

    thin = {k: len(x) < 2 for k, x in ev.items()}
    gaps = []
    if v["coverage"]["weeks"] < v["coverage"]["weeks_total"]:
        gaps.append(f"{v['coverage']['weeks']} of {v['coverage']['weeks_total']} weeks have data.")
    if v["coverage"]["off_days"]:
        gaps.append(f"{v['coverage']['off_days']} days marked non-working in daily reports.")
    return {"cycle": cycle, "start": start, "end": end, "evidence": ev, "thin": thin, "gaps": gaps,
            "counts": {"digests": len(W), "reports": v["coverage"]["reports"], "notes": len(notes), "goals": len(goals),
                       "one_on_ones": len(v["one_on_ones"])}}
