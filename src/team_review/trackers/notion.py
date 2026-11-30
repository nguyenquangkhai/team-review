"""Notion adapter (API version 2025-09-03, data sources).

Token: NOTION_TOKEN (an internal integration shared with the tasks database).
config:
  data_source_id   required: the tasks data source id (collection://<id> in Notion URLs/MCP, or from the API)
  person_property  default "Owner"  (people property holding the assignee)
  status_property  default "Status"; status_type "status" (default) or "select"
  done_statuses    default ["Done"]
  review_statuses  default []        (e.g. ["Ready for test/review", "Testing"])
  open_statuses    default ["To do", "In progress"]
  due_property     default "Due"
  completed_property  optional date property; falls back to last_edited_time
Members' tracker ids are Notion user ids.
"""

from . import env, http_json, need

API = "https://api.notion.com/v1"
VERSION = "2025-09-03"


def _query(token: str, ds: str, flt: dict) -> list[dict]:
    pages, cursor = [], None
    while True:
        body = {"filter": flt, "page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        r = http_json("POST", f"{API}/data_sources/{ds}/query",
                      {"Authorization": f"Bearer {token}", "Notion-Version": VERSION}, body)
        pages += r.get("results", [])
        if not r.get("has_more"):
            return pages
        cursor = r["next_cursor"]


def _title(props: dict) -> str:
    for p in props.values():
        if p.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in p["title"]) or "(untitled)"
    return "(untitled)"


def _date(props: dict, name: str | None) -> str | None:
    p = props.get(name or "", {})
    return (p.get("date") or {}).get("start") if p.get("type") == "date" else None


def fetch(config: dict, user_ids: list[str], since: str, until: str) -> list[dict]:
    need(config, "data_source_id")
    token = env("NOTION_TOKEN")
    ds = config["data_source_id"].removeprefix("collection://")
    person = config.get("person_property", "Owner")
    status, stype = config.get("status_property", "Status"), config.get("status_type", "status")
    done = config.get("done_statuses", ["Done"])
    review = config.get("review_statuses", [])
    open_ = config.get("open_statuses", ["To do", "In progress"])

    people = {"or": [{"property": person, "people": {"contains": u}} for u in user_ids]}
    st = lambda names: {"or": [{"property": status, stype: {"equals": n}} for n in names]}
    pages = _query(token, ds, {"and": [people, st(open_ + review)]}) if open_ + review else []
    pages += _query(token, ds, {"and": [people, st(done),
                                        {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": since}}]})
    out = []
    for pg in pages:
        props = pg.get("properties", {})
        sname = ((props.get(status, {}).get(stype)) or {}).get("name", "")
        state = "done" if sname in done else "review" if sname in review else "open"
        assignees = [p["id"] for p in props.get(person, {}).get("people", [])]
        for a in assignees:
            if a in user_ids:
                out.append({"assignee": a, "name": _title(props), "url": pg.get("url", ""), "state": state,
                            "due": _date(props, config.get("due_property", "Due")),
                            "completed": _date(props, config.get("completed_property")) or (pg["last_edited_time"] if state == "done" else None),
                            "updated": pg.get("last_edited_time")})
    return out
