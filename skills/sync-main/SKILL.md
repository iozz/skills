---
name: sync-main
description: Bring the current branch up to date with origin/main and re-check what the merge touched. Use before the review gate, before a full verify, before pushing or opening a PR, and when main moved under an open branch or PR.
---

# Sync with main

A review or a verify run is evidence about one tree. Main moving under the branch makes that evidence **stale**: the PR then fails CI, conflicts, or needs a second review. Sync first, so every later check is about the tree that will actually merge.

Repo rules win: if the repo's `AGENTS.md` names its own sync command or strategy, use it.

## Steps

1. **Clean tree.** Commit pending work on the branch (a real commit, Conventional Commit message). The tree is clean when `git status --porcelain` prints nothing.
2. **Fetch and compare.** `git fetch origin`, then `git merge-base --is-ancestor origin/main HEAD`. Exit 0 means already up to date: report it and stop here.
3. **Merge.** `git merge origin/main`. Merge rather than rebase: the pushed history stays intact, no force-push, and review comments keep their anchors.
4. **Resolve conflicts by intent.** For each conflicted file, read what main changed (`git log -p ORIG_HEAD..origin/main -- <file>`) and keep both intents. A side taken wholesale (`--ours`/`--theirs`) is allowed only for a file one side merely reformatted. Files that are generated or ordered are regenerated, never hand-merged: lockfile (`pnpm install`), generated types, anything with a version or timestamp in its name (rename yours past main's latest).
5. **Absorb what main brought.** `git diff --name-only ORIG_HEAD HEAD` lists it. Dependency manifest changed → install. New database migrations → reset the local database the repo's way. Shared config or test helpers changed → note them for step 6.
6. **Targeted re-check.** Run the tests for the files touched by both sides (your branch's diff ∩ main's changes), plus any test whose helpers main changed, at the cheapest layer. Green is the bar; a failure here is a merge bug, fixed now.

## Done when

- `git merge-base --is-ancestor origin/main HEAD` exits 0 and the tree is clean.
- Install and database reset done if step 5 called for them; step 6 tests green.
- Your report says which checks the sync voided: any earlier review gate or verify stamp is stale once the merge commit exists, and runs again on the new tree.
