"""FastAPI app: JSON API + the static single-page UI."""

import subprocess
import threading
from pathlib import Path
from typing import Literal

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db

STATIC = Path(__file__).parent / "static"
NoteKind = Literal["win", "concern", "feedback", "1:1", "other"]


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    github: str = Field(min_length=1, max_length=39, pattern=r"^[A-Za-z0-9-]+$")
    role: str = ""
    tracker_id: str = ""
    email: str = ""


class MemberPatch(BaseModel):
    name: str | None = None
    github: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]+$")
    role: str | None = None
    tracker_id: str | None = None
    email: str | None = None


class NoteIn(BaseModel):
    member_id: int
    kind: NoteKind
    text: str = Field(min_length=1, max_length=5000)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    week: str | None = None


class GoalIn(BaseModel):
    member_id: int
    text: str = Field(min_length=1, max_length=500)


class GoalPatch(BaseModel):
    status: Literal["active", "done", "dropped"]


class DiscussIn(BaseModel):
    discuss: bool


class TasksIn(BaseModel):
    source: Literal["none", "github", "notion", "jira", "linear", "other"] = "none"
    notes: str = ""
    config: dict | None = None


class SettingsIn(BaseModel):
    owner: str | None = None
    tz: str | None = Field(default=None, pattern=r"^[+-]\d{2}:\d{2}$")
    repos: list[str] | None = None
    thresholds: dict[str, float] | None = None
    review_cycle: str | None = None
    tasks: TasksIn | None = None


def check_github(login: str, owner: str) -> str | None:
    """Return a warning (or raise) about a GitHub login; None if fine or `gh` is unavailable."""
    if not owner:
        return "No GitHub organization set yet: set it on the Settings page"
    try:
        r = subprocess.run(["gh", "api", f"users/{login}", "--jq", ".login"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        raise HTTPException(400, f"GitHub user {login!r} not found")
    m = subprocess.run(["gh", "api", f"orgs/{owner}/members/{login}", "--silent"], capture_output=True, timeout=10)
    return None if m.returncode == 0 else f"{login} is not a member of {owner}; their PRs may not show up"


def create_app(db_path: str | Path | None = None, verify_github: bool = True) -> FastAPI:
    conn = db.connect(db_path)
    app = FastAPI(title="Team Review")
    # One sqlite3 connection, but sync endpoints run on worker threads. Overlapping requests on a shared
    # connection fail with "bad parameter or other API misuse", so API requests run one at a time.
    lock = threading.Lock()

    @app.middleware("http")
    async def one_at_a_time(request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        await anyio.to_thread.run_sync(lock.acquire)
        try:
            return await call_next(request)
        finally:
            lock.release()

    def member_or_404(member_id: int) -> dict:
        m = db.get_member(conn, member_id)
        if not m:
            raise HTTPException(404, "Member not found")
        return m

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"members": db.list_members(conn, include_archived=True), "weeks": db.weeks(conn), "settings": db.get_settings(conn)}

    @app.get("/api/team/{week}")
    def team(week: str):
        return {"digests": db.digests_for_week(conn, week), "notes": db.list_notes(conn, week=week)}

    @app.get("/api/members/{member_id}")
    def member(member_id: int):
        m = member_or_404(member_id)
        cycle = db.get_settings(conn)["review_cycle"]
        return {"member": m, "digests": db.digests_for_member(conn, member_id), "notes": db.list_notes(conn, member_id),
                "goals": db.list_goals(conn, member_id), "review": db.get_review(conn, member_id, cycle), "cycle": cycle}

    @app.post("/api/members", status_code=201)
    def add_member(body: MemberIn):
        warning = check_github(body.github, db.get_settings(conn)["owner"]) if verify_github else None
        try:
            m = db.add_member(conn, **body.model_dump())
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"member": m, "warning": warning}

    @app.patch("/api/members/{member_id}")
    def edit_member(member_id: int, body: MemberPatch):
        member_or_404(member_id)
        return db.update_member(conn, member_id, **body.model_dump())

    @app.post("/api/members/{member_id}/archive")
    def archive(member_id: int):
        member_or_404(member_id); db.archive_member(conn, member_id); return {"ok": True}

    @app.post("/api/members/{member_id}/restore")
    def restore(member_id: int):
        member_or_404(member_id); db.restore_member(conn, member_id); return {"ok": True}

    @app.delete("/api/members/{member_id}")
    def delete(member_id: int):
        m = member_or_404(member_id)
        if m["active"]:
            raise HTTPException(409, "Remove the member first; only removed members can be deleted permanently")
        db.delete_member(conn, member_id); return {"ok": True}

    @app.patch("/api/digests/{digest_id}")
    def discuss(digest_id: int, body: DiscussIn):
        db.set_discuss(conn, digest_id, body.discuss); return {"ok": True}

    @app.post("/api/notes", status_code=201)
    def add_note(body: NoteIn):
        member_or_404(body.member_id); return db.add_note(conn, **body.model_dump())

    @app.delete("/api/notes/{note_id}")
    def delete_note(note_id: int):
        db.delete_note(conn, note_id); return {"ok": True}

    @app.post("/api/goals", status_code=201)
    def add_goal(body: GoalIn):
        member_or_404(body.member_id); return db.add_goal(conn, body.member_id, body.text)

    @app.patch("/api/goals/{goal_id}")
    def goal_status(goal_id: int, body: GoalPatch):
        db.set_goal_status(conn, goal_id, body.status); return {"ok": True}

    @app.delete("/api/goals/{goal_id}")
    def delete_goal(goal_id: int):
        db.delete_goal(conn, goal_id); return {"ok": True}

    @app.put("/api/reviews/{member_id}/{cycle}")
    def put_review(member_id: int, cycle: str, body: dict):
        member_or_404(member_id); return db.put_review(conn, member_id, cycle, body)

    @app.put("/api/settings")
    def put_settings(body: SettingsIn):
        values = {k: v for k, v in body.model_dump().items() if v is not None}
        if "tasks" in values:  # the UI edits source and notes; keep adapter config unless sent
            cur = db.get_settings(conn)["tasks"]
            values["tasks"] = cur | {k: v for k, v in values["tasks"].items() if v is not None}
        if "repos" in values:
            values["repos"] = sorted({r.strip() for r in values["repos"] if r.strip()})
        return db.put_settings(conn, values)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app
