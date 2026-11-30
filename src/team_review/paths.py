"""Where Team Review keeps its data, so the CLI works from any directory.

Home directory: $TEAM_REVIEW_HOME, else ~/.team-review. It holds:
  team-review.db   the database (override with $TEAM_REVIEW_DB)
  LOCAL.md         private notes about this team for agents
  .env             tracker tokens (NOTION_TOKEN, JIRA_API_TOKEN, LINEAR_API_KEY, ...)
  runs/<monday>/   weekly work files (gh.json, text.json)
"""

import os
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("TEAM_REVIEW_HOME", Path.home() / ".team-review")).expanduser()


def db_path() -> Path:
    return Path(os.environ["TEAM_REVIEW_DB"]).expanduser() if os.environ.get("TEAM_REVIEW_DB") else home() / "team-review.db"


def local_md() -> Path:
    return home() / "LOCAL.md"


def runs_dir(monday: str) -> Path:
    return home() / "runs" / monday


def env_file() -> Path:
    return home() / ".env"


def load_env() -> None:
    """Load KEY=VALUE lines from ~/.team-review/.env into the environment (real env vars win)."""
    f = env_file()
    if not f.exists():
        return
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
