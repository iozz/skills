# worktree-cleanup (daily LaunchAgent)

Runs by itself every day at 13:00 and removes what Claude sessions leave behind in your code folders. It is **not** a skill and not part of the plugin: it is installed per machine with `install.sh`. For on-demand disk cleanup (caches, `node_modules`, Node versions) use the [`cleanup` skill](../../skills/cleanup/SKILL.md) instead; the two are independent.

For every repository directly under a code folder, the script:

1. removes a worktree (and its local branch) only when its work is in the default branch, its remote branch is gone, nothing is modified or untracked, it is not locked, no process runs in it, and nothing moved there for 48 h;
2. deletes `.next` in a worktree it keeps but that has been idle for 3 days;
3. stops Supabase slot stacks (electron-board) that are unused for 2 h and not leased. Volumes are kept.

It logs why it kept each worktree. Exact rules: docstring of [`worktree-cleanup.py`](worktree-cleanup.py).

## Install

Needs macOS, `python3`, `git`. `gh` (squash-merge detection), `docker` and `pnpm` (Supabase slots) are used when present.

```bash
git clone git@github.com:iozz/skills.git ~/Developer/skills     # any folder works
~/Developer/skills/scheduled/worktree-cleanup/install.sh        # dry run: only logs
```

Read the log for a few days, then switch to real mode:

```bash
~/Developer/skills/scheduled/worktree-cleanup/install.sh --apply
```

The agent runs the script from the clone, so `git pull` is the whole update.

### Code folder

Without options the script uses `~/Developer` and `~/Documents/dev`, whichever exist. On a machine where your code lives elsewhere, or in several folders, give them to the installer (colon-separated). They are stored in the agent as `CLEANUP_DEV_ROOTS`:

```bash
install.sh --apply --roots /Users/me/Code:/Users/me/Work
```

| Machine | Code folder | Option needed |
|---|---|---|
| Personal | `/Users/laurent/Developer` | none |
| Work | `/Users/laurent.iozelli/Documents/dev` | none |

### Work machine: access to `~/Documents`

macOS may block a background job from reading `~/Documents` (Documents-folder privacy). If the log shows no repositories, or `~/Library/Logs/worktree-cleanup.err.log` shows `Operation not permitted`, give `python3` access: System Settings → Privacy & Security → Full Disk Access → add the `python3` printed by `command -v python3` (resolve symlinks: `realpath "$(command -v python3)"`).

## Check and operate

```bash
tail -n 30 ~/Library/Logs/worktree-cleanup.log                      # lines with [dry-run] are simulated
cat ~/Library/Logs/worktree-cleanup.err.log                         # should stay empty
launchctl print gui/$(id -u)/com.laurent.worktree-cleanup | head    # loaded?
launchctl kickstart gui/$(id -u)/com.laurent.worktree-cleanup       # run now, outside the schedule
./install.sh --print --apply                                        # show the agent file without installing
./install.sh --uninstall                                            # remove the agent
```

Run by hand without the agent: `python3 worktree-cleanup.py` (dry run) or `python3 worktree-cleanup.py --apply`. `WORKTREE_CLEANUP_LOG=<file>` redirects the log.

Going back to simulation: re-run `install.sh` without `--apply`.

A Mac that is asleep at 13:00 runs the job when it wakes.
