"""SQLite storage: members, settings, weekly digests, notes, goals, review drafts."""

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
                   "stuck_review_days": 7},
    "review_cycle": "",                # empty = current half-year, e.g. 2026-H2
    # Task tracker. source: none | github | notion | jira | linear | other.
    # config: adapter settings (ids, property names, status names); tokens come from env vars, never stored here.
    # notes: free text for agents (how to read an "other" tracker, quirks).
    "tasks": {"source": "none", "config": {}, "notes": ""},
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
    """Upgrade databases created by earlier versions (Notion-specific column names)."""
    def cols(t):
        return {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
    if "notion_id" in cols("members"):
        conn.execute("ALTER TABLE members RENAME COLUMN notion_id TO tracker_id")
    if "notion_url" in cols("digests"):
        conn.execute("ALTER TABLE digests RENAME COLUMN notion_url TO link_url")
    if cols("digests") and "prose_source" not in cols("digests"):  # older digests were all agent-written
        conn.execute("ALTER TABLE digests ADD COLUMN prose_source TEXT NOT NULL DEFAULT 'agent'")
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
    s["tasks"] = DEFAULT_SETTINGS["tasks"] | s["tasks"]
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
