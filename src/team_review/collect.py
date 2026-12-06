"""Collect a week's GitHub activity (PRs, reviews, assigned issues) for active members.

Reads each tracked repo's PR and issue lists directly instead of using GitHub search,
because search silently hides some accounts. Requires an authenticated `gh` CLI.
"""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone


class CollectError(RuntimeError):
    pass


PR_NODE = """number title url state isDraft createdAt mergedAt closedAt updatedAt
  additions deletions author { login } headRefName labels(first: 10) { nodes { name } }
  reviews(first: 100) { nodes { author { login } state submittedAt comments { totalCount } } }"""

ISSUE_NODE = """number title url state createdAt closedAt updatedAt
  assignees(first: 10) { nodes { login } }
  labels(first: 10) { nodes { name } }
  milestone { title }"""

PR_QUERY = """query($owner: String!, $repo: String!, $after: String, $states: [PullRequestState!]) {
  repository(owner: $owner, name: $repo) {
    pullRequests(first: 50, after: $after, states: $states, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor } nodes { %s } } } }""" % PR_NODE

ISSUE_QUERY = """query($owner: String!, $repo: String!, $after: String, $since: DateTime, $states: [IssueState!]) {
  repository(owner: $owner, name: $repo) {
    issues(first: 100, after: $after, states: $states, filterBy: {since: $since},
           orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor } nodes { %s } } } }""" % ISSUE_NODE


def gql(query, **vars):
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for k, v in vars.items():
        if v is None:
            continue
        if isinstance(v, list):
            for x in v:
                args += ["-f", f"{k}[]={x}"]
        else:
            args += ["-f", f"{k}={v}"]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise CollectError(f"GitHub query failed ({vars.get('repo')}): {r.stderr.strip()}")
    return json.loads(r.stdout)["data"]["repository"]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def fetch_repo(owner, repo, lo):
    """PRs updated since lo + all open PRs; issues updated since lo + all open issues."""
    prs, after = {}, None
    while True:  # recently updated PRs, newest first; stop once older than window
        page = gql(PR_QUERY, owner=owner, repo=repo, after=after)["pullRequests"]
        done = False
        for p in page["nodes"]:
            if ts(p["updatedAt"]) < lo:
                done = True
                break
            prs[p["url"]] = p
        if done or not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    after = None
    while True:  # every open PR, so stale ones show up even if untouched
        page = gql(PR_QUERY, owner=owner, repo=repo, after=after, states=["OPEN"])["pullRequests"]
        for p in page["nodes"]:
            prs.setdefault(p["url"], p)
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]

    issues = {}
    for since, states in ((lo.isoformat(), None), (None, ["OPEN"])):
        after = None
        while True:
            page = gql(ISSUE_QUERY, owner=owner, repo=repo, after=after, since=since, states=states)["issues"]
            for i in page["nodes"]:
                issues.setdefault(i["url"], i)
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
    for p in prs.values():
        p["repo"] = repo
    for i in issues.values():
        i["repo"] = repo
    return list(prs.values()), list(issues.values())


def hours(a, b):
    return round((b - a).total_seconds() / 3600, 1)


def login_of(x):
    return (x or {}).get("login", "").lower()


