"""SQLite storage: members, settings, weekly digests, daily activity, daily reports, time away, 1:1s, notes, goals, review drafts."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from . import paths


def current_cycle(today: date | None = None) -> str:
    today = today or date.today()
    return f"{today.year}-H{1 if today.month <= 6 else 2}"


DEFAULT_SETTINGS = {
    "owner": "",                       # GitHub organization
    "tz": "+00:00",                    # UTC offset used for week boundaries
    "repos": [],                       # repo names inside `owner`
    "thresholds": {"stale_pr_days": 5, "slow_first_review_hours": 24, "big_pr_lines": 800, "stale_task_days": 14,
                   "stuck_review_days": 7, "repeat_report_days": 7},
    "one_on_one_days": 30,             # 1:1 rhythm; talking points collect "since the last 1:1"
    "pr_kinds": {},                    # extra title regexes per maintenance kind, e.g. {"security": ["pentest"]}
    "review_cycle": "",                # empty = current half-year, e.g. 2026-H2
    # Task tracker. source: none | github | notion | jira | linear | other.
    # config: adapter settings (ids, property names, status names); tokens come from env vars, never stored here.
    # notes: free text for agents (how to read an "other" tracker, quirks).
    "tasks": {"source": "none", "config": {}, "notes": ""},
    # Read-only copy on Cloudflare (`team-review publish`): managers see everything, members only their own page.
    # access_team / access_aud: the Cloudflare Access team name and the application's AUD tag.
    # domain: a custom hostname in a zone on the same account (empty = <worker>.<subdomain>.workers.dev).
    "publish": {"worker_name": "team-review", "managers": [], "access_team": "", "access_aud": "", "domain": ""},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT '',
  github TEXT NOT NULL UNIQUE COLLATE NOCASE,
  tracker_id TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS digests (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  week TEXT NOT NULL,
  week_end TEXT NOT NULL,
  label TEXT NOT NULL,
  metrics TEXT NOT NULL DEFAULT '{}',
  flags TEXT NOT NULL DEFAULT '[]',
  summary TEXT NOT NULL DEFAULT '',
  signals TEXT NOT NULL DEFAULT '[]',
  questions TEXT NOT NULL DEFAULT '[]',
  merged TEXT NOT NULL DEFAULT '[]',
  open_prs TEXT NOT NULL DEFAULT '[]',
  reviewed TEXT NOT NULL DEFAULT '[]',
  tasks_done TEXT NOT NULL DEFAULT '[]',
  tasks_attention TEXT NOT NULL DEFAULT '[]',
  link_url TEXT NOT NULL DEFAULT '',
  discuss INTEGER NOT NULL DEFAULT 0,
  prose_source TEXT NOT NULL DEFAULT 'agent',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (member_id, week)
);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  date TEXT NOT NULL,
  week TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  done_at TEXT
);
CREATE TABLE IF NOT EXISTS daily_activity (
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  merged INTEGER NOT NULL DEFAULT 0,
  opened INTEGER NOT NULL DEFAULT 0,
  reviews INTEGER NOT NULL DEFAULT 0,
  tasks_done INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (member_id, date)
);
CREATE TABLE IF NOT EXISTS repo_activity (
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  week TEXT NOT NULL,
  repo TEXT NOT NULL,
  authored INTEGER NOT NULL DEFAULT 0,
  reviewed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (member_id, week, repo)
);
CREATE TABLE IF NOT EXISTS daily_reports (
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  has_text INTEGER NOT NULL DEFAULT 0,
  new_items TEXT NOT NULL DEFAULT '[]',
  blocked TEXT NOT NULL DEFAULT '[]',
  topics TEXT NOT NULL DEFAULT '[]',
  restated INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (member_id, date)
);
CREATE TABLE IF NOT EXISTS one_on_ones (
  id INTEGER PRIMARY KEY,
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  followups TEXT NOT NULL DEFAULT '[]',
  url TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'app',
  edited_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dismissed_one_on_ones (
  url TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS availability (
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  kind TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  hours REAL,
  url TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (member_id, date, kind)
);
CREATE TABLE IF NOT EXISTS reviews (
  member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
  cycle TEXT NOT NULL,
  data TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (member_id, cycle)
);
"""

