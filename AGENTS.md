# Team Review: agent playbook

You are helping an engineering manager use **Team Review**, a local app that tracks their direct reports week by week: GitHub PRs, code reviews and assigned issues, tasks from their tracker, plus the manager's own notes, goals and review drafts. Everything stays on their machine in `data/team-review.db`.

Three jobs come up. Pick the one that matches the request:

| The user says | Do |
|---|---|
| "set up / onboard my team", first run, `team-review doctor` fails | [Onboarding](#onboarding) |
| "run the weekly digest", "Monday digest", "update the team" | [Weekly digest](#weekly-digest) |
| "prep <name>'s review", "how is <name> doing" | [Review prep](#review-prep) |

**Before any job, read `LOCAL.md` if it exists.** It holds this team's own facts (tracker queries, roster quirks, where the org chart lives) written during onboarding. It is gitignored and private.

## Ground rules

- **Data is private.** Don't paste digests, notes or reviews into external services, issues, chats or PRs. Don't message team members on the manager's behalf.
- **Collect, don't judge.** Flags and questions are prompts for a conversation. Never rank or compare people against each other, and never invent work that isn't in the data.
- **A quiet week has many explanations**: leave, design, support, interviews, work in an untracked repo. Ask; don't assume.
- **Refer to people by name or "they"**, never gendered pronouns.
- **The manager owns the roster.** Propose member changes and wait for a yes before `member add/remove/delete`. Never `member delete` without explicit confirmation; it erases their history.
- **Never overwrite the manager's data.** Notes, goals, review drafts and the 1:1 "Discuss" toggle belong to them; `team-review import` already preserves them.

Every command runs from the repo root as `uv run team-review <command>`. `uv run team-review --help` lists them all.

## Onboarding

Goal: a working setup and a first digest in one sitting. Ask questions in batches, not one at a time, and propose defaults the user can accept.

### 1. Prerequisites
```bash
uv --version            # https://docs.astral.sh/uv/ if missing
gh auth status          # if not logged in: ask the user to run `gh auth login` themselves
uv sync                 # installs Python 3.15 and dependencies
uv run team-review doctor
```
`doctor` prints ✓/!/✗ lines and exits non-zero while setup is incomplete. Re-run it after each step; it names the next command to run.

### 2. Organization and basics
Ask for: the **GitHub organization**, their **timezone** (UTC offset, which decides where weeks start and end), and the **review cycle** name (default: the current half-year, e.g. `2026-H2`).
```bash
uv run team-review setup --org <org> --tz +07:00 [--cycle 2026-H2]
```

### 3. Team members
Find out who reports to them. Offer these sources, in order of effort for the user:
- **A GitHub team** that matches the reporting line: `uv run team-review member add-team <team-slug> [--role "Backend Engineer"]`
- **An org chart or HR doc** you can read through a connector (Notion, Confluence, Google Sheets, an HRIS). Look for a "manager" or "reports to" field, and a GitHub column if there is one.
- **A pasted list** of names and GitHub logins.

For each person: `uv run team-review member add "<Full Name>" <github-login> --role "<role>"`

Then run `doctor`. If a login doesn't exist or isn't an org member, the org chart is often stale: search the org members (`gh api orgs/<org>/members --paginate --jq '.[].login'`) for a likely work account and **confirm it with the user** before using it. Record any such mismatch in `LOCAL.md`.

### 4. Repositories
```bash
uv run team-review repos suggest --days 60
```
This lists org repos where the members authored or reviewed PRs recently, busiest first. Show the list, let the user drop or add any, then:
```bash
uv run team-review repos add <repo> <repo> ...
```

### 5. Task tracker
Ask where work is assigned. GitHub issues in tracked repos are always collected; this covers tasks kept elsewhere.

| Source | Setup |
|---|---|
| `github` / `none` | nothing more |
| `notion` | find the tasks database through the Notion connector; note its data source id, the person property (e.g. Owner), status values and date fields |
| `jira` | project key(s), the JQL that finds a person's issues, status names |
| `linear` | team key(s), how to filter by assignee, state names |
| `other` | whatever the user tells you about how to read it |

```bash
uv run team-review setup --tasks-source notion --tasks-notes "<ids, field names, status values, quirks>"
```
Then set each member's tracker user id (the id the tracker uses for that person: Notion user id, Jira account id, Linear user id). Look them up through the connector, by email when you have it:
```bash
uv run team-review member edit <github-login> --tracker-id <id>
```
If no connector for their tracker is available in this session, say so, set `--tasks-source` anyway, and leave the ids for later.

### 6. Thresholds (optional)
The defaults are: stale PR after 5 days, slow first review after 24 h, large PR at 800 changed lines, stale task after 14 days. Change them only if the user asks: `uv run team-review setup --stale-pr-days 3 ...`

### 7. First digest and handover
1. Run the [weekly digest](#weekly-digest) for last week.
2. Start the app: `uv run team-review serve`, then open http://127.0.0.1:4319.
3. **Write `LOCAL.md`** (copy `LOCAL.example.md`) with everything a future agent needs that isn't in the database: where the org chart lives and how to filter it, login mismatches, how to query the tracker, team conventions (e.g. "tasks with due date 2026-08-24 are a bulk default").
4. Tell the user how to run it each week: open their agent in this folder and say "run the weekly team digest".

## Weekly digest

Default window: last Monday to Sunday (`uv run team-review last-week`). Work files go in `runs/<monday>/` (gitignored).

1. **Roster check.** `uv run team-review member list`. If `LOCAL.md` names an org chart, compare against it. Report joiners and leavers and **ask before changing anything**.
2. **GitHub.** `uv run team-review collect -o runs/<monday>/gh.json` (about 20 s for 10 people and 15 repos). For each person it gives metrics, merged/opened/open PRs, PRs they reviewed, assigned issues, and flags.
3. **Tasks.** If `settings.tasks.source` is not `none` or `github`, read each person's tasks using `tasks.notes`, `LOCAL.md` and `uv run team-review tracker-ids`. Prefer one query for the whole team over one per person. Classify each task:
   - **done**: completed inside the window
   - **attention**, with a short `why`:
     - overdue: not done, due before today → `"due <date>"`
     - stuck in review: in a review or testing state, not edited for 7+ days → `"in review since <date>"`
     - stale: open, not edited for `stale_task_days`+ days → `"untouched since <date>"`
     - done but not marked done: its PR merged or a completion date is set while the status is open
4. **Write `runs/<monday>/text.json`**, keyed by GitHub login (full format in `src/team_review/importer.py`):
   - `summary`: 2–4 plain sentences: what they shipped, how they helped others, what's stuck
   - `signals`: the concrete items behind each flag
   - `questions`: 2–3 open, non-accusatory 1:1 questions ("PR #123 has been open 9 days. Anything blocking it?")
   - `tasks_done`, `tasks_attention`: `{name, url[, why]}`
   - `flags`: add `"Overdue tasks"` and/or `"Stuck in review"` from step 3
   - `discuss`: true when there's no activity, 3+ stale PRs, work stuck in review, or a sharp change from last week
   - `link_url` (optional): a page with more detail

   Compare with last week where it exists: `curl -s localhost:4319/api/members/<id>` while the server runs, or read the database.
5. **Import.** `uv run team-review import runs/<monday>/gh.json runs/<monday>/text.json`. Re-running a week is safe: it refreshes digests and keeps the manager's notes, goals, reviews and Discuss toggles.
6. **Report** in chat: a short table (name · merged · reviews · tasks done · flags), anything you couldn't collect, and the app link. Keep full digests out of chat; they're in the app.

`import` without a text file still works and gives numbers and flags only. That's useful when no tracker or writing step is wanted.

## Review prep

1. Find the member: `uv run team-review member list`. Read their history: `GET /api/members/<id>` (with the server running), or query SQLite (`digests`, `notes`, `goals`, `reviews` by `member_id`).
2. Draft **Impact / Quality / Collaboration / Growth** for the current cycle (`settings.review_cycle`). Each section gets concrete, linked examples from the digests and the manager's notes: wins, concerns, feedback given, 1:1 notes. Mark where evidence is thin.
3. Show the draft in chat. Write it into the app (`PUT /api/reviews/<id>/<cycle>` with `{dimension: {level, text}}`) only if the manager asks.

## Developing the app

- `main` is protected: no direct or force pushes; changes land through a pull request with the `test` check passing, squash or rebase merges only, and review threads resolved. Work on a branch (`git checkout -b <type>/<topic>`), push it, and open a PR with `gh pr create`.
- `uv run pytest` before finishing any change.
- Python 3.15, FastAPI, stdlib `sqlite3` (no ORM), vanilla JS UI with no build step.
- Code map:
  - `src/team_review/db.py`: schema, migrations, queries
  - `collect.py`: GitHub collector. It reads repo PR lists directly because GitHub search hides some accounts.
  - `discover.py`: `doctor`, team import, repo suggestions
  - `importer.py`: digest import
  - `server.py`: API
  - `static/`: UI
  - `cli.py`: command line
- Schema changes need a step in `db.migrate()` so existing databases keep working.
