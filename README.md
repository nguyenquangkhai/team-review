# Team Review

A local app for engineering managers to follow their direct reports week by week. It shows GitHub PRs, code reviews and assigned issues, plus tasks from your tracker (Notion, Jira, Linear and others). It keeps your own notes, goals and performance-review drafts alongside. Flags are prompts for 1:1 conversations, not scores.

- **Private by design:** everything lives in a SQLite file on your machine, and the server only listens on 127.0.0.1
- **Built for agents:** onboarding and the weekly update are written as a playbook ([AGENTS.md](AGENTS.md)) that a coding agent such as Claude Code can run end to end
- Python 3.15, FastAPI, SQLite. No build step.

## Get started with your agent

```bash
git clone https://github.com/<you>/team-review && cd team-review
```

Open your coding agent in the folder and say:

> Set up Team Review for my team.

The agent follows [AGENTS.md](AGENTS.md):
1. Checks the prerequisites.
2. Asks for your GitHub org and your direct reports. It can import a GitHub team or read your org chart through a connector.
3. Suggests repos from where your people actually work.
4. Wires up your task tracker.
5. Runs a first digest and opens the app.

After that, every Monday:

> Run the weekly team digest.

## Set up by hand

You need [uv](https://docs.astral.sh/uv/) and the [GitHub CLI](https://cli.github.com) logged in (`gh auth login`).

```bash
uv sync
uv run team-review setup --org my-org --tz +07:00
uv run team-review member add "Ada Lovelace" ada-gh --role "Backend Engineer"   # or: member add-team <team-slug>
uv run team-review repos suggest --add          # track repos where members were active recently
uv run team-review doctor                       # everything should be ✓
uv run team-review collect -o runs/week/gh.json # last Monday–Sunday
uv run team-review import runs/week/gh.json     # numbers and flags; an agent adds summaries and tracker tasks
uv run team-review serve                        # http://127.0.0.1:4319
```

## The app

- **Team:** the week's board, with merged PRs, reviews, tasks done, open and stale PRs, flags, and a "Discuss in 1:1" toggle
- **Person:** the week's digest with links, trends, 1:1 questions, your notes (win, concern, feedback, 1:1), goals, and a review draft (Impact, Quality, Collaboration, Growth)
- **Members:** add, edit, remove (history kept), restore, and delete permanently
- **Settings:** GitHub org, tracked repos, task tracker, flag thresholds, review cycle

## Commands

| Command | What it does |
|---|---|
| `doctor` | checks setup and names the next step |
| `setup --org --tz --cycle --tasks-source --tasks-notes` | org, timezone, review cycle, task tracker |
| `member list / add / edit / remove / restore / delete / add-team` | manage the roster |
| `repos list / add / remove / suggest [--days N] [--add]` | manage tracked repos |
| `collect [MON SUN] [-o FILE]` | collect a week of GitHub activity (defaults to last week) |
| `import GH_JSON [TEXT_JSON]` | load a week into the app; never overwrites your notes, goals, reviews or toggles |
| `tracker-ids`, `last-week`, `settings` | helpers for agents |
| `serve [--port]` | run the web app |

Run any of them as `uv run team-review <command>`. Use `--db PATH` or `TEAM_REVIEW_DB` to point at another database.

## Notes

- **Back up `data/team-review.db`:** it holds your notes and review drafts.
- **Search-proof collection:** the collector reads each repo's PR list directly instead of using GitHub search, because search hides some accounts.
- **`LOCAL.md`** (gitignored) is where your agent keeps facts about your own team; see `LOCAL.example.md`.
- **Development:** `uv run pytest`
