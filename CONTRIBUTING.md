# Contributing

## Workflow

1. Branch from `main`: `git checkout -b <type>/<short-topic>` (e.g. `feat/jira-sprints`, `fix/roster-highlight`).
2. Make the change, with tests. Run `uv run pytest`.
3. Commit using [Conventional Commits](https://www.conventionalcommits.org).
4. Push and open a PR (`gh pr create`). Fill in the template; the title must be a Conventional Commit header too.
5. CI must pass: `test` (pytest) and `conventional` (PR title and every commit). PRs are **squash-merged**, so the PR title becomes the commit on `main`.

`main` is protected: no direct pushes, no force pushes, no deletion, linear history, review threads resolved, and both checks green.

## Commit and PR title format

```
<type>[(<scope>)][!]: <description>

[optional body: what and why, wrapped at 72]

[optional footers, e.g. BREAKING CHANGE: ..., Refs: #12]
```

| Type | Use for |
|---|---|
| `feat` | a new capability for users or agents |
| `fix` | a bug fix |
| `docs` | documentation only (README, playbook, AGENTS.md) |
| `refactor` | a code change that is neither a fix nor a feature |
| `perf` | a performance improvement |
| `test` | adding or fixing tests |
| `build` | packaging and dependencies (`pyproject.toml`, `uv.lock`) |
| `ci` | GitHub Actions and repo automation |
| `style` | formatting only |
| `chore` | maintenance that doesn't fit the types above |
| `revert` | reverting an earlier commit |

**Rules:** the type is lowercase. The scope is optional and lowercase. The description starts lowercase, has no trailing period, and the whole header is at most 72 characters. Mark breaking changes with `!` after the type/scope or a `BREAKING CHANGE:` footer. Breaking changes include CLI flags, the `text.json` format, settings keys, and database changes that need a manual step.

**Suggested scopes:** `cli`, `ui`, `api`, `db`, `collect`, `trackers`, `importer`, `playbook`, `readme`, `deps`.

**Examples:**
```
feat(trackers): add Jira sprint filter
fix(importer): keep agent task flags on automatic re-runs
docs(playbook): describe the connector fallback
ci: require conventional PR titles
feat(cli)!: rename --tasks-notes to --tracker-notes
```

## Check locally

```bash
git config core.hooksPath .githooks                     # once per clone: checks each commit message
python3 scripts/check_conventional.py "feat(ui): add dark mode toggle"
python3 scripts/check_conventional.py --range origin/main..HEAD
```

## Privacy

Never commit anything from `~/.team-review/` (real people's data and tokens). Tests use made-up names and ids.
