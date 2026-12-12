"""team-review command line. Works from any folder; data lives in ~/.team-review (or $TEAM_REVIEW_HOME).

Start here
  team-review context                                 setup state, roster, last week, private notes (for agents)
  team-review guide                                   print the agent playbook
  team-review doctor                                  check gh, org, repos, members, tracker; names the next step

Setup
  team-review setup [--org ORG] [--tz +07:00] [--cycle 2026-H2] [--tasks-source S] [--tasks-config JSON] [--tasks-notes T]
                    [--pr-kinds '{"security": ["pentest"]}']   extra title patterns for maintenance tags
  team-review member list | show LOGIN | add NAME LOGIN [--role R] [--tracker-id ID] | edit LOGIN [...]
                     | remove LOGIN | restore LOGIN | delete LOGIN --yes | add-team TEAM_SLUG [--role R]
  team-review repos list | add REPO... | remove REPO... | suggest [--days 60] [--add]
  team-review tracker check [MON SUN]                 read tasks with the built-in adapter and show counts
  team-review install-skill [--print]                 make agents find Team Review from any folder

Publish (read-only copy on Cloudflare, behind Cloudflare Access)
  team-review setup --publish-managers EMAIL[,EMAIL] --access-team TEAM --access-aud AUD [--worker-name NAME]
                    [--publish-domain HOST]           serve it on your own hostname instead of workers.dev
  team-review member edit LOGIN --email EMAIL          the address a member signs in with
  team-review publish [--deploy]                       build ~/.team-review/publish/ (and run `wrangler deploy`)

Weekly
  team-review weekly [MON SUN]                        collect + import in one go (no agent needed)
  team-review collect [MON SUN] [-o FILE|-]           GitHub + tracker -> runs/<monday>/gh.json
  team-review import [GH_JSON] [TEXT_JSON]            load a week into the app (defaults: last week's run files, plus
                                                      reports.json, availability.json, oneonones.json in runs/<monday>/)
  team-review reports import FILE                     load daily reports ({login: [{date, status, ...}]})
  team-review availability import FILE                load time away / on-call / incidents ({login: [{date, kind, note}]})
  team-review backfill [--since DATE] [--until DATE] [--refetch]
                                                      collect + import every week since the review cycle began

1:1s and reviews
  team-review prep LOGIN                              1:1 prep since the last 1:1 (JSON)
  team-review oneonone log LOGIN [--date D] [--notes T] [--followup TEXT ...]
  team-review oneonone import FILE                    load 1:1s from meeting notes ({login: [{date, url, notes, followups}]})
  team-review review set LOGIN --file FILE            save a review draft ({dimension: {level, text}})

App
  team-review serve [--port 4319]                     web app at http://127.0.0.1:4319
"""

import argparse
import json
import sys
from datetime import date
from importlib.resources import files
from pathlib import Path

from . import db, discover, kinds, paths
from .collect import CollectError
from .context import last_week, render, tracker_state
from .importer import import_week
from .trackers import TrackerError, fetch_tasks
from .weekly import backfill, cycle_start, default_gh_path, default_text_path, describe_extras, import_extras, run_collect, save
from .importer import import_availability, import_one_on_ones, import_reports

SKILL = """---
name: team-review
description: Team Review, the manager's local tracker of direct reports. Use for onboarding a team, the weekly (Monday) team digest, 1:1 prep, "how is <name> doing", and performance-review prep, even when the user doesn't name the tool.
---

# Team Review

1. Run `team-review context` (if it's not on PATH: `uv tool install git+https://github.com/nguyenquangkhai/team-review`, or `uv run team-review` inside a clone).
2. Run `team-review guide` and follow the section that matches the request.

All data lives in `~/.team-review/`. Keep it private.
"""


def playbook() -> str:
    return files("team_review").joinpath("playbook.md").read_text()


def find_member(conn, login: str) -> dict:
    for m in db.list_members(conn, include_archived=True):
        if m["github"].lower() == login.lower():
            return m
    sys.exit(f"No member with GitHub login {login!r}. See `team-review member list`.")