def summarize(eng, prs, issues, th, lo, hi, now):
    """One person's week. For past weeks, "open" and "stale" are as of the end of the week, not today."""
    me = eng["github"].lower()
    in_win = lambda t: t is not None and lo <= t < hi
    ref = min(now, hi)
    day = lambda t: t.astimezone(lo.tzinfo).date().isoformat()
    daily: dict[str, dict] = {}
    areas: dict[str, dict] = {}

    def bump(t, key, n=1):
        d = daily.setdefault(day(t), {"merged": 0, "opened": 0, "reviews": 0})
        d[key] += n

    def area(repo, key):
        a = areas.setdefault(repo, {"authored": 0, "reviewed": 0})
        a[key] += 1

    merged, opened, still_open, stale, big, first_review_h = [], [], [], [], [], []
    reviewed, reviews_given, review_comments = [], 0, 0

    for p in prs:
        author = login_of(p["author"])
        item = {"repo": p["repo"], "title": p["title"], "url": p["url"],
                "lines": p["additions"] + p["deletions"], "branch": p.get("headRefName") or "",
                "labels": [l["name"] for l in (p.get("labels") or {}).get("nodes", [])]}
        if author == me:
            created, merged_at = ts(p["createdAt"]), ts(p["mergedAt"])
            others = [r for r in p["reviews"]["nodes"] if login_of(r["author"]) not in (me, "") and r["submittedAt"]]
            first = min((ts(r["submittedAt"]) for r in others), default=None)
            if in_win(created):
                opened.append(item)
                bump(created, "opened")
                if first:
                    first_review_h.append(hours(created, first))
            if in_win(merged_at):
                merged.append({**item, "cycle_hours": hours(created, merged_at),
                               "reviewers": sorted({login_of(r["author"]) for r in others})})
                bump(merged_at, "merged")
                area(p["repo"], "authored")
                if item["lines"] >= th["big_pr_lines"]:
                    big.append(item)
            ended = ts(p["mergedAt"]) or ts(p["closedAt"])
            if created < ref and (ended is None or ended >= ref):
                age = round((ref - created).total_seconds() / 86400, 1)
                o = {**item, "age_days": age, "draft": p["isDraft"], "reviews_received": len(others)}
                still_open.append(o)
                if age >= th["stale_pr_days"] and not p["isDraft"]:
                    stale.append(o)
        else:
            mine = [r for r in p["reviews"]["nodes"]
                    if login_of(r["author"]) == me and in_win(ts(r["submittedAt"]))]
            if mine:
                for r in mine:
                    bump(ts(r["submittedAt"]), "reviews")
                area(p["repo"], "reviewed")
                c = sum(r["comments"]["totalCount"] for r in mine)
                reviews_given += len(mine)
                review_comments += c
                reviewed.append({**item, "author": author, "comments": c,
                                 "states": sorted({r["state"] for r in mine})})

    iss_closed, iss_open, iss_stale = [], [], []
    for i in issues:
        if me not in {login_of(a) for a in i["assignees"]["nodes"]}:
            continue
        item = {"repo": i["repo"], "title": i["title"], "url": i["url"],
                "labels": [l["name"] for l in i["labels"]["nodes"]]}
        closed = ts(i["closedAt"])
        if in_win(closed):
            iss_closed.append(item)
        elif ts(i["createdAt"]) < ref and (closed is None or closed >= ref):
            touched = ts(i["updatedAt"]) if ts(i["updatedAt"]) <= ref else ts(i["createdAt"])
            idle = round((ref - touched).total_seconds() / 86400, 1)
            o = {**item, "idle_days": idle, "milestone": (i["milestone"] or {}).get("title")}
            iss_open.append(o)
            if idle >= th["stale_task_days"]:
                iss_stale.append(o)

    flags = []
    if not merged and not opened and not reviews_given:
        flags.append("No GitHub activity in the tracked repos this week")
    if stale:
        flags.append(f"{len(stale)} PR(s) open ≥{th['stale_pr_days']} days")
    slow = [h for h in first_review_h if h > th["slow_first_review_hours"]]
    if slow:
        flags.append(f"{len(slow)} PR(s) waited >{th['slow_first_review_hours']}h for first review")
    if big:
        flags.append(f"{len(big)} merged PR(s) ≥{th['big_pr_lines']} lines")
    if (merged or opened) and reviews_given == 0:
        flags.append("Shipped code but gave no reviews")
    if iss_stale:
        flags.append(f"{len(iss_stale)} assigned issue(s) idle ≥{th['stale_task_days']} days")

    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
    sizes = sorted(m["lines"] for m in merged)
    return {
        "github": eng["github"],
        "metrics": {
            "prs_opened": len(opened), "prs_merged": len(merged), "prs_open_now": len(still_open),
            "prs_stale": len(stale), "median_pr_lines": sizes[len(sizes) // 2] if sizes else None,
            "avg_cycle_hours": avg([m["cycle_hours"] for m in merged]),
            "avg_first_review_hours": avg(first_review_h),
            "reviews_given": reviews_given, "prs_reviewed": len(reviewed), "review_comments": review_comments,
            "issues_closed": len(iss_closed), "issues_open": len(iss_open), "issues_stale": len(iss_stale),
        },
        "merged": merged, "opened": opened, "open_prs": still_open, "reviewed": reviewed,
        "issues_closed": iss_closed, "issues_open": iss_open, "flags": flags,
        "daily": dict(sorted(daily.items())), "areas": areas,
    }


def parse_tz(tz: str) -> timezone:
    sign = 1 if tz[0] == "+" else -1
    hh, mm = tz[1:].split(":")
    return timezone(sign * timedelta(hours=int(hh), minutes=int(mm)))


def bounds(settings: dict, since: str, until: str) -> tuple[datetime, datetime]:
    tz = parse_tz(settings["tz"])
    return (datetime.fromisoformat(since).replace(tzinfo=tz),
            datetime.fromisoformat(until).replace(tzinfo=tz) + timedelta(days=1))


def fetch_all(settings: dict, lo: datetime) -> tuple[list, list]:
    """Every PR and issue updated since `lo`, plus everything open now, across the tracked repos."""
    if not settings["repos"]:
        raise CollectError("No repos configured. Add them on the Settings page.")
    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(lambda r: fetch_repo(settings["owner"], r, lo), settings["repos"]))
    return [p for r in results for p in r[0]], [i for r in results for i in r[1]]


def summarize_week(members: list[dict], settings: dict, prs: list, issues: list, since: str, until: str) -> dict:
    lo, hi = bounds(settings, since, until)
    now = datetime.now(UTC)
    return {
        "window": {"since": since, "until": until, "tz": settings["tz"]},
        "engineers": {m["github"]: {"name": m["name"], **summarize(m, prs, issues, settings["thresholds"], lo, hi, now)}
                      for m in members},
    }


def collect(members: list[dict], settings: dict, since: str, until: str) -> dict:
    """members: [{name, github, ...}]; since/until: inclusive YYYY-MM-DD in settings['tz']."""
    prs, issues = fetch_all(settings, bounds(settings, since, until)[0])
    return summarize_week(members, settings, prs, issues, since, until)
