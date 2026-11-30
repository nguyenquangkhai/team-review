# Team Review: agent playbook

You are helping an engineering manager use **Team Review**. It tracks their direct reports week by week: GitHub PRs, code reviews and assigned issues, tasks from their tracker (Notion, Jira, Linear), plus the manager's own notes, goals and review drafts. All data stays on their machine in `~/.team-review/`.

**Command name:** `team-review` when installed with `uv tool install`. Inside a clone of the repo, use `uv run team-review`. Both work from any folder.

**Always start with `team-review context`.** It prints the setup state, settings, roster, last week's flags, run files and the private team notes (`~/.team-review/LOCAL.md`), then suggests the next step.

| The user says | Do |
|---|---|
| "set up / onboard my team", or `context` says setup is incomplete | [Onboarding](#onboarding) |
| "run the weekly digest", "Monday digest", "update the team" | [Weekly digest](#weekly-digest) |
| "prep <name>'s review", "how is <name> doing" | [Review prep](#review-prep) |

## Ground rules

- **Data is private.** Don't paste digests, notes or reviews into external services, issues, chats or PRs. Don't message team members on the manager's behalf.
- **Collect, don't judge.** Flags and questions are prompts for a conversation. Never rank or compare people against each other, and never invent work that isn't in the data.
- **A quiet week has many explanations**: leave, design, support, interviews, work in an untracked repo. Ask; don't assume.
- **Refer to people by name or "they"**, never gendered pronouns.
- **The manager owns the roster.** Propose member changes and wait for a yes before `member add/remove/delete`. Never run `member delete` without explicit confirmation; it erases their history.
- **Never overwrite the manager's data.** Notes, goals, review drafts and the 1:1 "Discuss" toggle are theirs; `import` already preserves them.
- **Tokens stay out of chat and git.** Ask the user to put them in `~/.team-review/.env` themselves; never echo them back.

## How data flows

| Data | Fetched by | How |
|---|---|---|
| GitHub PRs, reviews, issues | `team-review collect` | the user's `gh` login, reading each tracked repo directly |
| Tracker tasks | `team-review collect` | the built-in Notion, Jira or Linear adapter, with a token from `~/.team-review/.env` |
| Tracker tasks, fallback | you | your own connector, only when `tasks_status.agent_should_fetch` is true in `gh.json` |
| Roster | you, during onboarding | a GitHub team, an org chart via a connector, or a pasted list |
| Summaries, signals, 1:1 questions | you | `runs/<monday>/text.json`, then `team-review import` |

Without you, `team-review weekly` still produces complete digests: numbers, flags, tasks and a factual summary. Your job adds judgment: what mattered, what's stuck, what to ask.

## Onboarding

Goal: a working setup and a first digest in one sitting. Ask questions in batches and propose defaults.

### 1. Prerequisites
```bash
uv --version               # https://docs.astral.sh/uv/
gh auth status             # if not logged in: ask the user to run `gh auth login` themselves
uv tool install git+https://github.com/nguyenquangkhai/team-review   # or, in a clone: uv sync
team-review doctor
```
`doctor` prints ✓/!/✗ lines and exits non-zero while setup is incomplete. Re-run it after each step; it names the next command.

To make future requests work from any folder, offer `team-review install-skill` (Claude Code). For other agents, `team-review install-skill --print` prints a snippet for their global instructions.

### 2. Organization and basics
Ask for the **GitHub organization**, the **timezone** (a UTC offset, which sets week boundaries) and the **review cycle** (default: the current half-year).
```bash
team-review setup --org <org> --tz +07:00 [--cycle 2026-H2]
```

### 3. Team members
Sources, cheapest first:
- **A GitHub team:** `team-review member add-team <team-slug> [--role "Backend Engineer"]`
- **An org chart or HR doc** via a connector (Notion, Confluence, Sheets, HRIS). Find the "manager" or "reports to" field, and a GitHub column if there is one.
- **A pasted list.** For each person: `team-review member add "<Full Name>" <github-login> --role "<role>"`

Run `doctor`. If a login doesn't exist or isn't an org member, the org chart is often stale. Search `gh api orgs/<org>/members --paginate --jq '.[].login'` for a likely work account and **confirm it with the user**. Record the mismatch in `LOCAL.md`.

### 4. Repositories
```bash
team-review repos suggest --days 60       # org repos where members authored or reviewed PRs, busiest first
team-review repos add <repo> <repo> ...   # after the user confirms the list
```

### 5. Task tracker
GitHub issues in tracked repos are always collected. For other trackers, set up the built-in adapter so collection doesn't depend on any agent:

| Source | Token in `~/.team-review/.env` | `--tasks-config` (JSON) | Member tracker id |
|---|---|---|---|
| `notion` | `NOTION_TOKEN`: an internal integration, shared with the tasks database | `{"data_source_id": "...", "person_property": "Owner", "review_statuses": [...], "open_statuses": [...], "done_statuses": ["Done"], "due_property": "Due", "completed_property": "Completed time"}` | Notion user id |
| `jira` | `JIRA_EMAIL`, `JIRA_API_TOKEN` | `{"base_url": "https://acme.atlassian.net", "jql": "project in (ENG)", "review_statuses": ["In Review"]}` | Atlassian account id |
| `linear` | `LINEAR_API_KEY` | `{"review_states": ["In Review"], "team_keys": ["ENG"]}` | Linear user id |
| `other` | none | none; describe how to read it in `--tasks-notes` | anything you can query by |

```bash
team-review setup --tasks-source notion --tasks-config '{"data_source_id": "..."}' --tasks-notes "<quirks>"
team-review member edit <github-login> --tracker-id <id>     # look ids up via a connector or the tracker's API, by email
team-review tracker check                                    # reads last week's tasks and shows counts per person
```
Use a connector, if you have one, to discover ids, property names and status values. Then the user creates the token and adds it to `~/.team-review/.env`. If they'd rather not create one, leave the token unset: `collect` will set `agent_should_fetch`, and you fetch tasks through your connector each week.

### 6. Thresholds (optional)
Defaults: stale PR after 5 days, slow first review after 24 h, large PR at 800 lines, stuck in review after 7 days, stale task after 14 days. Change them only on request, e.g. `team-review setup --stale-pr-days 3`.

### 7. First digest and handover
1. Run the [weekly digest](#weekly-digest) for last week.
2. Run `team-review serve` and open http://127.0.0.1:4319.
3. Write `~/.team-review/LOCAL.md` (template: `team-review context` shows the path) with what a future agent needs that isn't in settings: where the org chart lives and how to filter it, login mismatches, tracker quirks, team conventions.
4. Tell the user what to say each week ("run the weekly team digest"). For unattended runs, `team-review weekly` can be scheduled with cron (see the README).

## Weekly digest

Default window: last Monday to Sunday. Files go in `~/.team-review/runs/<monday>/`.

1. **Context.** `team-review context`. Note the roster and last week's flags.
2. **Roster check.** If `LOCAL.md` names an org chart, compare it with the roster. Report joiners and leavers and **ask before changing anything**.
3. **Collect.** `team-review collect` (about 20 s for 10 people and 15 repos) writes `runs/<monday>/gh.json`. For each person it has metrics, merged/opened/open PRs, PRs they reviewed, assigned issues and flags, plus `tasks` (done and attention) from the tracker adapter. Check `tasks_status`:
   - `ok`: tasks are in. Move on.
   - `agent_should_fetch: true`: read tasks with your connector, using `settings.tasks.notes`, `LOCAL.md` and the tracker ids from `context`. Classify them as the adapter would: **done** inside the window; **attention** with a short `why`: `"due <date>"` when overdue, `"in review since <date>"` after 7+ idle days in a review state, `"untouched since <date>"` after 14+ idle days, or done but not marked done.
   - otherwise: no tracker. Move on.
4. **Write `runs/<monday>/text.json`**, keyed by GitHub login. The format is in `src/team_review/importer.py`, and any field you omit falls back to the collected data.
   - `summary`: 2–4 plain sentences: what they shipped, how they helped others, what's stuck
   - `signals`: the concrete items behind each flag
   - `questions`: 2–3 open, non-accusatory 1:1 questions ("PR #123 has been open 9 days. Anything blocking it?")
   - `discuss`: true when there's no activity, 3+ stale PRs, work stuck in review, or a sharp change from last week
   - `tasks_done`, `tasks_attention`, `flags`: only when you fetched tasks yourself or need to correct them
5. **Import.** `team-review import` (defaults to last week's `gh.json` and `text.json`). Re-running is safe; the manager's data is preserved.
6. **Report** in chat: a short table (name · merged · reviews · tasks done · flags), anything you couldn't collect, and the app link. Keep full digests out of chat; they're in the app.

## Review prep

1. Find the member in `team-review context`. Read their history with `team-review member show <github-login>` (all digests, notes, goals and the current review draft as JSON).
2. Draft **Impact / Quality / Collaboration / Growth** for the current cycle. Each section gets concrete, linked examples from the digests and the manager's notes (wins, concerns, feedback given, 1:1s). Mark where evidence is thin.
3. Show the draft in chat. Save it in the app only if the manager asks: `team-review review set <github-login> --file draft.json` with `{dimension: {level, text}}`.
