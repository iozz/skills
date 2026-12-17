---
name: cleanup
description: Frees disk space on this Mac without breaking anything. Covers dev and AI caches (pnpm, npm, yarn, gradle, test browsers, models), Claude data, stale git worktrees and branches, idle node_modules and old Node versions. Use when the user wants to clean up their computer, free disk space, or the disk is full.
---

# Local cleanup

Everything goes through [`cleanup.py`](cleanup.py). The **scope** is exactly what the script lists: each category is already limited to what regenerates or loses no work. The Claude app's data folder (`~/Library/Application Support/Claude`: caches, versions, sessions, sign-ins) is managed by the app, through its `mcp__ccd_host__*` tools or Settings › Storage. To free more, point the user to their big personal folders (Photos, Messages, WhatsApp, Downloads): sorting those is up to them.

```bash
S=${CLAUDE_SKILL_DIR}/cleanup.py
python3 $S scan                          # measures everything, deletes nothing (~2 min, runs git fetch --prune per repo)
python3 $S list <category>               # candidates of a review category, with key and reason
python3 $S clean <category> [--dry-run] (--all | -- KEY…)   # `--`: some keys start with '-'
```

`clean` recomputes the candidates and **refuses** any key that no longer qualifies: always pass keys taken from `list`, never hand-built paths. Settings by environment variable: `CLEANUP_DEV_ROOTS` (default: `~/Developer` and `~/Documents/dev`, whichever exist), `CLEANUP_STALE_DAYS` (30), `CLEANUP_MIN_IDLE_DAYS` (3).

## Steps

1. **Measure.** Run `scan` in the background. If `mcp__ccd_host__get_storage_usage` is available, call it in parallel: it says which of the app's worktrees belong to open sessions. Done when you have the free space and the size of every non-empty category.

2. **`safe` tier, a single approval.** Show the non-empty safe categories with their size in a table, noting the regeneration cost where there is one: `gradle` and `go` download again at the next build, `corepack` at the next pnpm/yarn call. On a yes, run `clean <id>` for each. Done when every category has run; report what it skipped (an open app, an active Gradle daemon).

3. **`review` tier, one approval per category.** For each non-empty review category: run `list`, show the candidates grouped (by repo, by checkout) with size and reason, then ask which to delete (AskUserQuestion, multiple choice where it fits). Delete only the approved keys. The rules specific to each category are below. Done when every non-empty review category has an answer, yes or no.

4. **Report.** Run `scan` again and give the space freed per category, the final free space, and what was skipped and why.

## Rules per review category

- **worktrees**: candidates are clean (no modified or untracked file), idle for at least `MIN_IDLE_DAYS` days, and either have a merged branch or have commits already pushed and have been idle for `STALE_DAYS` days. `git worktree remove` (without `--force`) refuses a dirty worktree by itself. The branch is deleted afterwards only if it is merged.
  - The Claude app's worktrees (`<repo>/.claude/worktrees/`) are excluded from the script: they are session worktrees or the pool the app reuses and prunes on its own. Free those of idle sessions with `mcp__ccd_host__clean_up_worktrees` (`older_than_days: 30`): it keeps conversations and branches, and a resumed session recreates its worktree. Without that tool, send the user to Settings › Storage in the app.
  - `CLEANUP_INCLUDE_APP_WORKTREES=1` brings them back, only if the user asks. An `ORPHAN` there is a folder detached from git whose uncommitted contents cannot be checked: show its recent files (`find <folder> -newer <folder>/.git -type f -not -path '*/node_modules/*' | head`) and delete it only on an explicit yes for that folder.
- **branches**: only branches merged into the default branch, or squash-merged (PR merged at the same commit, checked with `gh`). There can be hundreds: show a count per repo and ask for one approval per repo.
- **project-deps**: `node_modules` and git-ignored artifacts in idle checkouts. They come back with `pnpm install` (or the project's equivalent). Group them by checkout.
- **nvm**: global npm packages installed under a deleted version go with it. Say so.
- **claude-transcripts**: `APP SESSION` entries are conversations of the app's sessions: deleting them makes them impossible to resume. Exclude them by default. If the user wants them gone, `clean_up_worktrees` with `delete_sessions: true` does it cleanly. `memory/` folders are always kept. For old transcripts to prune themselves, offer to set `cleanupPeriodDays` in `~/.claude/settings.json` (skill `update-config`).
- **browser-binaries**, **ml-models**: can be downloaded again. A project that pins an old puppeteer version downloads it again at its next install.
- **user-caches**: ask the user to quit the app concerned before deleting its cache (Chrome for `Google`).
- **docker-unused**: also deletes unattached volumes, so the data of local databases. Run only on an explicit yes that mentions the volumes.
- **trash**: deletion is permanent. Ask for a confirmation that says so.
