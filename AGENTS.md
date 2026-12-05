# Agents: start here

**Using Team Review** (onboarding a team, the weekly digest, review prep): run `uv run team-review guide` and follow it. The playbook lives at `src/team_review/playbook.md`. Then run `uv run team-review context` for this installation's state and private team notes.

**Changing the app:**
- `main` is protected: no direct or force pushes; changes land through a squash-merged pull request with the `test` and `conventional` checks passing and review threads resolved. Work on a branch (`git checkout -b <type>/<topic>`), push it, and open a PR with `gh pr create`, filling in `.github/pull_request_template.md`.
- **Conventional Commits are required** for every commit message and the PR title (the title becomes the squash commit on `main`): `<type>[(<scope>)][!]: <description>`, types `feat fix docs style refactor perf test build ci chore revert`, lowercase description, no trailing period, at most 72 characters. Check with `python3 scripts/check_conventional.py "<header>"`. Details are in CONTRIBUTING.md.
- Run `uv run pytest` before finishing any change.
- Stack: Python 3.15, FastAPI, stdlib `sqlite3` (no ORM), vanilla JS UI with no build step. Runtime dependencies are only `fastapi` and `uvicorn`; tracker adapters use `urllib`.
- Code map (`src/team_review/`):
  - `paths.py`: data home `~/.team-review`
  - `db.py`: schema, `migrate()`, queries
  - `collect.py`: GitHub. It reads repo PR lists directly because search hides some accounts.
  - `trackers/`: Notion, Jira and Linear adapters, plus `classify()`
  - `weekly.py`: GitHub plus tracker orchestration
  - `importer.py`: digests, daily activity, daily reports and the automatic summary
  - `insights.py`: range view, 1:1 windows and prep, check-in, review evidence (all per person, never ranked)
  - `discover.py`: `doctor`, team import, repo suggestions
  - `server.py`: API
  - `static/`: UI
  - `cli.py`: command line
  - `playbook.md`: agent instructions
- Schema changes need a step in `db.migrate()` so existing databases keep working.
- Never commit anything from `~/.team-review/`. It holds real people's data and tokens.
