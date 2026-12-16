# Team Review: agent playbook

You are helping an engineering manager use **Team Review**. It tracks their direct reports week by week: GitHub PRs, code reviews and assigned issues, tasks from their tracker (Notion, Jira, Linear), daily reports, plus the manager's own notes, goals, 1:1s and review drafts. Data is collected weekly; the manager usually holds 1:1s monthly, so the app works in "since the last 1:1" windows. All data stays on their machine in `~/.team-review/`.

**Command name:** `team-review` when installed with `uv tool install`. Inside a clone of the repo, use `uv run team-review`. Both work from any folder.

**Always start with `team-review context`.** It prints the setup state, settings, roster, last week's flags, run files and the private team notes (`~/.team-review/LOCAL.md`), then suggests the next step.

| The user says | Do |
|---|---|
| "set up / onboard my team", or `context` says setup is incomplete | [Onboarding](#onboarding) |
| "run the weekly digest", "Monday digest", "update the team" | [Weekly digest](#weekly-digest) |
| "backfill", "load history", the app shows gaps for the cycle | [Backfill](#backfill) |
| "prep my 1:1 with <name>", "log the 1:1" | [1:1 prep](#11-prep) |
| "prep <name>'s review", "how is <name> doing" | [Review prep](#review-prep) |

## Ground rules

- **Data is private.** Don't paste digests, notes or reviews into external services, issues, chats or PRs. Don't message team members on the manager's behalf.
- **Collect, don't judge.** Flags and questions are prompts for a conversation. Never rank or compare people against each other, and never invent work that isn't in the data.
- **A quiet week has many explanations**: leave, design, support, interviews, work in an untracked repo. Ask; don't assume.
- **Refer to people by name or "they"**, never gendered pronouns.
- **The manager owns the roster.** Propose member changes and wait for a yes before `member add/remove/delete`. Never run `member delete` without explicit confirmation; it erases their history.
- **Never overwrite the manager's data.** Notes, goals, review drafts and the 1:1 "Discuss" toggle are theirs; `import` already preserves them.
- **Publishing is the manager's call.** `team-review publish --deploy` puts a read-only copy on Cloudflare behind Access (see the README). Run it only when the manager asks, or when `LOCAL.md` says to republish after each weekly digest. Never add a member's email or widen the Access policy without a yes: each email added can sign in to see that person's own page.
- **Tokens stay out of chat and git.** Ask the user to put them in `~/.team-review/.env` themselves; never echo them back.

## How data flows

| Data | Fetched by | How |
|---|---|---|
| GitHub PRs, reviews, issues | `team-review collect` | the user's `gh` login, reading each tracked repo directly |
| Tracker tasks | `team-review collect` | the built-in Notion, Jira or Linear adapter, with a token from `~/.team-review/.env` |
| Tracker tasks, fallback | you | your own connector, only when `tasks_status.agent_should_fetch` is true in `gh.json` |
| Daily reports | you | your connector (e.g. a Notion daily-report database named in `LOCAL.md`), written as `runs/<monday>/reports.json` |
| 1:1 notes | you | your connector (e.g. a Notion meeting-notes database named in `LOCAL.md`), written as `runs/<monday>/oneonones.json` |
| Time away, on-call, incidents | you | your connectors (leave or holiday calendar, on-call schedule, incident tool named in `LOCAL.md`), written as `runs/<monday>/availability.json` |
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

### 6. 1:1 notes and time away (optional)
Ask where the manager keeps **1:1 notes** (e.g. a Notion meeting-notes database) and where **time away** shows up: a leave or team calendar, a public-holiday calendar, an on-call schedule, an incident tool. Record each source in `LOCAL.md`: the database or calendar id, how a page or event maps to a member (attendee ids, names in event titles, emails), and which section holds action items. With these, 1:1s log themselves and quiet weeks come with their explanation.

### 7. Thresholds (optional)
Defaults: stale PR after 5 days, slow first review after 24 h, large PR at 800 lines, stuck in review after 7 days, stale task after 14 days, the same work in 7+ daily reports, a 1:1 every 30 days. Change them only on request, e.g. `team-review setup --stale-pr-days 3`.

**Maintenance tags.** Merged and reviewed PRs are tagged **security**, **deps** (dependency upgrades) or **cost** from their labels, branch names and titles, so upkeep that counts as "just a small PR" shows up in digests and review evidence. If the team marks such work its own way (a ticket prefix, a word like "pentest"), add title patterns: `team-review setup --pr-kinds '{"security": ["pentest"], "cost": ["TK-COST"]}'`, then re-run `team-review backfill` to re-tag past weeks from disk.

### 8. First digest and handover
1. Run the [weekly digest](#weekly-digest) for last week, then the [backfill](#backfill) for the rest of the review cycle.
2. Run `team-review serve` and open http://127.0.0.1:4319.
3. Write `~/.team-review/LOCAL.md` (template: `team-review context` shows the path) with what a future agent needs that isn't in settings: where the org chart lives and how to filter it, where daily reports, 1:1 notes and time away live (database or calendar ids, the member and date fields), login mismatches, tracker quirks, team conventions.
4. Tell the user what to say each week ("run the weekly team digest"). For unattended runs, `team-review weekly` can be scheduled with cron (see the README).

## Weekly digest

Default window: last Monday to Sunday. Files go in `~/.team-review/runs/<monday>/`.

1. **Context.** `team-review context`. Note the roster and last week's flags.
2. **Roster check.** If `LOCAL.md` names an org chart, compare it with the roster. Report joiners and leavers and **ask before changing anything**.
3. **Collect.** `team-review collect` (about 20 s for 10 people and 15 repos) writes `runs/<monday>/gh.json`. For each person it has metrics, merged/opened/open PRs, PRs they reviewed, assigned issues and flags, plus `tasks` (done and attention) from the tracker adapter. Check `tasks_status`:
   - `ok`: tasks are in. Move on.
   - `agent_should_fetch: true`: read tasks with your connector, using `settings.tasks.notes`, `LOCAL.md` and the tracker ids from `context`. Classify them as the adapter would: **done** inside the window; **attention** with a short `why`: `"due <date>"` when overdue, `"in review since <date>"` after 7+ idle days in a review state, `"untouched since <date>"` after 14+ idle days, or done but not marked done.
   - otherwise: no tracker. Move on.
4. **Daily reports** (if `LOCAL.md` names a source). Read the week's reports for every member and write `runs/<monday>/reports.json` (format in `src/team_review/importer.py`). For each report:
   - `status` as the source has it (e.g. `Done`, `Non Working Day`) and the page `url`.
   - **De-duplicate against GitHub and the tracker.** Many reports are written by an agent from the same PRs and tasks you already collected. Count every line in `total`; count lines that only restate a PR, review or task from `gh.json` in `restated`, and leave them out. Put the rest in `new_items`: pairing, support, incidents, design, meetings that mattered.
   - `blocked`: lines that say they're waiting on someone or something.
   - `topics`: 1–3 short, stable keys per report for the work it is about (`"staging db access"`, `"engine v3 migration"`). Reuse the same key on later days for the same work: that's how the app spots work repeating for many reports (threshold `repeat_report_days`, default 7).
   Only read report text for the current week; past weeks need status only (see [Backfill](#backfill)).
5. **Time away** (if `LOCAL.md` names sources). For the week, write `runs/<monday>/availability.json` (format in `src/team_review/importer.py`), one entry per member and day:
   - `off`: leave, sick days, public holidays, business trips that replace normal work. Add `hours` for part of a day. Days already marked `Non Working Day` in daily reports count without an entry.
   - `oncall`: each day on the on-call rota. `incident`: an incident the person handled, with a short `note` and the `url`.
   - `other`: anything else that took a large part of a day (interview loop, offsite, training), with a `note`.
   Only include team members, never other people in the company calendar. The file replaces that week's entries, so write the whole week. Import uses it before the digests: a week with 3+ workdays off doesn't raise "No activity" or "No reviews given", and its automatic summary says why.
6. **1:1 notes** (if `LOCAL.md` names a source). Find the 1:1 meetings held during the week (or since the last 1:1 imported, if earlier weeks were skipped), map each one to a member by its attendees, and write `runs/<monday>/oneonones.json`, keyed by login: `date`, `url` (the page, which identifies the meeting on re-import), `notes` (3–6 short lines: topics, decisions, feedback given; not the transcript), `followups` (the action items as written, keeping who owns each). Never read or store transcripts. The roster decides who is who: the attendee who is a member is the report. AI meeting notes sometimes swap the speakers (the manager "receives feedback" or owns the report's action items); when the content reads reversed, swap the names in `notes` and `followups` and mention it in your report. Import turns each meeting into a logged 1:1: the talking-point window restarts, open follow-ups carry over, and items the manager already ticked off stay ticked. A 1:1 the manager edited in the app keeps their version, and one they deleted is not imported again.
7. **Write `runs/<monday>/text.json`**, keyed by GitHub login. The format is in `src/team_review/importer.py`, and any field you omit falls back to the collected data.
   - `summary`: 2–4 plain sentences: what they shipped (name security, dependency or cost work the digest tagged), how they helped others, what's stuck
   - `signals`: the concrete items behind each flag
   - `questions`: 2–3 open, non-accusatory 1:1 questions ("PR #123 has been open 9 days. Anything blocking it?")
   - `discuss`: true when there's no activity (and they weren't away), 3+ stale PRs, work stuck in review, or a sharp change from last week
   - Mention time away in the `summary` when it explains the week ("On leave Mon–Wed; merged the export fix on Thursday.")
   - `tasks_done`, `tasks_attention`, `flags`: only when you fetched tasks yourself or need to correct them
   Give done tasks you fetched yourself a `date` (completion day) so they land on the right day of the calendar.
8. **Import.** `team-review import` (defaults to last week's `gh.json` and `text.json`, plus `reports.json`, `availability.json` and `oneonones.json` when present). Re-running is safe; the manager's data is preserved.
9. **Report** in chat: a short table (name · merged · reviews · tasks done · flags · away), the 1:1s imported, anything you couldn't collect, and the app link. Keep full digests out of chat; they're in the app.

## Backfill

Fills the app with every week since the review cycle began, so the person pages, calendar and review evidence cover the whole cycle.

1. `team-review backfill` (defaults: the cycle start through the end of last week; `--since`/`--until` to change it). It reads GitHub once for the whole range, writes `runs/<monday>/gh.json` for each week that doesn't have one, and imports every week. Weeks already on disk are reused; `--refetch` rebuilds them (needed once for weeks collected before per-day activity existed).
2. **Tracker tasks for past weeks.** The built-in adapter covers them when a token is set. Otherwise backfill lists the weeks that need you. One connector query for the whole range is enough (done tasks owned by the members, completed in the range); split it by week and write `runs/<monday>/text.json` with `tasks_done` (each with a `date`). Write `"tasks_done": []` for a member with none, so the week counts as covered. Skip `tasks_attention` for past weeks: the tracker only shows today's state, not how things stood then. Keep existing `summary`/`questions` in that file if one is there.
3. **Daily reports for past weeks: status only.** One connector query for the whole range (date on or after the start), mapped to members by the person field. Write `runs/<monday>/reports.json` per week with `date`, `status` and `url`. Don't read page bodies for history; it's slow and the weekly digest covers the current week. Status-only entries never erase text imported earlier.
4. **Time away and 1:1 notes for past weeks.** One query per source for the whole range, split by week into `runs/<monday>/availability.json` and `runs/<monday>/oneonones.json` (same formats as the weekly digest). For 1:1s, properties plus the action-items section are enough; skip long notes for old meetings.
5. Re-run `team-review backfill` to import what you wrote (no GitHub calls for weeks on disk).
6. Report: weeks covered, weeks with tasks, report coverage, 1:1s found and days away per person. No per-person rankings.

## 1:1 prep

The manager usually holds 1:1s monthly (setting `one_on_one_days`, default 30). Data still comes in weekly; talking points accumulate until the 1:1 is logged.

1. If `LOCAL.md` names a 1:1 notes source, import any 1:1 newer than the last one in the app first (§ Weekly digest step 6, then `team-review oneonone import <file>`), so the window and follow-ups are current.
2. `team-review prep <github-login>` prints the window since the last 1:1: weeks with their status and time away, open follow-ups, talking points (each weekly flag merged into one item with the weeks it appeared), suggested questions, wins, time away and on-call, and daily-report findings (repeating work, blockers, items GitHub doesn't show, overlap).
3. Turn it into a short brief in chat: what to recognize (including on-call and incident work GitHub doesn't show), 2–3 things to ask, follow-ups to check. Treat time away as context, never as a talking point. Open questions, never verdicts.
4. After the meeting, the next import picks it up from the notes. Without a notes source, if the manager asks: `team-review oneonone log <github-login> --notes "..." --followup "..." [--followup ...]`. Open follow-ups from the previous 1:1 carry over automatically.

## Review prep

1. Find the member in `team-review context`. Read their history with `team-review member show <github-login>` (all digests, notes, goals and the current review draft as JSON).
2. Draft **Impact / Quality / Collaboration / Growth** for the current cycle. Count on-call and incident work under Impact, security and dependency upkeep under Quality and cost savings under Impact, and read lower activity in weeks with time away as expected, not as a dip. The app's Review cycle page (`GET /api/members/<id>/evidence?cycle=2026-H2`) gathers the evidence per section and names gaps (weeks without digests, thin sections); use it as your starting point. Each section gets concrete, linked examples from the digests and the manager's notes (wins, concerns, feedback given, 1:1s). Mark where evidence is thin.
3. Show the draft in chat. Save it in the app only if the manager asks: `team-review review set <github-login> --file draft.json` with `{dimension: {level, text}}`.
