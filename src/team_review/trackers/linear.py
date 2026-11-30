"""Linear adapter (GraphQL API).

Token: LINEAR_API_KEY (Settings → Security & access → Personal API keys).
config:
  review_states  default ["In Review"]   (state names counted as in review)
  team_keys      optional list, e.g. ["ENG"], to limit to some teams
Members' tracker ids are Linear user ids.
"""

from . import env, http_json

QUERY = """query($ids: [ID!], $since: DateTimeOrDuration, $after: String, $teams: [String!]) {
  issues(first: 100, after: $after, filter: {
    assignee: {id: {in: $ids}},
    team: {key: {in: $teams}},
    or: [{completedAt: {gte: $since}}, {state: {type: {nin: ["completed", "canceled"]}}}]
  }) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title url dueDate completedAt updatedAt state { name type } assignee { id } }
  }
}"""


def fetch(config: dict, user_ids: list[str], since: str, until: str) -> list[dict]:
    key = env("LINEAR_API_KEY")
    review = set(config.get("review_states", ["In Review"]))
    query = QUERY if config.get("team_keys") else QUERY.replace("    team: {key: {in: $teams}},\n", "")
    nodes, after = [], None
    while True:
        variables = {"ids": user_ids, "since": since, "after": after, **({"teams": config["team_keys"]} if config.get("team_keys") else {})}
        r = http_json("POST", "https://api.linear.app/graphql", {"Authorization": key}, {"query": query, "variables": variables})
        if r.get("errors"):
            from . import TrackerError
            raise TrackerError(f"Linear: {r['errors'][0].get('message')}")
        page = r["data"]["issues"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]

    out = []
    for n in nodes:
        t = n["state"]["type"]
        state = "done" if t == "completed" else "review" if n["state"]["name"] in review else "open"
        if t == "canceled":
            continue
        out.append({"assignee": (n.get("assignee") or {}).get("id"), "name": f"{n['identifier']} {n['title']}",
                    "url": n["url"], "state": state, "due": n.get("dueDate"), "completed": n.get("completedAt"),
                    "updated": n["updatedAt"]})
    return out
