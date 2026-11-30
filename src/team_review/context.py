"""`team-review context`: everything an agent needs to start, in one Markdown printout. Offline and fast."""

import os
from datetime import date, timedelta

from . import db, paths

TOKENS = {"notion": ["NOTION_TOKEN"], "jira": ["JIRA_EMAIL", "JIRA_API_TOKEN"], "linear": ["LINEAR_API_KEY"]}
REQUIRED_CONFIG = {"notion": ["data_source_id"], "jira": ["base_url"], "linear": []}


def last_week(today: date | None = None) -> tuple[str, str]:
    today = today or date.today()
    mon = today - timedelta(days=today.weekday() + 7)
    return mon.isoformat(), (mon + timedelta(days=6)).isoformat()


def tracker_state(settings: dict) -> tuple[bool, str]:
    """(ready, message) for the built-in tracker adapter, without network calls."""
    paths.load_env()
    t = settings["tasks"]
    src = t["source"]
    if src in ("none", "github"):
        return True, {"none": "no task tracker (GitHub issues only)", "github": "tasks are GitHub issues"}[src]
    if src == "other":
        return False, "tracker 'other': the agent reads tasks itself using tasks.notes"
    missing_env = [k for k in TOKENS.get(src, []) if not os.environ.get(k)]
    missing_cfg = [k for k in REQUIRED_CONFIG.get(src, []) if not t["config"].get(k)]
    if missing_env or missing_cfg:
        bits = ([f"set {', '.join(missing_env)} in {paths.env_file()}"] if missing_env else []) + \
               ([f"tasks.config needs {', '.join(missing_cfg)}"] if missing_cfg else [])
        return False, f"{src} adapter not ready: {'; '.join(bits)}. Until then the agent fetches tasks through its connector."
    return True, f"{src} adapter ready (token found)"


def render(conn) -> str:
    s = db.get_settings(conn)
    members = db.list_members(conn, include_archived=True)
    active = [m for m in members if m["active"]]
    since, until = last_week()
    ready, tmsg = tracker_state(s)
    gh_file, text_file = paths.runs_dir(since) / "gh.json", paths.runs_dir(since) / "text.json"
    weeks = db.weeks(conn)

    todo = []
    if not s["owner"]:
        todo.append("set the GitHub org: `team-review setup --org <org> --tz <+hh:mm>`")
    if not active:
        todo.append("add members: `team-review member add-team <slug>` or `member add NAME LOGIN`")
    if not s["repos"]:
        todo.append("pick repos: `team-review repos suggest` then `repos add ...`")
    if s["tasks"]["source"] == "none":
        todo.append("optional: connect a task tracker (playbook § Task tracker)")
    elif not ready and s["tasks"]["source"] != "other":
        todo.append(f"optional: {tmsg}")
    if s["tasks"]["source"] not in ("none", "github") and any(not m["tracker_id"] for m in active):
        todo.append("set tracker ids: `team-review member edit <login> --tracker-id <id>`")
    if not paths.local_md().exists():
        todo.append(f"write private team notes to {paths.local_md()}")

    if not s["owner"] or not active or not s["repos"]:
        nxt = "Onboarding (playbook § Onboarding)."
    elif not weeks or weeks[0]["week"] < since:
        nxt = f"Weekly digest for {since}..{until} (`team-review collect`, write text.json, `team-review import`)."
    else:
        nxt = "Up to date for last week. Next: review prep or answering questions about the team."

    lines = [
        "# Team Review context", "",
        f"- Data home: `{paths.home()}`  (database `{paths.db_path()}`)",
        f"- Last week: {since} .. {until} · run files: gh.json {'✓' if gh_file.exists() else '—'}, text.json {'✓' if text_file.exists() else '—'} in `{gh_file.parent}`",
        f"- Weeks in the app: {', '.join(w['label'] for w in weeks[:6]) or 'none yet'}",
        f"- Next step: {nxt}", "",
        "## Setup",
        f"- GitHub org: {s['owner'] or '—'} · timezone {s['tz']} · review cycle {s['review_cycle']}",
        f"- Repos ({len(s['repos'])}): {', '.join(s['repos']) or '—'}",
        f"- Task tracker: {s['tasks']['source']} · {tmsg}",
    ]
    if s["tasks"]["config"]:
        lines.append(f"- Tracker config: `{s['tasks']['config']}`")
    if s["tasks"]["notes"]:
        lines.append(f"- Tracker notes: {s['tasks']['notes']}")
    lines.append(f"- Thresholds: {', '.join(f'{k}={v}' for k, v in s['thresholds'].items())}")
    if todo:
        lines += ["", "## Still to do", *[f"- {t}" for t in todo]]

    lines += ["", f"## Roster ({len(active)} active)", "", "| Name | GitHub | Role | Tracker id | Status |", "|---|---|---|---|---|"]
    lines += [f"| {m['name']} | {m['github']} | {m['role']} | {m['tracker_id'] or '—'} | {'active' if m['active'] else 'removed'} |" for m in members]

    if weeks:
        wk = weeks[0]
        digests = {d["member_id"]: d for d in db.digests_for_week(conn, wk["week"])}
        lines += ["", f"## Latest digest: {wk['label']}", "", "| Name | Merged | Reviews | Tasks done | Flags | Discuss |", "|---|---|---|---|---|---|"]
        for m in active:
            d = digests.get(m["id"])
            if d:
                x = d["metrics"]
                lines.append(f"| {m['name']} | {x.get('prs_merged', 0)} | {x.get('reviews', 0)} | {x.get('tasks_done', 0)} | {', '.join(d['flags']) or '—'} | {'yes' if d['discuss'] else ''} |")
            else:
                lines.append(f"| {m['name']} | — | — | — | no digest | |")

    lines += ["", f"## Private team notes ({paths.local_md()})", ""]
    lines.append(paths.local_md().read_text().strip() if paths.local_md().exists() else "_None yet. Create this file during onboarding: roster source, login mismatches, tracker quirks, conventions._")
    return "\n".join(lines) + "\n"
