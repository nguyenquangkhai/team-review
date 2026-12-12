# Team Review

A local app for engineering managers to follow their direct reports week by week. It shows GitHub PRs, code reviews and assigned issues, plus tasks from your tracker (Notion, Jira, Linear). It keeps your own notes, goals, 1:1s and performance-review drafts alongside, and can read daily reports, 1:1 meeting notes and time away (leave, holidays, on-call, incidents), so quiet weeks come with their explanation. Data is collected weekly; the app is organised around your 1:1 rhythm (monthly by default) and the review cycle. Flags are prompts for 1:1 conversations, not scores.

- **Private by design:** data lives in `~/.team-review/` on your machine, and the app only listens on 127.0.0.1
- **Works with or without an agent:** `team-review weekly` produces complete digests on its own; an agent such as Claude Code adds judgment (what mattered, what's stuck, what to ask in 1:1s)
- **Agent-ready:** onboarding and the weekly routine are written as a playbook (`team-review guide`) that any coding agent can follow
- Python 3.15, FastAPI, SQLite. No build step.

## Install

You need [uv](https://docs.astral.sh/uv/) and the [GitHub CLI](https://cli.github.com), logged in with `gh auth login`.

```bash
uv tool install git+https://github.com/nguyenquangkhai/team-review
team-review install-skill        # optional: lets Claude Code find it from any folder
```

Then tell your agent:

> Set up Team Review for my team.

The agent runs `team-review context` and `team-review guide`, then walks you through setup:
1. Your GitHub org and timezone.
2. Your direct reports, from a GitHub team, your org chart or a list.
3. The repos they work in, suggested from their recent PRs.
4. Your task tracker.
5. A first digest, then it opens the app.

Every Monday after that:

> Run the weekly team digest.

## How it works

```mermaid
flowchart LR
  subgraph sources[Sources]
    GH[GitHub<br/>PRs · reviews · issues]
    TR[Task tracker<br/>Notion · Jira · Linear]
    OC[Org chart<br/>optional]
  end
  subgraph cli[team-review CLI]
    C[collect]
    I[import]
  end
  subgraph home["~/.team-review"]
    RUN["runs/&lt;monday&gt;/<br/>gh.json · text.json"]
    DB[(team-review.db)]
    LM[LOCAL.md · .env]
  end
  AG[Your agent]
  APP[Web app<br/>127.0.0.1:4319]
  YOU((You))

  GH -- "gh CLI, your login" --> C
  TR -- "API token from .env" --> C
  C --> RUN
  RUN --> AG
  OC -. connector .-> AG
  TR -. "connector, if no token" .-> AG
  LM --> AG
  AG -- "writes text.json:<br/>summaries · signals · 1:1 questions" --> RUN
  RUN --> I --> DB --> APP
  YOU -- "notes · goals · review drafts · 1:1 toggles" --> APP --> DB
```

### Where each piece of data comes from

| Data | Fetched by | How | What you need |
|---|---|---|---|
| PRs merged and opened, open and stale PRs, PR size, time to first review | `team-review collect` | reads each tracked repo's PR list through `gh`, not GitHub search, which hides some accounts | `gh auth login` with read access to the org (authorize SSO if your org uses it) |
| Code reviews given, and comment counts | `collect` | reviews on other people's PRs in tracked repos | same |
| GitHub issues assigned | `collect` | open issues and issues closed this week in tracked repos | same |
| Tracker tasks (done, overdue, stuck in review, stale) | `collect` | built-in Notion, Jira or Linear adapter | a token in `~/.team-review/.env` and the tracker set up (see below) |
| Tracker tasks, no-token fallback | your agent | its own connector, when `gh.json` says `agent_should_fetch` | a connector in your agent |
| Who's on the team | you or your agent | GitHub team import, org chart via a connector, or a list | none |
| Summary, signals, 1:1 questions | your agent | reads `gh.json` and last week, writes `text.json` | an agent. Without one, a factual summary is generated automatically. |
| Notes, goals, review drafts, 1:1 toggles | you | the web app | none |

### One week, step by step

1. **`team-review collect`** reads GitHub and your tracker for last Monday to Sunday. It writes `~/.team-review/runs/<monday>/gh.json` with everyone's numbers, links, flags and tasks.
2. **Your agent** reads `gh.json`, last week's digest and `LOCAL.md`. It writes `text.json`: a short summary, the concrete signals behind each flag, and open questions for your 1:1. If the tracker had no token, it fetches tasks through its connector first.
3. **`team-review import`** merges both files into the database. It never overwrites your notes, goals, review drafts or Discuss toggles. An automatic re-run never replaces text an agent wrote.
4. **`team-review serve`** shows the result: the Team board, then each Person's digest, history, notes and review draft.

`team-review weekly` does steps 1 and 3 in one command with automatic summaries, which is handy for a cron job. When your agent writes `text.json` later, run `team-review import` and its text takes over.

### What the agent knows on each run

An agent starts from nothing, so the tool hands it everything:
- **`team-review context`:** setup state, settings, roster with tracker ids, last week's flags, which run files exist, `LOCAL.md`, and the next step.
- **`team-review guide`:** the playbook for onboarding, the weekly digest and review prep, plus the ground rules: privacy, no rankings, no guessing about quiet weeks.
- **`~/.team-review/LOCAL.md`:** private facts about your team that the agent writes during onboarding, such as where the org chart lives, login mismatches and tracker quirks.

None of this depends on the current folder. `team-review` works from anywhere, and `install-skill` lets Claude Code pick it up in any session.

## Task trackers

Tokens go in `~/.team-review/.env`. They are never stored in the database or sent anywhere except the tracker's own API.

| Tracker | `.env` | Setup |
|---|---|---|
| Notion | `NOTION_TOKEN=` from an [internal integration](https://www.notion.so/profile/integrations) shared with your tasks database | `team-review setup --tasks-source notion --tasks-config '{"data_source_id": "...", "person_property": "Owner", "review_statuses": ["In review"], "open_statuses": ["To do", "In progress"], "done_statuses": ["Done"], "due_property": "Due"}'` |
| Jira Cloud | `JIRA_EMAIL=` and `JIRA_API_TOKEN=` ([create](https://id.atlassian.com/manage-profile/security/api-tokens)) | `team-review setup --tasks-source jira --tasks-config '{"base_url": "https://acme.atlassian.net", "jql": "project in (ENG)"}'` |
| Linear | `LINEAR_API_KEY=` (Settings → Security & access) | `team-review setup --tasks-source linear --tasks-config '{"review_states": ["In Review"]}'` |
| GitHub issues | none | `team-review setup --tasks-source github` (already collected) |

Then give each person their tracker user id with `team-review member edit <login> --tracker-id <id>`, and check it with `team-review tracker check`.

## Set up by hand

```bash
team-review setup --org my-org --tz +07:00
team-review member add "Ada Lovelace" ada-gh --role "Backend Engineer"   # or: member add-team <team-slug>
team-review repos suggest --add        # track repos where members were active in the last 60 days
team-review doctor                     # everything ✓?
team-review weekly                     # last week: collect + import
team-review serve                      # http://127.0.0.1:4319
```

PRs are tagged as maintenance (**security**, **deps**, **cost**) from labels, branch names (`dependabot/`, `renovate/`, `security/`, `finops/`) and titles. The tags show on digests, the person page, 1:1 prep and the review evidence. Add your team's own title patterns with `team-review setup --pr-kinds '{"security": ["pentest"]}'`.

### Scheduled runs

For a hands-off Monday, add a cron entry. It needs `gh` logged in and tokens in `.env` on that machine.

```cron
0 8 * * 1  $HOME/.local/bin/team-review weekly >> $HOME/.team-review/weekly.log 2>&1
```

Ask your agent for the weekly digest later the same day to add summaries and questions on top.

## Commands

| Command | What it does |
|---|---|
| `context` · `guide` · `doctor` | state for agents · the agent playbook · setup check with next steps |
| `setup --org --tz --cycle --tasks-source --tasks-config --tasks-notes --<threshold>` | settings |
| `member list / show / add / edit / remove / restore / delete / add-team` | roster; remove keeps history, delete erases it |
| `repos list / add / remove / suggest [--days N] [--add]` | tracked repos |
| `tracker check` | test the tracker adapter on last week |
| `weekly [MON SUN]` | collect + import with automatic summaries |
| `backfill [--since D] [--until D] [--refetch]` | collect + import every week since the review cycle began |
| `reports import FILE` | load daily reports (status, new items, blockers, topics) |
| `availability import FILE` | load time away, on-call days and incidents (leave weeks don't raise activity flags) |
| `prep LOGIN` · `oneonone log LOGIN` | 1:1 prep since the last 1:1 · record a 1:1 and its follow-ups |
| `oneonone import FILE` | load 1:1s from meeting notes (notes plus action items as follow-ups; re-import keeps ticked items) |
| `collect [MON SUN] [-o FILE\|-]` · `import [GH_JSON] [TEXT_JSON]` | the two halves of `weekly`, with an agent writing `text.json` in between |
| `review set LOGIN --file FILE` | save a review draft |
| `install-skill [--print]` | register with Claude Code, or print a snippet for other agents |
| `serve [--port]` | the web app |

Run commands from a clone of the repo with `uv run team-review ...`. Set `TEAM_REVIEW_HOME` or `TEAM_REVIEW_DB` to use another data location.

## Publish a read-only copy (Cloudflare)

`team-review publish` builds a snapshot of the app as a Cloudflare Worker in `~/.team-review/publish/`. Cloudflare Access signs people in with a one-time code sent to their email. The Worker checks the Access token and then:

- **managers** (`--publish-managers`) see every page, read-only
- **each member** sees only their own person page and review draft: PRs, reviews, tasks, calendar, weekly summaries and flags, goals, 1:1 notes and follow-ups. The manager's private notes (wins, concerns, feedback), suggested 1:1 questions and the Discuss marker are left out of their files.

Setup, once:
1. In Cloudflare Zero Trust, create a self-hosted Access application for the Worker's hostname (for example `team-review.<account>.workers.dev`). Give it a policy that allows the manager's and members' emails, with the one-time PIN login. Copy the application's AUD tag.
2. `team-review setup --publish-managers you@example.com --access-team <team> --access-aud <AUD>`
   Add `--publish-domain team.example.com` to serve it on a hostname in one of your Cloudflare zones; the workers.dev address is then turned off.
3. `team-review member edit <login> --email <their email>` for each member.
4. `npx wrangler login`, then `team-review publish --deploy`.

After each weekly digest, run `team-review publish --deploy` again. The copy shows data as of the publish date and never changes your local data.

## Privacy and data

- **Local only:** everything stays in `~/.team-review/`, and the web app binds to 127.0.0.1. The data holds real people's information, so keep it there and back it up.
- **Outbound calls:** GitHub, through your `gh` login, and your tracker's API.
- **Agents:** the playbook tells agents never to post digests or notes anywhere, never to message your team, and to ask before changing the roster.

## Development

```bash
uv sync && uv run pytest
uv run team-review serve
```

`main` is protected. Changes go through squash-merged PRs, and the PR title and commits must follow [Conventional Commits](https://www.conventionalcommits.org). See [CONTRIBUTING.md](CONTRIBUTING.md), and [AGENTS.md](AGENTS.md) for the code map.