JSON_DIGEST_FIELDS = ("metrics", "flags", "signals", "questions", "merged", "open_prs", "reviewed", "tasks_done", "tasks_attention")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = path or paths.db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    conn.executescript(SCHEMA)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Upgrade databases created by earlier versions (Notion-specific column names).

    New tables (daily_activity, repo_activity, daily_reports, one_on_ones, availability) need no step here: SCHEMA creates
    them with CREATE TABLE IF NOT EXISTS right after this runs. Add a step for any change to an existing table.
    """
    def cols(t):
        return {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
    if "notion_id" in cols("members"):
        conn.execute("ALTER TABLE members RENAME COLUMN notion_id TO tracker_id")
    if "notion_url" in cols("digests"):
        conn.execute("ALTER TABLE digests RENAME COLUMN notion_url TO link_url")
    if cols("digests") and "prose_source" not in cols("digests"):  # older digests were all agent-written
        conn.execute("ALTER TABLE digests ADD COLUMN prose_source TEXT NOT NULL DEFAULT 'agent'")
    if cols("one_on_ones") and "url" not in cols("one_on_ones"):  # 1:1s imported from meeting notes
        conn.execute("ALTER TABLE one_on_ones ADD COLUMN url TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE one_on_ones ADD COLUMN source TEXT NOT NULL DEFAULT 'app'")
    if cols("one_on_ones") and "edited_at" not in cols("one_on_ones"):  # manager edits survive re-imports
        conn.execute("ALTER TABLE one_on_ones ADD COLUMN edited_at TEXT NOT NULL DEFAULT ''")
    conn.commit()


@contextmanager
def tx(conn: sqlite3.Connection):
    with conn:
        yield conn


# ---- settings -------------------------------------------------------------

def get_settings(conn) -> dict:
    stored = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM settings")}
    s = DEFAULT_SETTINGS | stored
    s["thresholds"] = DEFAULT_SETTINGS["thresholds"] | s["thresholds"]
    s["one_on_one_days"] = int(s["one_on_one_days"] or 30)
    s["tasks"] = DEFAULT_SETTINGS["tasks"] | s["tasks"]
    s["publish"] = DEFAULT_SETTINGS["publish"] | s["publish"]
    s["review_cycle"] = s["review_cycle"] or current_cycle()
    return s


def put_settings(conn, values: dict) -> dict:
    with tx(conn):
        for k, v in values.items():
            if k in DEFAULT_SETTINGS:
                conn.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                             (k, json.dumps(v)))
    return get_settings(conn)


# ---- members --------------------------------------------------------------

def member_dict(r) -> dict:
    return {k: r[k] for k in r.keys()} | {"active": bool(r["active"])}


def list_members(conn, include_archived: bool = False) -> list[dict]:
    q = "SELECT * FROM members" + ("" if include_archived else " WHERE active = 1") + " ORDER BY active DESC, name COLLATE NOCASE"
    return [member_dict(r) for r in conn.execute(q)]


def get_member(conn, member_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    return member_dict(r) if r else None


def add_member(conn, name: str, github: str, role: str = "", tracker_id: str = "", email: str = "") -> dict:
    with tx(conn):
        existing = conn.execute("SELECT id, active FROM members WHERE github = ?", (github,)).fetchone()
        if existing and not existing["active"]:  # re-adding someone archived restores their history
            conn.execute("UPDATE members SET name=?, role=?, tracker_id=?, email=?, active=1, archived_at=NULL WHERE id=?",
                         (name, role, tracker_id, email, existing["id"]))
            return get_member(conn, existing["id"])
        if existing:
            raise ValueError(f"GitHub login {github!r} is already a member")
        cur = conn.execute("INSERT INTO members(name, role, github, tracker_id, email, created_at) VALUES(?,?,?,?,?,?)",
                           (name, role, github, tracker_id, email, now()))
    return get_member(conn, cur.lastrowid)


def update_member(conn, member_id: int, **fields) -> dict | None:
    allowed = {k: v for k, v in fields.items() if k in {"name", "role", "github", "tracker_id", "email"} and v is not None}
    if allowed:
        with tx(conn):
            conn.execute(f"UPDATE members SET {', '.join(f'{k} = ?' for k in allowed)} WHERE id = ?", (*allowed.values(), member_id))
    return get_member(conn, member_id)


def archive_member(conn, member_id: int) -> None:
    with tx(conn):
        conn.execute("UPDATE members SET active = 0, archived_at = ? WHERE id = ?", (now(), member_id))


def restore_member(conn, member_id: int) -> None:
    with tx(conn):
        conn.execute("UPDATE members SET active = 1, archived_at = NULL WHERE id = ?", (member_id,))


def delete_member(conn, member_id: int) -> None:
    """Permanent: also removes their digests, notes, goals and reviews."""
    with tx(conn):
        conn.execute("DELETE FROM members WHERE id = ?", (member_id,))


# ---- digests --------------------------------------------------------------

def digest_dict(r) -> dict:
    d = {k: r[k] for k in r.keys()}
    for f in JSON_DIGEST_FIELDS:
        d[f] = json.loads(d[f])
    d["discuss"] = bool(d["discuss"])
    return d


def upsert_digest(conn, member_id: int, week: str, week_end: str, label: str, prose_source: str = "agent", **fields) -> None:
    """Insert or refresh a week's digest.

    - `discuss` is only set on first insert: after that it's the manager's toggle.
    - An automatic refresh (prose_source="auto") never replaces agent-written summary, signals, questions or
      link, and keeps agent-supplied tasks when the refresh found none.
    """
    cols = {f: json.dumps(fields.get(f, [] if f != "metrics" else {}), ensure_ascii=False) for f in JSON_DIGEST_FIELDS}
    cols |= {"summary": fields.get("summary", ""), "link_url": fields.get("link_url", "")}
    keep_old = "digests.prose_source = 'agent' AND excluded.prose_source = 'auto'"
    def assign(c):
        if c in ("summary", "signals", "questions", "link_url"):
            return f"{c} = CASE WHEN {keep_old} THEN digests.{c} ELSE excluded.{c} END"
        if c in ("tasks_done", "tasks_attention"):
            return f"{c} = CASE WHEN {keep_old} AND excluded.{c} = '[]' THEN digests.{c} ELSE excluded.{c} END"
        return f"{c} = excluded.{c}"
    t = now()
    with tx(conn):
        conn.execute(
            f"""INSERT INTO digests(member_id, week, week_end, label, {', '.join(cols)}, discuss, prose_source, created_at, updated_at)
                VALUES(?, ?, ?, ?, {', '.join('?' * len(cols))}, ?, ?, ?, ?)
                ON CONFLICT(member_id, week) DO UPDATE SET week_end = excluded.week_end, label = excluded.label,
                {', '.join(assign(c) for c in cols)},
                prose_source = CASE WHEN {keep_old} THEN 'agent' ELSE excluded.prose_source END,
                updated_at = excluded.updated_at""",
            (member_id, week, week_end, label, *cols.values(), int(bool(fields.get("discuss"))), prose_source, t, t))


def weeks(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT week, MAX(label) AS label FROM digests GROUP BY week ORDER BY week DESC")]


def digests_for_week(conn, week: str) -> list[dict]:
    return [digest_dict(r) for r in conn.execute("SELECT * FROM digests WHERE week = ?", (week,))]


def digests_for_member(conn, member_id: int) -> list[dict]:
    return [digest_dict(r) for r in conn.execute("SELECT * FROM digests WHERE member_id = ? ORDER BY week", (member_id,))]


def set_discuss(conn, digest_id: int, discuss: bool) -> None:
    with tx(conn):
        conn.execute("UPDATE digests SET discuss = ? WHERE id = ?", (int(discuss), digest_id))


# ---- notes, goals, reviews ------------------------------------------------

def list_notes(conn, member_id: int | None = None, week: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM notes WHERE 1=1", []
    if member_id is not None:
        q += " AND member_id = ?"; args.append(member_id)
    if week is not None:
        q += " AND week = ?"; args.append(week)
    return [dict(r) for r in conn.execute(q + " ORDER BY date DESC, id DESC", args)]


def add_note(conn, member_id: int, kind: str, text: str, date: str, week: str | None) -> dict:
    with tx(conn):
        cur = conn.execute("INSERT INTO notes(member_id, kind, text, date, week, created_at) VALUES(?,?,?,?,?,?)",
                           (member_id, kind, text, date, week, now()))
    return dict(conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone())


def delete_note(conn, note_id: int) -> None:
    with tx(conn):
        conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))


def list_goals(conn, member_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM goals WHERE member_id = ? ORDER BY id", (member_id,))]


def add_goal(conn, member_id: int, text: str) -> dict:
    with tx(conn):
        cur = conn.execute("INSERT INTO goals(member_id, text, created_at) VALUES(?,?,?)", (member_id, text, now()))
    return dict(conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone())


def set_goal_status(conn, goal_id: int, status: str) -> None:
    with tx(conn):
        conn.execute("UPDATE goals SET status = ?, done_at = ? WHERE id = ?", (status, now() if status == "done" else None, goal_id))


def delete_goal(conn, goal_id: int) -> None:
    with tx(conn):
        conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))


def get_review(conn, member_id: int, cycle: str) -> dict:
    r = conn.execute("SELECT data FROM reviews WHERE member_id = ? AND cycle = ?", (member_id, cycle)).fetchone()
    return json.loads(r["data"]) if r else {}


def put_review(conn, member_id: int, cycle: str, data: dict) -> dict:
    with tx(conn):
        conn.execute("""INSERT INTO reviews(member_id, cycle, data, updated_at) VALUES(?,?,?,?)
                        ON CONFLICT(member_id, cycle) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at""",
                     (member_id, cycle, json.dumps(data, ensure_ascii=False), now()))
    return data


# ---- daily activity, repo activity ----------------------------------------

def put_week_activity(conn, member_id: int, since: str, until: str, daily: dict, tasks_done: list, areas: dict) -> None:
    """Replace one member's per-day counts and per-repo counts for a week (re-imports stay clean)."""
    days: dict[str, dict] = {d: dict(v) for d, v in daily.items() if since <= d <= until}
    for t in tasks_done:
        d = t.get("date")
        if d and since <= d <= until:
            days.setdefault(d, {}).setdefault("tasks_done", 0)
            days[d]["tasks_done"] += 1
    with tx(conn):
        conn.execute("DELETE FROM daily_activity WHERE member_id = ? AND date BETWEEN ? AND ?", (member_id, since, until))
        conn.executemany("INSERT INTO daily_activity(member_id, date, merged, opened, reviews, tasks_done) VALUES(?,?,?,?,?,?)",
                         [(member_id, d, v.get("merged", 0), v.get("opened", 0), v.get("reviews", 0), v.get("tasks_done", 0))
                          for d, v in sorted(days.items())])
        conn.execute("DELETE FROM repo_activity WHERE member_id = ? AND week = ?", (member_id, since))
        conn.executemany("INSERT INTO repo_activity(member_id, week, repo, authored, reviewed) VALUES(?,?,?,?,?)",
                         [(member_id, since, r, v.get("authored", 0), v.get("reviewed", 0)) for r, v in sorted(areas.items())])


