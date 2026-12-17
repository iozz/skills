#!/usr/bin/env python3
"""Daily cleanup of what Claude sessions leave behind in the code folders.

    worktree-cleanup.py            dry run: logs what it would do
    worktree-cleanup.py --apply    does it

For every repository directly under a code folder (a directory holding `.git`). The folders are
CLEANUP_DEV_ROOTS (colon-separated) or, when unset, ~/Developer and ~/Documents/dev, whichever exist:

1. Removes a worktree only when ALL of these hold:
   - its work is in the default branch: HEAD is an ancestor of origin/<default>, or every commit
     has a patch-equivalent there, or a merged pull request has exactly this HEAD;
   - its branch has no live remote branch (merged and deleted, or never pushed);
   - no modified or untracked file, not locked;
   - no process runs inside it, and nothing moved there (files, git state, Claude session
     transcript) for WORKTREE_IDLE_HOURS.
   `git worktree remove` without --force, then the local branch.
2. In a worktree it keeps, idle for NEXT_IDLE_DAYS and with no process: deletes `.next`
   (rebuilt by the next build).
3. Stops a Supabase slot stack (`<git-common-dir>/supabase-slots/slot-<k>`) that has no lease,
   no waiter in the queue and was last used more than SLOT_IDLE_HOURS ago. Data stays in the
   Docker volumes.

Never touches a worktree that is dirty, unmerged, locked or in use; it logs why it kept it.
Log: ~/Library/Logs/worktree-cleanup.log (WORKTREE_CLEANUP_LOG to move it). Scheduled by
~/Library/LaunchAgents/com.laurent.worktree-cleanup.plist (see install.sh next to this file).
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOTS = (
    [Path(p).expanduser() for p in os.environ["CLEANUP_DEV_ROOTS"].split(":") if p]
    if os.environ.get("CLEANUP_DEV_ROOTS")
    else [p for p in (Path.home() / "Developer", Path.home() / "Documents" / "dev") if p.is_dir()]
)
LOG = Path(os.environ.get("WORKTREE_CLEANUP_LOG") or Path.home() / "Library" / "Logs" / "worktree-cleanup.log")
WORKTREE_IDLE_HOURS = 48
NEXT_IDLE_DAYS = 3
SLOT_IDLE_HOURS = 2
APPLY = "--apply" in sys.argv[1:]
NOW = time.time()


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {'' if APPLY else '[dry-run] '}{msg}"
    print(line)
    with LOG.open("a") as f:
        f.write(line + "\n")


def run(args: list[str], cwd: Path | None = None, timeout: int = 120) -> tuple[int, str]:
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def git(repo: Path, *args: str) -> tuple[int, str]:
    return run(["git", "-C", str(repo), *args])


def process_cwds() -> list[str]:
    _, out = run(["lsof", "-d", "cwd", "-Fn"], timeout=60)
    return [line[1:] for line in out.splitlines() if line.startswith("n/")]


def in_use(path: Path, cwds: list[str]) -> bool:
    prefix = str(path)
    return any(c == prefix or c.startswith(prefix + "/") for c in cwds)


def mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def last_activity(wt: Path, gitdir: Path) -> float:
    """Newest sign of life: top-level entries, git state, the Claude session's transcripts."""
    stamps = [mtime(wt), mtime(gitdir / "index"), mtime(gitdir / "HEAD"), mtime(gitdir / "logs" / "HEAD")]
    try:
        stamps += [mtime(p) for p in wt.iterdir() if p.name not in ("node_modules", ".next")]
    except OSError:
        pass
    # Claude Code keeps a project's transcripts under a directory named after its path.
    project = Path.home() / ".claude" / "projects" / "".join(c if c.isalnum() else "-" for c in str(wt))
    try:
        stamps += [mtime(p) for p in project.iterdir()]
    except OSError:
        pass
    return max(stamps)


def worktrees(repo: Path) -> list[dict]:
    _, out = git(repo, "worktree", "list", "--porcelain")
    blocks, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                blocks.append(cur)
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = Path(line[9:])
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line.startswith("locked"):
            cur["locked"] = True
        elif line.startswith("prunable"):
            cur["prunable"] = True
    return blocks[1:]  # the first block is the main checkout


def default_branch(repo: Path) -> str:
    code, out = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return out.removeprefix("origin/") if code == 0 and out else "main"


def merged_heads(repo: Path) -> set[str] | None:
    """Head commits of merged pull requests, or None when gh cannot say."""
    code, out = run(
        ["gh", "pr", "list", "--state", "merged", "--limit", "300", "--json", "headRefOid", "-q", ".[].headRefOid"],
        cwd=repo,
    )
    return set(out.split()) if code == 0 else None


