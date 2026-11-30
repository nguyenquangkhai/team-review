# Agents: start here

**Using Team Review** (onboarding a team, the weekly digest, review prep): run `uv run team-review guide` and follow it. The playbook lives at `src/team_review/playbook.md`. Then run `uv run team-review context` for this installation's state and private team notes.

**Changing the app:**
- `main` is protected: no direct or force pushes; changes land through a pull request with the `test` check passing, squash or rebase merges only, and review threads resolved. Work on a branch (`git checkout -b <type>/<topic>`), push it, and open a PR with `gh pr create`.
- Run `uv run pytest` before finishing any change.
- Stack: Python 3.15, FastAPI, stdlib `sqlite3` (no ORM), vanilla JS UI with no build step. Runtime dependencies are only `fastapi` and `uvicorn`; tracker adapters use `urllib`.
- Code map (`src/team_review/`):
  - `paths.py`: data home `~/.team-review`
  - `db.py`: schema, `migrate()`, queries
  - `collect.py`: GitHub. It reads repo PR lists directly because search hides some accounts.
  - `trackers/`: Notion, Jira and Linear adapters, plus `classify()`
  - `weekly.py`: GitHub plus tracker orchestration
  - `importer.py`: digests and the automatic summary
  - `discover.py`: `doctor`, team import, repo suggestions
  - `server.py`: API
  - `static/`: UI
  - `cli.py`: command line
  - `playbook.md`: agent instructions
- Schema changes need a step in `db.migrate()` so existing databases keep working.
- Never commit anything from `~/.team-review/`. It holds real people's data and tokens.