def daily_activity(conn, member_id: int, start: str, end: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT date, merged, opened, reviews, tasks_done FROM daily_activity "
                                          "WHERE member_id = ? AND date BETWEEN ? AND ? ORDER BY date", (member_id, start, end))]


def repo_activity(conn, member_id: int, start: str, end: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT week, repo, authored, reviewed FROM repo_activity "
                                          "WHERE member_id = ? AND week BETWEEN ? AND ? ORDER BY week, repo", (member_id, start, end))]


def digests_between(conn, member_id: int, start: str, end: str) -> list[dict]:
    """Digests whose week starts inside [start, end]."""
    return [digest_dict(r) for r in conn.execute("SELECT * FROM digests WHERE member_id = ? AND week BETWEEN ? AND ? ORDER BY week",
                                                 (member_id, start, end))]


# ---- daily reports --------------------------------------------------------

REPORT_TEXT_FIELDS = ("new_items", "blocked", "topics", "restated", "total")


def report_dict(r) -> dict:
    d = {k: r[k] for k in r.keys()}
    for f in ("new_items", "blocked", "topics"):
        d[f] = json.loads(d[f])
    d["has_text"] = bool(d["has_text"])
    return d


def put_report(conn, member_id: int, day: str, status: str = "", url: str = "", **text) -> None:
    """Upsert one daily report. A status-only update (no text fields) keeps text read earlier."""
    has_text = any(k in text for k in REPORT_TEXT_FIELDS)
    vals = {"new_items": json.dumps(text.get("new_items", []), ensure_ascii=False),
            "blocked": json.dumps(text.get("blocked", []), ensure_ascii=False),
            "topics": json.dumps([t.strip().lower() for t in text.get("topics", []) if t.strip()], ensure_ascii=False),
            "restated": int(text.get("restated", 0)), "total": int(text.get("total", 0))}
    with tx(conn):
        conn.execute(
            f"""INSERT INTO daily_reports(member_id, date, status, url, has_text, {', '.join(vals)}, updated_at)
                VALUES(?, ?, ?, ?, ?, {', '.join('?' * len(vals))}, ?)
                ON CONFLICT(member_id, date) DO UPDATE SET status = excluded.status,
                url = CASE WHEN excluded.url = '' THEN daily_reports.url ELSE excluded.url END,
                has_text = MAX(daily_reports.has_text, excluded.has_text),
                {', '.join(f"{c} = CASE WHEN excluded.has_text = 1 THEN excluded.{c} ELSE daily_reports.{c} END" for c in vals)},
                updated_at = excluded.updated_at""",
            (member_id, day, status, url, int(has_text), *vals.values(), now()))