def is_landed(repo: Path, head: str, base: str, merged: set[str] | None) -> bool:
    if git(repo, "merge-base", "--is-ancestor", head, base)[0] == 0:
        return True
    code, out = git(repo, "cherry", base, head)
    if code == 0 and not any(line.startswith("+") for line in out.splitlines()):
        return True
    return merged is not None and head in merged


def clean_repo(repo: Path, cwds: list[str]) -> None:
    wts = worktrees(repo)
    if not wts:
        return
    if git(repo, "fetch", "--prune", "--quiet")[0] != 0:
        log(f"{repo.name}: fetch failed, repository skipped")
        return
    base = f"origin/{default_branch(repo)}"
    merged = merged_heads(repo)
    removed = 0
    for wt in wts:
        path: Path = wt["path"]
        name = f"{repo.name}: {path.name}"
        if wt.get("prunable") or not path.is_dir():
            continue
        _, gitdir_raw = git(path, "rev-parse", "--absolute-git-dir")
        idle_h = (NOW - last_activity(path, Path(gitdir_raw))) / 3600
        busy = in_use(path, cwds)
        reason = None
        if wt.get("locked"):
            reason = "locked"
        elif busy:
            reason = "a process runs in it"
        elif idle_h < WORKTREE_IDLE_HOURS:
            reason = f"active {idle_h:.0f} h ago"
        else:
            code, status = git(path, "status", "--porcelain")
            branch = wt.get("branch")
            if code != 0:
                reason = "git status failed"
            elif status:
                reason = f"{len(status.splitlines())} modified or untracked file(s)"
            elif branch and git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")[0] == 0:
                reason = f"remote branch {branch} still exists"
            elif not is_landed(repo, wt["head"], base, merged):
                reason = f"commits not in {base}"
        if reason is None:
            log(f"{name}: remove worktree" + (f" and branch {wt['branch']}" if wt.get("branch") else ""))
            removed += 1
            if APPLY:
                code, out = git(repo, "worktree", "remove", str(path))
                if code != 0:
                    log(f"{name}: git worktree remove refused, kept")
                    continue
                if wt.get("branch"):
                    # -d refuses a squash-merged branch; is_landed() has just established it landed.
                    if git(repo, "branch", "-d", wt["branch"])[0] != 0:
                        git(repo, "branch", "-D", wt["branch"])
            continue
        log(f"{name}: kept ({reason})")
        nxt = path / ".next"
        if not busy and idle_h >= NEXT_IDLE_DAYS * 24 and nxt.is_dir():
            log(f"{name}: delete .next")
            if APPLY:
                shutil.rmtree(nxt, ignore_errors=True)
    if APPLY and removed:
        git(repo, "worktree", "prune")


def stop_idle_slots(repo: Path) -> None:
    slots = repo / ".git" / "supabase-slots"
    if not slots.is_dir():
        return
    try:
        if any((slots / "queue").iterdir()):
            return  # a run is waiting for a slot: leave every stack alone
    except OSError:
        pass
    _, names = run(["docker", "ps", "--format", "{{.Names}}"])
    running = names.split()
    for workdir in sorted(slots.glob("slot-*")):
        if not workdir.is_dir():
            continue
        k = workdir.name.removeprefix("slot-")
        if not any(n.endswith(f"_{repo.name}-s{k}") for n in running):
            continue
        if (slots / f"slot-{k}.lock.json").exists():
            log(f"{repo.name}: slot {k} kept (leased)")
            continue
        try:
            last_used = json.loads((slots / f"slot-{k}.state.json").read_text())["lastUsed"] / 1000
        except (OSError, ValueError, KeyError):
            continue
        idle_h = (NOW - last_used) / 3600
        if idle_h < SLOT_IDLE_HOURS:
            log(f"{repo.name}: slot {k} kept (used {idle_h:.1f} h ago)")
            continue
        log(f"{repo.name}: stop Supabase slot {k} (idle {idle_h:.0f} h)")
        if APPLY:
            code, _ = run(["pnpm", "exec", "supabase", "stop", "--workdir", str(workdir)], cwd=repo, timeout=300)
            if code != 0:
                log(f"{repo.name}: slot {k}: supabase stop failed")


def main() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    log("run starts")
    cwds = process_cwds()
    if not ROOTS:
        log("no code folder found (set CLEANUP_DEV_ROOTS), nothing to do")
    for repo in sorted(p for root in ROOTS if root.is_dir() for p in root.iterdir() if (p / ".git").is_dir()):
        try:
            clean_repo(repo, cwds)
            stop_idle_slots(repo)
        except Exception as e:  # one repository must not stop the others
            log(f"{repo.name}: error, skipped: {e}")
    log("run ends")


if __name__ == "__main__":
    main()
