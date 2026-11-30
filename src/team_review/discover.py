"""Setup helpers for onboarding: health checks, GitHub team import, repo suggestions."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta


def gh(*args: str, timeout: int = 30) -> tuple[bool, str]:
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "GitHub CLI `gh` is not installed (https://cli.github.com)"
    except subprocess.TimeoutExpired:
        return False, "timed out"
    return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr).strip()


def gh_json(*args: str):
    """Run gh and parse JSON. With --paginate, gh prints one value per page: lists are concatenated."""
    ok, out = gh(*args)
    if not ok:
        raise RuntimeError(out)
    dec, i, values = json.JSONDecoder(), 0, []
    while i < len(out):
        if out[i].isspace():
            i += 1; continue
        v, i = dec.raw_decode(out, i)
        values.append(v)
    if len(values) > 1 and all(isinstance(v, list) for v in values):
        return [x for v in values for x in v]
    return values[0] if values else None


# ---- doctor ---------------------------------------------------------------

def doctor(settings: dict, members: list[dict]) -> list[tuple[str, str]]:
    """Return [(level, message)] with level in ok | warn | fail."""
    out: list[tuple[str, str]] = []
    ok, msg = gh("auth", "status")
    if not ok:
        return [("fail", f"GitHub CLI not ready: {msg.splitlines()[0] if msg else 'run `gh auth login`'}")]
    out.append(("ok", "GitHub CLI is installed and logged in"))

    org = settings["owner"]
    if not org:
        out.append(("fail", "No GitHub organization set: `team-review setup --org <org>`"))
    else:
        ok, msg = gh("api", f"orgs/{org}", "--jq", ".login")
        out.append(("ok", f"Organization {org} is reachable") if ok else ("fail", f"Can't reach organization {org}: {msg}"))

    if not settings["repos"]:
        out.append(("fail", "No repos tracked: `team-review repos suggest` then `team-review repos add ...`"))
    elif org:
        def check(r):
            return r, gh("api", f"repos/{org}/{r}", "--jq", ".full_name")[0]
        with ThreadPoolExecutor(8) as ex:
            bad = [r for r, ok in ex.map(check, settings["repos"]) if not ok]
        out.append(("fail", f"Repos not found or no access: {', '.join(bad)}") if bad
                   else ("ok", f"All {len(settings['repos'])} tracked repos are accessible"))

    active = [m for m in members if m["active"]]
    if not active:
        out.append(("fail", "No active members: `team-review member add NAME GITHUB` or `member add-team TEAM`"))
    else:
        def check_member(m):
            exists = gh("api", f"users/{m['github']}", "--jq", ".login")[0]
            in_org = bool(org) and gh("api", f"orgs/{org}/members/{m['github']}", "--silent")[0]
            return m, exists, in_org
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(check_member, active))
        missing = [m["github"] for m, e, _ in res if not e]
        outside = [m["github"] for m, e, o in res if e and org and not o]
        if missing:
            out.append(("fail", f"GitHub logins that don't exist: {', '.join(missing)}"))
        if outside:
            out.append(("warn", f"Not visible as {org} members (private membership or wrong account?): {', '.join(outside)}"))
        if not missing:
            out.append(("ok", f"{len(active)} active members, all GitHub logins exist"))
        no_tracker = [m["name"] for m in active if not m["tracker_id"]]
        if settings["tasks"]["source"] not in ("none", "github") and no_tracker:
            out.append(("warn", f"No task-tracker user id for: {', '.join(no_tracker)}"))

    src = settings["tasks"]["source"]
    out.append(("ok", f"Task tracker: {src}") if src != "none"
               else ("warn", "No task tracker configured (GitHub issues are still collected): `team-review setup --tasks-source ...`"))
    return out


# ---- GitHub team import ---------------------------------------------------

def github_team(org: str, team_slug: str) -> list[dict]:
    """Members of a GitHub team as [{github, name}]."""
    logins = gh_json("api", f"orgs/{org}/teams/{team_slug}/members", "--paginate", "--jq", "[.[].login]")

    def name(login):
        ok, n = gh("api", f"users/{login}", "--jq", ".name // \"\"")
        return {"github": login, "name": (n if ok and n else login)}
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(name, logins or []))


# ---- repo suggestions -----------------------------------------------------

RECENT_PRS = """query($owner: String!, $repo: String!) {
  repository(owner: $owner, name: $repo) {
    pullRequests(first: 100, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes { updatedAt author { login } reviews(first: 30) { nodes { author { login } } } } } } }"""


def suggest_repos(org: str, logins: list[str], days: int = 60, max_repos: int = 200) -> list[dict]:
    """Org repos where these people authored or reviewed PRs in the last `days`, busiest first."""
    since = datetime.now(UTC) - timedelta(days=days)
    rows = gh_json("api", f"orgs/{org}/repos?per_page=100&sort=pushed", "--paginate",
                   "--jq", "[.[] | select(.archived | not) | {name, pushed_at}]")
    candidates = [r["name"] for r in rows if r["pushed_at"] and datetime.fromisoformat(r["pushed_at"].replace("Z", "+00:00")) >= since][:max_repos]
    team = {l.lower() for l in logins}

    def score(repo):
        ok, out = gh("api", "graphql", "-f", f"query={RECENT_PRS}", "-f", f"owner={org}", "-f", f"repo={repo}")
        if not ok:
            return None
        nodes = json.loads(out)["data"]["repository"]["pullRequests"]["nodes"]
        authored, reviewed, people = 0, 0, set()
        for p in nodes:
            if datetime.fromisoformat(p["updatedAt"].replace("Z", "+00:00")) < since:
                break
            a = ((p["author"] or {}).get("login") or "").lower()
            if a in team:
                authored += 1; people.add(a)
            for r in p["reviews"]["nodes"]:
                rl = ((r["author"] or {}).get("login") or "").lower()
                if rl in team and rl != a:
                    reviewed += 1; people.add(rl)
        if authored or reviewed:
            return {"repo": repo, "prs_authored": authored, "reviews": reviewed, "people": sorted(people)}
        return None

    with ThreadPoolExecutor(8) as ex:
        found = [r for r in ex.map(score, candidates) if r]
    return sorted(found, key=lambda r: -(r["prs_authored"] * 2 + r["reviews"]))