def reports_between(conn, member_id: int, start: str, end: str) -> list[dict]:
    return [report_dict(r) for r in conn.execute("SELECT * FROM daily_reports WHERE member_id = ? AND date BETWEEN ? AND ? ORDER BY date",
                                                 (member_id, start, end))]


# ---- 1:1s -----------------------------------------------------------------

def one_on_one_dict(r) -> dict:
    d = dict(r)
    d["followups"] = json.loads(d["followups"])
    return d


def list_one_on_ones(conn, member_id: int) -> list[dict]:
    return [one_on_one_dict(r) for r in conn.execute("SELECT * FROM one_on_ones WHERE member_id = ? ORDER BY date DESC, id DESC", (member_id,))]


def last_one_on_one(conn, member_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM one_on_ones WHERE member_id = ? ORDER BY date DESC, id DESC LIMIT 1", (member_id,)).fetchone()
    return one_on_one_dict(r) if r else None


def clean_followups(followups: list[dict]) -> list[dict]:
    out, seen = [], set()
    for f in followups:
        text = f.get("text", "").strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append({"text": text, "done": bool(f.get("done"))})
    return out


def add_one_on_one(conn, member_id: int, day: str, notes: str, followups: list[dict], url: str = "", source: str = "app") -> dict:
    with tx(conn):
        cur = conn.execute("INSERT INTO one_on_ones(member_id, date, notes, followups, url, source, created_at) VALUES(?,?,?,?,?,?,?)",
                           (member_id, day, notes, json.dumps(clean_followups(followups), ensure_ascii=False), url, source, now()))
    return one_on_one_dict(conn.execute("SELECT * FROM one_on_ones WHERE id = ?", (cur.lastrowid,)).fetchone())


def upsert_imported_one_on_one(conn, member_id: int, day: str, notes: str, followups: list[str], url: str, source: str) -> tuple[dict, bool]:
    """Add or refresh a 1:1 read from meeting notes. Returns (row, created).

    Matched by `url`, else by a 1:1 logged in the app on the same day. Follow-ups merge by text, so items the
    manager already ticked off stay ticked and nothing is removed. A new 1:1 carries over the open follow-ups
    of the 1:1 before it, like logging one in the app. A 1:1 the manager edited keeps their date, notes and
    follow-ups; one they deleted is not imported again.
    """
    if url and conn.execute("SELECT 1 FROM dismissed_one_on_ones WHERE url = ?", (url,)).fetchone():
        return {}, False
    r = conn.execute("SELECT * FROM one_on_ones WHERE member_id = ? AND url = ? AND url != ''", (member_id, url)).fetchone() or \
        conn.execute("SELECT * FROM one_on_ones WHERE member_id = ? AND date = ? AND url = '' ORDER BY id LIMIT 1", (member_id, day)).fetchone()
    fresh = [{"text": t, "done": False} for t in followups]
    if r:
        old = one_on_one_dict(r)
        if old["edited_at"]:
            with tx(conn):
                conn.execute("UPDATE one_on_ones SET url = ?, source = ? WHERE id = ?", (url, source, old["id"]))
            return one_on_one_dict(conn.execute("SELECT * FROM one_on_ones WHERE id = ?", (old["id"],)).fetchone()), False
        merged = clean_followups(old["followups"] + fresh)
        with tx(conn):
            conn.execute("UPDATE one_on_ones SET date = ?, notes = ?, followups = ?, url = ?, source = ? WHERE id = ?",
                         (day, notes or old["notes"], json.dumps(merged, ensure_ascii=False), url, source, old["id"]))
        return one_on_one_dict(conn.execute("SELECT * FROM one_on_ones WHERE id = ?", (old["id"],)).fetchone()), False
    prev = conn.execute("SELECT * FROM one_on_ones WHERE member_id = ? AND date < ? ORDER BY date DESC, id DESC LIMIT 1", (member_id, day)).fetchone()
    carried = [f for f in (one_on_one_dict(prev)["followups"] if prev else []) if not f["done"]]
    return add_one_on_one(conn, member_id, day, notes, carried + fresh, url, source), True


def set_followups(conn, one_on_one_id: int, followups: list[dict]) -> None:
    with tx(conn):
        conn.execute("UPDATE one_on_ones SET followups = ? WHERE id = ?", (json.dumps(followups, ensure_ascii=False), one_on_one_id))


def edit_one_on_one(conn, one_on_one_id: int, day: str | None = None, notes: str | None = None,
                    followups: list[dict] | None = None) -> dict | None:
    """The manager's correction of a 1:1. Marks it edited, so importing the meeting notes again won't undo it."""
    r = conn.execute("SELECT * FROM one_on_ones WHERE id = ?", (one_on_one_id,)).fetchone()
    if not r:
        return None
    old = one_on_one_dict(r)
    with tx(conn):
        conn.execute("UPDATE one_on_ones SET date = ?, notes = ?, followups = ?, edited_at = ? WHERE id = ?",
                     (day or old["date"], old["notes"] if notes is None else notes,
                      json.dumps(old["followups"] if followups is None else clean_followups(followups), ensure_ascii=False),
                      now(), one_on_one_id))
    return one_on_one_dict(conn.execute("SELECT * FROM one_on_ones WHERE id = ?", (one_on_one_id,)).fetchone())


def delete_one_on_one(conn, one_on_one_id: int) -> None:
    """Delete a 1:1. One imported from meeting notes is remembered by its link, so it isn't imported again."""
    r = conn.execute("SELECT url FROM one_on_ones WHERE id = ?", (one_on_one_id,)).fetchone()
    with tx(conn):
        if r and r["url"]:
            conn.execute("INSERT OR IGNORE INTO dismissed_one_on_ones(url, created_at) VALUES(?, ?)", (r["url"], now()))
        conn.execute("DELETE FROM one_on_ones WHERE id = ?", (one_on_one_id,))


# ---- time away: leave, on-call, incidents ---------------------------------

AWAY_KINDS = ("off", "oncall", "incident", "other")


def put_availability(conn, member_id: int, entries: list[dict], replace: tuple[str, str] | None = None) -> int:
    """Upsert time-away entries ({date, kind, note, hours, url}). With `replace` (start, end), the member's
    entries in that range are cleared first, so a re-written run file drops days that were removed."""
    rows = []
    for e in entries:
        kind = e.get("kind", "off")
        if kind not in AWAY_KINDS:
            raise ValueError(f"kind must be one of {', '.join(AWAY_KINDS)}, got {kind!r}")
        hours = e.get("hours")
        rows.append((member_id, e["date"][:10], kind, e.get("note", ""), float(hours) if hours is not None else None, e.get("url", ""), now()))
    with tx(conn):
        if replace:
            conn.execute("DELETE FROM availability WHERE member_id = ? AND date BETWEEN ? AND ?", (member_id, *replace))
        conn.executemany("""INSERT INTO availability(member_id, date, kind, note, hours, url, updated_at) VALUES(?,?,?,?,?,?,?)
                            ON CONFLICT(member_id, date, kind) DO UPDATE SET note = excluded.note, hours = excluded.hours,
                            url = excluded.url, updated_at = excluded.updated_at""", rows)
    return len(rows)


def availability_between(conn, member_id: int, start: str, end: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT date, kind, note, hours, url FROM availability WHERE member_id = ? AND date BETWEEN ? AND ? "
                                          "ORDER BY date, kind", (member_id, start, end))]


OFF_REPORT = "Non Working Day"
FULL_DAY_HOURS = 6


def days_off(conn, member_id: int, start: str, end: str) -> dict[str, float]:
    """Workdays off in [start, end], from time-away entries and daily reports marked non-working.
    A day counts 1, or 0.5 when only part of it was off (hours below FULL_DAY_HOURS)."""
    out: dict[str, float] = {}
    for r in conn.execute("SELECT date FROM daily_reports WHERE member_id = ? AND date BETWEEN ? AND ? AND status = ?",
                          (member_id, start, end, OFF_REPORT)):
        out[r["date"]] = 1.0
    for r in conn.execute("SELECT date, hours FROM availability WHERE member_id = ? AND date BETWEEN ? AND ? AND kind = 'off'",
                          (member_id, start, end)):
        part = 0.5 if r["hours"] is not None and r["hours"] < FULL_DAY_HOURS else 1.0
        out[r["date"]] = max(out.get(r["date"], 0), part)
    return {d: v for d, v in out.items() if date.fromisoformat(d).weekday() < 5}
