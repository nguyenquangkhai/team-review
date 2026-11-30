"""team-review command line. Every setup step has a command, so an agent can onboard a team end to end.

Setup
  team-review doctor                                  check gh, org, repos, members; tells you what's missing
  team-review setup [--org ORG] [--tz +07:00] [--cycle 2026-H2] [--tasks-source notion] [--tasks-notes TEXT]
  team-review settings                                print settings as JSON
  team-review member list | add NAME GITHUB [--role R] [--tracker-id ID] | edit GITHUB [--name/--role/--tracker-id/--github]
                     | remove GITHUB | restore GITHUB | delete GITHUB --yes | add-team TEAM_SLUG [--role R]
  team-review repos list | add REPO... | remove REPO... | suggest [--days 60] [--add]

Weekly
  team-review last-week                               print last Monday and Sunday
  team-review collect [MON SUN] [-o FILE]             GitHub activity for active members -> JSON
  team-review tracker-ids                             active members' task-tracker user ids, keyed by GitHub login
  team-review import GH_JSON [TEXT_JSON]              write a week's digests into the database

App
  team-review serve [--port 4319]                     web app at http://127.0.0.1:4319
"""

import argparse
import json
import sys
from datetime import date, timedelta

from . import db, discover
from .collect import CollectError, collect
from .importer import import_week


def last_week(today: date | None = None) -> tuple[str, str]:
    today = today or date.today()
    mon = today - timedelta(days=today.weekday() + 7)
    return mon.isoformat(), (mon + timedelta(days=6)).isoformat()


def find_member(conn, login: str) -> dict:
    for m in db.list_members(conn, include_archived=True):
        if m["github"].lower() == login.lower():
            return m
    sys.exit(f"No member with GitHub login {login!r}")


