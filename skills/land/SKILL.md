---
name: land
description: Take finished work on a branch to an open, CI-watched PR, in the right order - sync with main, evidence, review, one full verify, push, PR. Use when the implementation is done and the user says land it, open the PR, ship it, or ready for review.
---

# Land

The order is the point. Every check is evidence about one tree, so the tree is fixed first (sync, then fixes), and the expensive checks run last, once. The repo's `AGENTS.md` supplies the commands (verify, review gate, e2e, labels, merge policy); this skill supplies the sequence. Where they disagree, `AGENTS.md` wins.

Keep a checklist with one line per step; a step is done only with its evidence.

## Steps

1. **Ready to land.** On a feature branch (never main), implementation finished, tree clean, issue numbers known. Unfinished work goes back to the implementation; this skill only lands.
2. **Sync.** Invoke the `sync-main` skill. Evidence: `git merge-base --is-ancestor origin/main HEAD` exits 0.
3. **User-visible evidence.** If anything a user sees or feels changed: walk it in the browser at the widths the repo requires (golden path and edges), screenshots before/after; for motion or feel, samples over time. Fix the gaps now. Evidence: screenshots or probe output. Skipped steps say why ("no UI").
4. **Review.** Run every review pass the repo requires (review gate, `/code-review`, quality passes), on the synced tree. Fix blocking and medium findings, re-run once; what remains goes in the PR body or an issue. Evidence: report path, findings / fixed counts.
5. **Capacity check.** Before the full verify, look at the machine: `sysctl -n vm.loadavg hw.ncpu` and `pgrep -fl 'verify'`. Another full verify running, or 1-minute load above 2× the core count → wait for it with a Monitor until-loop, then go. A full verify started under that load fails on timeouts that are not yours.
6. **Full verify, once.** The repo's full verify command, alone in its own Bash call, never piped and never chained with a push. Red → diagnose before anything else: a timeout under load is confirmed by re-running only that test file, then verify again once the load drops; a real failure is fixed, committed, and verified again. Evidence: exit 0 or the repo's stamp check.
7. **Last look at main.** `git fetch origin` and the ancestor check again. Main moved → `sync-main` once more, then re-run review and verify only if the merge touched files of this diff. One extra round at most: CI tests the merge result after that.
8. **Push and open the PR.** `git push -u origin HEAD`, then `gh pr create` with the body written to a file (`--body-file`): what and why, the checks run with their evidence, screenshots, open findings, and `closes #N` on its own line per issue. Use the `pr` skill for the body if the repo has one.
9. **Hand over to CI.** Bind the PR in the app and offer Auto-fix. Merge only where the repo's merge policy and the user both say so.

## Done when

Every checklist line has its evidence, the PR link is reported with its CI status, and anything skipped or left open is named in the report.
