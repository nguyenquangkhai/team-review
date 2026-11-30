"""Jira Cloud adapter (REST v3, /search/jql).

Tokens: JIRA_EMAIL and JIRA_API_TOKEN (https://id.atlassian.com/manage-profile/security/api-tokens).
config:
  base_url         required, e.g. "https://acme.atlassian.net"
  jql              optional extra filter, e.g. "project in (ENG, OPS)"
  review_statuses  default ["In Review", "Code Review", "QA"]
Members' tracker ids are Atlassian account ids.
"""

import base64
import urllib.parse

from . import env, http_json, need

FIELDS = "summary,status,duedate,resolutiondate,updated,assignee"


def fetch(config: dict, user_ids: list[str], since: str, until: str) -> list[dict]:
    need(config, "base_url")
    base = config["base_url"].rstrip("/")
    auth = base64.b64encode(f"{env('JIRA_EMAIL')}:{env('JIRA_API_TOKEN')}".encode()).decode()
    review = set(config.get("review_statuses", ["In Review", "Code Review", "QA"]))
    ids = ", ".join(f'"{u}"' for u in user_ids)
    jql = f'assignee in ({ids}) AND (statusCategory != Done OR resolutiondate >= "{since}")'
    if config.get("jql"):
        jql = f"({config['jql']}) AND {jql}"

    issues, token = [], None
    while True:
        q = {"jql": jql, "fields": FIELDS, "maxResults": 100, **({"nextPageToken": token} if token else {})}
        r = http_json("GET", f"{base}/rest/api/3/search/jql?{urllib.parse.urlencode(q)}", {"Authorization": f"Basic {auth}"})
        issues += r.get("issues", [])
        token = r.get("nextPageToken")
        if r.get("isLast", True) or not token:
            break

    out = []
    for i in issues:
        f = i["fields"]
        cat = ((f.get("status") or {}).get("statusCategory") or {}).get("key")
        name = (f.get("status") or {}).get("name", "")
        state = "done" if cat == "done" else "review" if name in review else "open"
        out.append({"assignee": (f.get("assignee") or {}).get("accountId"), "name": f"{i['key']} {f.get('summary', '')}",
                    "url": f"{base}/browse/{i['key']}", "state": state, "due": f.get("duedate"),
                    "completed": f.get("resolutiondate"), "updated": f.get("updated")})
    return out