def print_members(conn) -> None:
    ms = db.list_members(conn, include_archived=True)
    if not ms:
        print("No members yet."); return
    for m in ms:
        print(f"{'active ' if m['active'] else 'removed'}  {m['name']:<20} {m['github']:<20} {m['role']:<22} {m['tracker_id']}")


def window(a) -> tuple[str, str]:
    return (a.since, a.until) if getattr(a, "since", None) and getattr(a, "until", None) else last_week()


def report(conn, since: str) -> None:
    ms = {m["id"]: m for m in db.list_members(conn)}
    print(f"\n{'Name':<20} {'Merged':>6} {'Reviews':>7} {'Tasks':>5}  Flags")
    for d in sorted(db.digests_for_week(conn, since), key=lambda d: ms.get(d["member_id"], {}).get("name", "")):
        if d["member_id"] in ms:
            x = d["metrics"]
            print(f"{ms[d['member_id']]['name']:<20} {x['prs_merged']:>6} {x['reviews']:>7} {x['tasks_done']:>5}  {', '.join(d['flags']) or '-'}"
                  + ("  [discuss]" if d["discuss"] else ""))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="team-review", description="Track your direct reports' weekly activity.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--db", default=None, help="SQLite file (default: ~/.team-review/team-review.db; or $TEAM_REVIEW_DB / $TEAM_REVIEW_HOME)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=4319); s.add_argument("--host", default="127.0.0.1")
    for name in ("doctor", "settings", "last-week", "tracker-ids", "context", "guide", "members", "notion-ids"):
        sub.add_parser(name)
    sub.add_parser("install-skill").add_argument("--print", action="store_true", help="print a snippet for other agents instead")

    st = sub.add_parser("setup")
    st.add_argument("--org"); st.add_argument("--tz"); st.add_argument("--cycle")
    st.add_argument("--tasks-source", choices=["none", "github", "notion", "jira", "linear", "other"])
    st.add_argument("--tasks-config", help="JSON merged into the tracker adapter config")
    st.add_argument("--tasks-notes")
    st.add_argument("--pr-kinds", help='JSON: extra title regexes per maintenance kind, e.g. {"security": ["pentest"]}')
    st.add_argument("--publish-managers", help="comma-separated emails that see every page in the published copy")
    st.add_argument("--access-team", help="Cloudflare Access team name (<team>.cloudflareaccess.com)")
    st.add_argument("--access-aud", help="AUD tag of the Cloudflare Access application")
    st.add_argument("--worker-name", help="Cloudflare Worker name (default team-review)")
    st.add_argument("--publish-domain", help="custom hostname for the published copy, e.g. team.example.com")
    for k in ("stale-pr-days", "slow-first-review-hours", "big-pr-lines", "stale-task-days", "stuck-review-days"):
        st.add_argument(f"--{k}", type=int)

    m = sub.add_parser("member").add_subparsers(dest="mcmd", required=True)
    m.add_parser("list")
    m.add_parser("show").add_argument("github")
    a = m.add_parser("add"); a.add_argument("name"); a.add_argument("github"); a.add_argument("--role", default=""); a.add_argument("--tracker-id", default="")
    a.add_argument("--email", default="")
    e = m.add_parser("edit"); e.add_argument("github")
    for k in ("name", "role", "tracker-id", "email"):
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

    tr = sub.add_parser("tracker").add_subparsers(dest="tcmd", required=True)
    tc = tr.add_parser("check"); tc.add_argument("since", nargs="?"); tc.add_argument("until", nargs="?")

    rv = sub.add_parser("review").add_subparsers(dest="vcmd", required=True)
    rs = rv.add_parser("set"); rs.add_argument("github"); rs.add_argument("--file", required=True); rs.add_argument("--cycle")

    for name in ("collect", "weekly"):
        c = sub.add_parser(name); c.add_argument("since", nargs="?"); c.add_argument("until", nargs="?")
        if name == "collect":
            c.add_argument("-o", "--out", help="output file, or - for stdout (default: runs/<monday>/gh.json)")
    i = sub.add_parser("import"); i.add_argument("gh_json", nargs="?"); i.add_argument("text_json", nargs="?")
    b = sub.add_parser("backfill")
    b.add_argument("--since", help="YYYY-MM-DD (default: start of the review cycle)")
    b.add_argument("--until", help="YYYY-MM-DD (default: end of last week)")
    b.add_argument("--refetch", action="store_true", help="collect from GitHub again even if run files exist")
    rp = sub.add_parser("reports").add_subparsers(dest="pcmd", required=True)
    rp.add_parser("import").add_argument("file")
    av = sub.add_parser("availability").add_subparsers(dest="acmd", required=True)
    av.add_parser("import").add_argument("file")
    sub.add_parser("prep").add_argument("github")
    pb = sub.add_parser("publish"); pb.add_argument("--deploy", action="store_true", help="run `npx wrangler deploy` after building")
    oo = sub.add_parser("oneonone").add_subparsers(dest="ocmd", required=True)
    oo.add_parser("import").add_argument("file")
    ol = oo.add_parser("log"); ol.add_argument("github"); ol.add_argument("--date"); ol.add_argument("--notes", default="")
    ol.add_argument("--followup", action="append", default=[], help="a follow-up to check next time (repeatable)")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    paths.load_env()

    if a.cmd == "serve":
        import uvicorn
        from .server import create_app
        print(f"Team Review on http://{a.host}:{a.port}  (data: {a.db or paths.db_path()})")
        uvicorn.run(create_app(a.db), host=a.host, port=a.port, log_level="warning")
        return 0
    if a.cmd == "guide":
        print(playbook()); return 0
    if a.cmd == "install-skill":
        if a.print:
            print("Add this to your agent's global instructions (e.g. ~/.codex/AGENTS.md):\n")
            print(SKILL.split("---", 2)[2].strip()); return 0
        target = Path.home() / ".claude" / "skills" / "team-review" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(SKILL)
        print(f"Installed Claude Code skill: {target}"); return 0

    conn = db.connect(a.db)
    settings = db.get_settings(conn)
    match a.cmd:
        case "context":
            print(render(conn))
        case "doctor":
            results = discover.doctor(settings, db.list_members(conn, include_archived=True))
            ready, msg = tracker_state(settings)
            results.append(("ok" if ready else "warn", msg))
            for level, text in results:
                print({"ok": "✓", "warn": "!", "fail": "✗"}[level], text)
            return 1 if any(l == "fail" for l, _ in results) else 0
        case "settings":
            print(json.dumps(settings, indent=1, ensure_ascii=False))
        case "setup":
            if a.tz and not (len(a.tz) == 6 and a.tz[0] in "+-" and a.tz[3] == ":"):
                sys.exit("--tz must look like +07:00 or -05:00")
            values = {k: v for k, v in {"owner": a.org, "tz": a.tz, "review_cycle": a.cycle}.items() if v is not None}
            if a.tasks_source or a.tasks_notes is not None or a.tasks_config:
                tasks = dict(settings["tasks"])
                if a.tasks_source:
                    tasks["source"] = a.tasks_source
                if a.tasks_notes is not None:
                    tasks["notes"] = a.tasks_notes
                if a.tasks_config:
                    try:
                        tasks["config"] = tasks["config"] | json.loads(a.tasks_config)
                    except json.JSONDecodeError as err:
                        sys.exit(f"--tasks-config must be JSON: {err}")
                values["tasks"] = tasks
            if a.pr_kinds:
                try:
                    values["pr_kinds"] = kinds.validate(json.loads(a.pr_kinds))
                except (json.JSONDecodeError, ValueError) as err:
                    sys.exit(f"--pr-kinds: {err}")
            pub = {k: v for k, v in {"access_team": a.access_team, "access_aud": a.access_aud, "worker_name": a.worker_name,
                                     "domain": a.publish_domain}.items() if v is not None}
            if a.publish_managers is not None:
                pub["managers"] = [e.strip().lower() for e in a.publish_managers.split(",") if e.strip()]
            if pub:
                values["publish"] = settings["publish"] | pub
            th = {k: getattr(a, k) for k in settings["thresholds"] if getattr(a, k, None)}
            if th:
                values["thresholds"] = settings["thresholds"] | th
            print(json.dumps(db.put_settings(conn, values), indent=1, ensure_ascii=False))
        case "member" | "members":
            cmd = getattr(a, "mcmd", "list")
            if cmd == "list":
                print_members(conn)
            elif cmd == "show":
                mm = find_member(conn, a.github)
                print(json.dumps({"member": mm, "digests": db.digests_for_member(conn, mm["id"]), "notes": db.list_notes(conn, mm["id"]),
                                  "goals": db.list_goals(conn, mm["id"]), "review_cycle": settings["review_cycle"],
                                  "review": db.get_review(conn, mm["id"], settings["review_cycle"])}, indent=1, ensure_ascii=False))
            elif cmd == "add":
                try:
                    mm = db.add_member(conn, a.name, a.github, a.role, a.tracker_id, a.email)
                except ValueError as err:
                    sys.exit(str(err))
                print(f"Added {mm['name']} ({mm['github']})")
            elif cmd == "edit":
                mm = find_member(conn, a.github)
                db.update_member(conn, mm["id"], name=a.name, role=a.role, tracker_id=a.tracker_id, github=a.new_github, email=a.email)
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
                    repos |= {f["repo"] for f in found}
                    db.put_settings(conn, {"repos": sorted(repos)}); print(f"Now tracking {len(repos)} repos")
        case "tracker":
            since, until = window(a)
            members = db.list_members(conn)
            try:
                by_login, status = fetch_tasks(settings, members, since, until)
            except TrackerError as err:
                sys.exit(f"Tracker not working: {err}")
            print(status)
            for mm in members:
                t = by_login.get(mm["github"])
                print(f"  {mm['name']:<20} " + (f"{len(t['tasks_done'])} done, {len(t['tasks_attention'])} need attention  {', '.join(t['flags'])}" if t else "no tasks found"))
        case "review":
            mm = find_member(conn, a.github)
            data = json.loads(Path(a.file).read_text())
            db.put_review(conn, mm["id"], a.cycle or settings["review_cycle"], data); print(f"Saved review draft for {mm['name']}")
        case "last-week":
            print(*last_week())
        case "tracker-ids" | "notion-ids":
            print(json.dumps({mm["github"]: mm["tracker_id"] for mm in db.list_members(conn) if mm["tracker_id"]}, indent=1))
        case "collect" | "weekly":
            since, until = window(a)
            if not db.list_members(conn):
                print("No active members. Run `team-review context` for setup steps.", file=sys.stderr); return 1
            try:
                out = run_collect(conn, since, until)
            except CollectError as err:
                print(err, file=sys.stderr); return 1
            ts = out["tasks_status"]
            if a.cmd == "collect" and a.out == "-":
                print(json.dumps(out, indent=1, ensure_ascii=False))
            else:
                path = save(out, Path(a.out) if getattr(a, "out", None) else default_gh_path(since))
                print(f"GitHub: {len(out['engineers'])} members, {since}..{until} -> {path}", file=sys.stderr)
            print(f"Tasks: {ts['message']}" + ("  (agent: fetch tasks via your connector)" if ts.get("agent_should_fetch") else ""), file=sys.stderr)
            if a.cmd == "weekly":
                text_path = default_text_path(since)
                text = json.loads(text_path.read_text()) if text_path.exists() else {}
                extras = describe_extras(import_extras(conn, since, until))
                names = import_week(conn, out, text)
                print(f"Imported {since}..{until} for {len(names)} members" + (" (with text.json)" if text else " (automatic summaries)"), file=sys.stderr)
                if extras:
                    print(f"Also loaded: {extras}", file=sys.stderr)
                report(conn, since)
        case "import":
            since, _ = last_week()
            gh_path = Path(a.gh_json) if a.gh_json else default_gh_path(since)
            if not gh_path.exists():
                sys.exit(f"{gh_path} not found. Run `team-review collect` first.")
            gh = json.loads(gh_path.read_text())
            text_path = Path(a.text_json) if a.text_json else default_text_path(gh["window"]["since"])
            text = json.loads(text_path.read_text()) if text_path.exists() else {}
            extras = describe_extras(import_extras(conn, gh["window"]["since"], gh["window"]["until"]))
            names = import_week(conn, gh, text)
            print(f"Imported {gh['window']['since']}..{gh['window']['until']} for {len(names)} members: {', '.join(names)}")
            if extras:
                print(f"Also loaded: {extras}")
            report(conn, gh["window"]["since"])
        case "reports":
            n = import_reports(conn, json.loads(Path(a.file).read_text()))
            print(f"Imported {n} daily report day(s)")
        case "availability":
            try:
                n = import_availability(conn, json.loads(Path(a.file).read_text()))
            except (ValueError, KeyError) as err:
                sys.exit(f"Bad availability file: {err}")
            print(f"Imported {n} time-away entr{'y' if n == 1 else 'ies'}. Re-run `team-review import` (or backfill) so weekly flags take it into account.")
        case "backfill":
            if not db.list_members(conn):
                print("No active members. Run `team-review context` for setup steps.", file=sys.stderr); return 1
            start = date.fromisoformat(a.since) if a.since else cycle_start(settings["review_cycle"])
            end = date.fromisoformat(a.until) if a.until else date.fromisoformat(last_week()[1])
            try:
                results = backfill(conn, start, end, refetch=a.refetch)
            except CollectError as err:
                print(err, file=sys.stderr); return 1
            need = [r["week"] for r in results if r["agent_should_fetch"]]
            print(f"Backfilled {len(results)} week(s): {results[0]['week'] if results else '-'} .. {results[-1]['until'] if results else '-'}")
            if need:
                print(f"Tracker tasks were not fetched for {len(need)} week(s): the agent should add them via text.json (playbook § Backfill).")
        case "publish":
            import subprocess
            from . import publish
            res = publish.build(conn)
            print(f"Built {res['dir']}: {res['files']} data files, {len(res['viewers'])} people can sign in")
            for email, who in sorted(res["viewers"].items(), key=lambda x: x[1]):
                print(f"  {email:<36} {'manager (all pages)' if who == 'manager' else 'own page only'}")
            if res["no_email"]:
                print("No email, so they can't sign in yet (team-review member edit LOGIN --email ...): " + ", ".join(res["no_email"]))
            for m in res["missing"]:
                print("Missing: " + m)
            if a.deploy:
                if res["missing"]:
                    sys.exit("Not deploying until the settings above are set")
                return subprocess.run(["npx", "--yes", "wrangler@4", "deploy"], cwd=res["dir"]).returncode
        case "prep":
            from .insights import prep
            print(json.dumps(prep(conn, find_member(conn, a.github)["id"]), indent=1, ensure_ascii=False))
        case "oneonone" if a.ocmd == "import":
            created, updated = import_one_on_ones(conn, json.loads(Path(a.file).read_text()))
            print(f"1:1s from meeting notes: {created} new, {updated} updated")
        case "oneonone":
            mm = find_member(conn, a.github)
            prev = db.last_one_on_one(conn, mm["id"])
            carried = [f for f in (prev["followups"] if prev else []) if not f.get("done")]
            o = db.add_one_on_one(conn, mm["id"], a.date or date.today().isoformat(), a.notes,
                                  carried + [{"text": t, "done": False} for t in a.followup])
            print(f"Logged 1:1 with {mm['name']} on {o['date']} ({len(o['followups'])} follow-ups)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
