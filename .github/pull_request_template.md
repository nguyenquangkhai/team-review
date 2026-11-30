<!--
Title: a Conventional Commit header (it becomes the commit on main when the PR is squash-merged).
  <type>(<scope>): <description>   e.g.  feat(trackers): add Jira adapter
  types: feat fix docs style refactor perf test build ci chore revert · add ! for breaking changes
-->

## Why
<!-- The problem or need, in a sentence or two. Link the issue if there is one. -->

## What changes
<!-- The main changes, for a reviewer. -->

## Testing
<!-- What you ran (`uv run pytest`, manual checks) and anything not tested. -->

## Checklist
- [ ] Title and commits follow Conventional Commits
- [ ] `uv run pytest` passes
- [ ] Schema changes have a step in `db.migrate()`
- [ ] No real team data, tokens or `~/.team-review/` contents
- [ ] Docs updated (README, `src/team_review/playbook.md`) if behavior changed