def print_members(conn) -> None:
    ms = db.list_members(conn, include_archived=True)
    if not ms:
        print("No members yet."); return
    for m in ms:
        print(f"{'active ' if m['active'] else 'removed'}  {m['name']:<20} {m['github']:<20} {m['role']:<22} {m['tracker_id']}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="team-review", description="Track your direct reports' weekly activity.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--db", default=str(db.DEFAULT_DB), help="SQLite file (default: data/team-review.db, or $TEAM_REVIEW_DB)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=4319); s.add_argument("--host", default="127.0.0.1")
    sub.add_parser("doctor"); sub.add_parser("settings"); sub.add_parser("last-week"); sub.add_parser("tracker-ids")
    sub.add_parser("members"); sub.add_parser("notion-ids")  # older aliases

    st = sub.add_parser("setup")
    st.add_argument("--org"); st.add_argument("--tz"); st.add_argument("--cycle")
    st.add_argument("--tasks-source", choices=["none", "github", "notion", "jira", "linear", "other"])
    st.add_argument("--tasks-notes")
    for k in ("stale-pr-days", "slow-first-review-hours", "big-pr-lines", "stale-task-days"):
        st.add_argument(f"--{k}", type=int)

    m = sub.add_parser("member").add_subparsers(dest="mcmd", required=True)
    m.add_parser("list")
    a = m.add_parser("add"); a.add_argument("name"); a.add_argument("github"); a.add_argument("--role", default=""); a.add_argument("--tracker-id", default="")
    e = m.add_parser("edit"); e.add_argument("github")
    for k in ("name", "role", "tracker-id"):
        e.add_argument(f"--{k}")
    e.add_argument("--new-github")
    for verb in ("remove", "restore"):
        m.add_parser(verb).add_argument("github")
    d = m.add_parser("delete"); d.add_argument("github"); d.add_argument("--yes", action="store_true", help="confirm permanent deletion")
    t = m.add_parser("add-team"); t.add_argument("team"); t.add_argument("--role", default="")

    r = sub.add_parser("repos").add_subparsers(dest="rcmd", required=True)
    r.add_parser("list")
    r.add_parser("add").add_argument("repos", nargs="+")
    r.add_parser("remove").add_argument("repos", nargs="+")
    sg = r.add_parser("suggest"); sg.add_argument("--days", type=int, default=60); sg.add_argument("--add", action="store_true", help="track every suggestion")

    c = sub.add_parser("collect"); c.add_argument("since", nargs="?"); c.add_argument("until", nargs="?"); c.add_argument("-o", "--out")
    i = sub.add_parser("import"); i.add_argument("gh_json"); i.add_argument("text_json", nargs="?")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)

    if a.cmd == "serve":
        import uvicorn
        from .server import create_app
        uvicorn.run(create_app(a.db), host=a.host, port=a.port, log_level="info")
        return 0

    conn = db.connect(a.db)
    settings = db.get_settings(conn)
    match a.cmd:
        case "doctor":
            results = discover.doctor(settings, db.list_members(conn, include_archived=True))
            for level, msg in results:
                print({"ok": "✓", "warn": "!", "fail": "✗"}[level], msg)
            return 1 if any(l == "fail" for l, _ in results) else 0
        case "settings":
            print(json.dumps(settings, indent=1, ensure_ascii=False))
        case "setup":
            values = {k: v for k, v in {"owner": a.org, "tz": a.tz, "review_cycle": a.cycle}.items() if v is not None}
            if a.tz and not (len(a.tz) == 6 and a.tz[0] in "+-" and a.tz[3] == ":"):
                sys.exit("--tz must look like +07:00 or -05:00")
            if a.tasks_source or a.tasks_notes is not None:
                values["tasks"] = settings["tasks"] | {k: v for k, v in {"source": a.tasks_source, "notes": a.tasks_notes}.items() if v is not None}
            th = {k: getattr(a, k) for k in ("stale_pr_days", "slow_first_review_hours", "big_pr_lines", "stale_task_days") if getattr(a, k)}
            if th:
                values["thresholds"] = settings["thresholds"] | th
            print(json.dumps(db.put_settings(conn, values), indent=1, ensure_ascii=False))
        case "member" | "members":
            cmd = getattr(a, "mcmd", "list")
            if cmd == "list":
                print_members(conn)
            elif cmd == "add":
                try:
                    mm = db.add_member(conn, a.name, a.github, a.role, a.tracker_id)
                except ValueError as err:
                    sys.exit(str(err))
                print(f"Added {mm['name']} ({mm['github']})")
            elif cmd == "edit":
                mm = find_member(conn, a.github)
                db.update_member(conn, mm["id"], name=a.name, role=a.role, tracker_id=a.tracker_id, github=a.new_github)
                print_members(conn)
            elif cmd == "remove":
                db.archive_member(conn, find_member(conn, a.github)["id"]); print(f"Removed {a.github} (history kept; `member restore` to undo)")
            elif cmd == "restore":
                db.restore_member(conn, find_member(conn, a.github)["id"]); print(f"Restored {a.github}")
            elif cmd == "delete":
                mm = find_member(conn, a.github)
                if mm["active"]:
                    sys.exit("Remove the member first (`member remove`); only removed members can be deleted")
                if not a.yes:
                    sys.exit(f"This permanently deletes {mm['name']} and all their digests, notes, goals and reviews. Re-run with --yes.")
                db.delete_member(conn, mm["id"]); print(f"Deleted {mm['name']} and their data")
            elif cmd == "add-team":
                if not settings["owner"]:
                    sys.exit("Set the organization first: team-review setup --org ORG")
                for person in discover.github_team(settings["owner"], a.team):
                    try:
                        db.add_member(conn, person["name"], person["github"], a.role); print(f"Added {person['name']} ({person['github']})")
                    except ValueError:
                        print(f"Skipped {person['github']} (already a member)")
        case "repos":
            repos = set(settings["repos"])
            if a.rcmd == "list":
                print("\n".join(sorted(repos)) or "No repos tracked.")
            elif a.rcmd in ("add", "remove"):
                names = {x.split("/")[-1].strip() for x in a.repos if x.strip()}
                repos = repos | names if a.rcmd == "add" else repos - names
                print("\n".join(db.put_settings(conn, {"repos": sorted(repos)})["repos"]))
            elif a.rcmd == "suggest":
                if not settings["owner"]:
                    sys.exit("Set the organization first: team-review setup --org ORG")
                logins = [mm["github"] for mm in db.list_members(conn)]
                if not logins:
                    sys.exit("Add members first: repos are suggested from where they work")
                found = discover.suggest_repos(settings["owner"], logins, a.days)
                for f in found:
                    mark = "tracked" if f["repo"] in repos else "new    "
                    print(f"{mark}  {f['repo']:<32} {f['prs_authored']:>3} PRs  {f['reviews']:>3} reviews  {', '.join(f['people'])}")
                if not found:
                    print(f"No PR activity by members in the last {a.days} days.")
                if a.add and found:
                    db.put_settings(conn, {"repos": sorted(repos | {f["repo"] for f in found})}); print(f"Now tracking {len(repos | {f['repo'] for f in found})} repos")
        case "last-week":
            print(*last_week())
        case "tracker-ids" | "notion-ids":
            print(json.dumps({mm["github"]: mm["tracker_id"] for mm in db.list_members(conn) if mm["tracker_id"]}, indent=1))
        case "collect":
            since, until = (a.since, a.until) if a.since and a.until else last_week()
            members = db.list_members(conn)
            if not members:
                print("No active members. Run `team-review doctor` for setup steps.", file=sys.stderr); return 1
            try:
                out = collect(members, settings, since, until)
            except CollectError as err:
                print(err, file=sys.stderr); return 1
            data = json.dumps(out, indent=1, ensure_ascii=False)
            if a.out:
                from pathlib import Path
                Path(a.out).parent.mkdir(parents=True, exist_ok=True)
                Path(a.out).write_text(data); print(f"Wrote {a.out} ({len(members)} members, {since}..{until})", file=sys.stderr)
            else:
                print(data)
        case "import":
            gh = json.load(open(a.gh_json))
            text = json.load(open(a.text_json)) if a.text_json else {}
            names = import_week(conn, gh, text)
            print(f"Imported {gh['window']['since']}..{gh['window']['until']} for {len(names)} members: {', '.join(names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
