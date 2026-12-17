#!/usr/bin/env python3
"""Disk cleanup helper for the `cleanup` skill (macOS).

  cleanup.py scan [--json]                     size every category, delete nothing
  cleanup.py list <category> [--json]          candidates of a review category
  cleanup.py clean <category> [KEY ...|--all] [--dry-run]

`clean` recomputes candidates and only removes keys that are still candidates:
a key that does not qualify (any more) is refused, never removed.

Env: CLEANUP_DEV_ROOTS (colon-separated; default: ~/Developer and ~/Documents/dev, whichever exist),
     CLEANUP_STALE_DAYS (default 30), CLEANUP_MIN_IDLE_DAYS (default 3),
     CLEANUP_INCLUDE_APP_WORKTREES=1 to also list the Claude app's worktrees (off by default).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
def _dev_roots() -> list[Path]:
    """CLEANUP_DEV_ROOTS when set; else the usual code folders that exist on this machine."""
    configured = os.environ.get("CLEANUP_DEV_ROOTS")
    if configured:
        return [Path(p).expanduser() for p in configured.split(":") if p]
    return [p for p in (HOME / "Developer", HOME / "Documents" / "dev") if p.is_dir()]


DEV_ROOTS = _dev_roots()
STALE_DAYS = int(os.environ.get("CLEANUP_STALE_DAYS", "30"))
# a worktree touched recently may belong to a live session, even when its branch has no commits yet
MIN_IDLE_DAYS = int(os.environ.get("CLEANUP_MIN_IDLE_DAYS", "3"))
# <repo>/.claude/worktrees belongs to the Claude app (session worktrees + its reuse pool): left to its own cleanup tool
INCLUDE_APP_WORKTREES = os.environ.get("CLEANUP_INCLUDE_APP_WORKTREES") == "1"
APP_SUPPORT = HOME / "Library/Application Support"
CACHES = HOME / "Library/Caches"
DRY = False
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}


# ---------- helpers ----------

def run(cmd, cwd=None, timeout=900):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=GIT_ENV)
        return p.returncode, (p.stdout or "") + (p.stderr if p.returncode else "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def git(repo, *args, timeout=120):
    return run(["git", "--no-optional-locks", "-C", str(repo), *args], timeout=timeout)


def has(tool):
    return shutil.which(tool) is not None


def du(*paths):
    existing = [str(p) for p in paths if Path(p).exists()]
    if not existing:
        return 0
    _, out = run(["du", "-sk", *existing])
    return sum(int(l.split("\t")[0]) for l in out.splitlines() if l.split("\t")[0].isdigit()) * 1024


def human(n):
    if isinstance(n, str):
        return n
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit in ("o", "Ko") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} Po"


def age_days(*paths):
    times = [p.stat().st_mtime for p in map(Path, paths) if p.exists()]
    return (time.time() - max(times)) / 86400 if times else 10_000


def app_running(app):
    return run(["pgrep", "-f", f"/{app}.app/"])[0] == 0


def free_space():
    st = os.statvfs(str(HOME))
    return st.f_bavail * st.f_frsize


def rm(path):
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return
    if DRY:
        print(f"  [dry-run] rm -rf {path}")
        return
    try:
        if path.is_dir() and not path.is_symlink():
            try:
                shutil.rmtree(path)
            except PermissionError:
                # go modcache is read-only all the way down
                run(["chmod", "-R", "u+w", str(path)])
                shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as e:
        print(f"  ! {path}: {e}")


def rm_contents(path):
    path = Path(path)
    if path.is_dir():
        for child in path.iterdir():
            rm(child)


def sh(cmd, cwd=HOME):
    if DRY:
        print(f"  [dry-run] {' '.join(cmd)}")
        return 0
    rc, out = run(cmd, cwd=cwd)
    if rc:
        print(f"  ! {' '.join(cmd)} -> {out.strip()[:300]}")
    return rc


def version_key(s):
    return tuple(int(x) for x in re.findall(r"\d+", s))


# ---------- git model ----------

def find_repos():
    repos = []
    for root in DEV_ROOTS:
        if not root.is_dir():
            continue
        for dirpath, dirnames, _ in os.walk(root):
            depth = len(Path(dirpath).relative_to(root).parts)
            if (Path(dirpath) / ".git").is_dir():
                repos.append(Path(dirpath))
                dirnames[:] = []
                continue
            dirnames[:] = [] if depth >= 3 else [d for d in dirnames if d not in ("node_modules", ".claude") and not d.startswith(".")]
    return sorted(repos)


_repo_cache = {}
_repo_locks = {}
_landed_cache = {}
_locks_guard = threading.Lock()


def repo_state(repo):
    """Fetch --prune once, then describe branches and worktrees."""
    with _locks_guard:
        lock = _repo_locks.setdefault(repo, threading.Lock())
    with lock:
        if repo not in _repo_cache:
            _repo_cache[repo] = _load_repo(repo)
    return _repo_cache[repo]


def warm_repos():
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(repo_state, find_repos()))


def _load_repo(repo):
    fetch_rc, fetch_out = git(repo, "fetch", "--prune", "--quiet", "origin", timeout=90)
    rc, head = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    default = head.strip() if rc == 0 else next(
        (b for b in ("origin/main", "origin/master") if git(repo, "rev-parse", "--verify", "-q", b)[0] == 0), None)
    _, refs = git(repo, "for-each-ref", "refs/heads",
                  "--format=%(refname:short)\t%(objectname)\t%(upstream:short)\t%(upstream:track)")
    branches = {}
    for line in refs.splitlines():
        name, sha, upstream, track = (line.split("\t") + ["", "", ""])[:4]
        branches[name] = {"sha": sha, "upstream": upstream, "gone": track == "[gone]"}
    merged = set()
    if default:
        _, out = git(repo, "branch", "--format=%(refname:short)", "--merged", default)
        merged = set(out.split())
    worktrees = parse_worktrees(repo)
    return {"repo": repo, "default": default, "branches": branches, "merged": merged,
            "worktrees": worktrees, "fetch_ok": fetch_rc == 0, "fetch_err": fetch_out.strip()[:200]}


def parse_worktrees(repo):
    _, out = git(repo, "worktree", "list", "--porcelain")
    wts, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                wts.append(cur)
            cur = {}
            continue
        key, _, val = line.partition(" ")
        cur[key] = val or True
    for i, wt in enumerate(wts):
        wt["main"] = i == 0
        wt["branch_name"] = wt.get("branch", "").replace("refs/heads/", "") if isinstance(wt.get("branch"), str) else None
    return wts


def pr_merged_at_tip(repo, branch, sha):
    """True when a merged PR has this branch as head and the local tip is in it."""
    if not has("gh"):
        return False
    rc, out = run(["gh", "pr", "list", "--head", branch, "--state", "merged",
                   "--json", "headRefOid", "--limit", "5"], cwd=repo, timeout=60)
    if rc:
        return False
    try:
        oids = [p["headRefOid"] for p in json.loads(out or "[]")]
    except json.JSONDecodeError:
        return False
    for oid in oids:
        if oid == sha:
            return True
        if git(repo, "cat-file", "-e", oid)[0] == 0 and git(repo, "merge-base", "--is-ancestor", sha, oid)[0] == 0:
            return True
    return False


def branch_landed(state, name):
    """'merged' / 'squash-merged' when deleting the branch loses nothing, else None."""
    key = (state["repo"], name)
    if key not in _landed_cache:
        b = state["branches"].get(name)
        verdict = None
        if b and name in state["merged"]:
            verdict = "mergée dans " + state["default"]
        elif b and b["gone"] and pr_merged_at_tip(state["repo"], name, b["sha"]):
            verdict = "squash-mergée (PR mergée au même commit, branche distante supprimée)"
        _landed_cache[key] = verdict
    return _landed_cache[key]


# ---------- category base ----------

class Category:
    id = ""
    tier = "safe"  # safe: regenerable, no question; review: list candidates, user picks
    desc = ""

    def measure(self):
        return 0

    def clean(self):
        raise NotImplementedError

    def candidates(self):
        return []

    def remove(self, item):
        rm(item["path"])


class Paths(Category):
    """Safe category made of plain cache paths, optionally a native command first."""
    paths = ()
    command = None
    tool = None
    contents_only = False

    def measure(self):
        return du(*self.paths)

    def clean(self):
        if self.command and (self.tool is None or has(self.tool)):
            sh(self.command)
        for p in self.paths:
            rm_contents(p) if self.contents_only else rm(p)


# ---------- safe categories ----------

class Pnpm(Category):
    id, desc = "pnpm", "pnpm: paquets du store non référencés (pnpm store prune) + cache de métadonnées"

    def store(self):
        if not has("pnpm"):
            return None
        rc, out = run(["pnpm", "store", "path"])
        return Path(out.strip()) if rc == 0 else None

    def measure(self):
        s = self.store()
        return du(*(p for p in (s, CACHES / "pnpm") if p))

    def clean(self):
        if self.store():
            sh(["pnpm", "store", "prune"])
        rm(CACHES / "pnpm")


class Npm(Paths):
    id, desc = "npm", "npm: cache (_cacache) et cache npx"
    paths = (HOME / ".npm/_cacache", HOME / ".npm/_npx")
    command, tool = ["npm", "cache", "clean", "--force"], "npm"


class Yarn(Paths):
    id, desc = "yarn", "yarn: cache global berry et cache yarn v1"
    paths = (HOME / ".yarn/berry/cache", CACHES / "Yarn")
    command, tool = ["yarn", "cache", "clean"], "yarn"


class Bun(Paths):
    id, desc = "bun", "bun: cache d'installation"
    paths = (HOME / ".bun/install/cache",)


class Brew(Category):
    id, desc = "brew", "Homebrew: anciennes versions et téléchargements (brew cleanup --prune=all)"

    def measure(self):
        if not has("brew"):
            return 0
        _, out = run(["brew", "--cache"])
        return du(out.strip())

    def clean(self):
        if has("brew"):
            sh(["brew", "cleanup", "--prune=all"])


class Python(Paths):
    id, desc = "python", "pip / uv: caches de téléchargement"
    paths = (CACHES / "pip", HOME / ".cache/pip", HOME / ".cache/uv")

    def clean(self):
        if has("pip3"):
            sh(["pip3", "cache", "purge"])
        if has("uv"):
            sh(["uv", "cache", "clean"])
        super().clean()


class Gradle(Paths):
    id, desc = "gradle", "Gradle: caches de dépendances et logs de daemon (re-téléchargés au build suivant)"
    paths = (HOME / ".gradle/caches", HOME / ".gradle/daemon")
    command, tool = ["gradle", "--stop"], "gradle"

    def clean(self):
        if has("gradle"):
            sh(["gradle", "--stop"])
        if run(["pgrep", "-f", "GradleDaemon"])[0] == 0:
            print("  daemon Gradle encore actif (autre version/IDE) — ignoré, relancer après l'avoir arrêté")
            return
        for p in self.paths:
            rm(p)


class Go(Paths):
    id, desc = "go", "Go: module cache et build cache"
    paths = (HOME / "go/pkg/mod", CACHES / "go-build")


class Corepack(Paths):
    id, desc = "corepack", "corepack: binaires pnpm/yarn téléchargés"
    paths = (HOME / ".cache/node/corepack",)


class AppCaches(Category):
    id = "app-caches"
    desc = "caches Chromium/Electron (Cache, Code Cache, GPUCache…) des apps fermées ; apps ouvertes ignorées"
    # Claude's own data folder is the app's to manage (Settings › Storage): deleting parts of it can lose sessions
    APPS = {"Visual Studio Code": APP_SUPPORT / "Code",
            "Cursor": APP_SUPPORT / "Cursor", "Postman": APP_SUPPORT / "Postman",
            "Slack": HOME / "Library/Containers/com.tinyspeck.slackmacgap/Data/Library/Application Support/Slack"}
    SUBDIRS = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "GraphiteDawnCache",
               "DawnWebGPUCache", "CachedData", "CachedExtensionVSIXs", "Service Worker/CacheStorage", "logs")

    def targets(self, include_running=False):
        out = []
        for app, base in self.APPS.items():
            if not base.is_dir():
                continue
            running = app_running(app)
            for sub in self.SUBDIRS:
                p = base / sub
                # VSIX cache is safe even while VS Code runs
                if p.exists() and (include_running or not running or sub == "CachedExtensionVSIXs"):
                    out.append(p)
        return out

    def measure(self):
        return du(*self.targets())

    def clean(self):
        skipped = [a for a, b in self.APPS.items() if b.is_dir() and app_running(a)]
        if skipped:
            print(f"  apps ouvertes ignorées (à quitter puis relancer clean): {', '.join(skipped)}")
        for p in self.targets():
            rm(p)
        obsolete = HOME / ".vscode/extensions/.obsolete"
        if obsolete.exists():
            try:
                names = json.loads(obsolete.read_text())
            except json.JSONDecodeError:
                names = {}
            for name in names:
                rm(HOME / ".vscode/extensions" / name)


class ClaudeVersions(Category):
    id, desc = "claude-versions", "anciennes versions du CLI Claude Code (~/.local/share/claude/versions ; celles de l'app sont gérées par l'app)"
    DIRS = (HOME / ".local/share/claude/versions",)

    def old(self):
        _, ps = run(["ps", "-axo", "command"])
        out = []
        for d in self.DIRS:
            if not d.is_dir():
                continue
            vers = sorted((p for p in d.iterdir() if re.match(r"\d", p.name)), key=lambda p: version_key(p.name))
            out += [p for p in vers[:-1] if str(p) not in ps]
        return out

    def measure(self):
        return du(*self.old())

    def clean(self):
        for p in self.old():
            rm(p)


class ClaudeEphemeral(Category):
    id = "claude-ephemeral"
    desc = f"~/.claude: shell-snapshots > 7 j, file-history > {STALE_DAYS} j, fichiers *.tmp.* > 1 j"

    def targets(self):
        c = HOME / ".claude"
        out = []
        for sub, days in (("shell-snapshots", 7), ("file-history", STALE_DAYS)):
            if (c / sub).is_dir():
                out += [p for p in (c / sub).iterdir() if age_days(p) > days]
        out += [p for p in c.glob("*.tmp.*") if age_days(p) > 1]
        return out

    def measure(self):
        return du(*self.targets())

    def clean(self):
        for p in self.targets():
            rm(p)


class DockerSafe(Category):
    id, desc = "docker", "Docker: build cache et images orphelines (dangling) — daemon lancé uniquement"

    def up(self):
        return has("docker") and run(["docker", "info"], timeout=15)[0] == 0

    def measure(self):
        if not self.up():
            return "daemon arrêté"
        _, out = run(["docker", "system", "df", "--format", "{{.Type}}: {{.Reclaimable}}"])
        return " | ".join(out.split("\n")).strip(" |")

    def clean(self):
        if self.up():
            sh(["docker", "builder", "prune", "-f"])
            sh(["docker", "image", "prune", "-f"])


# ---------- review categories ----------

class Review(Category):
    tier = "review"

    def measure(self):
        sizes = [c["size"] for c in self.candidates() if isinstance(c["size"], int)]
        return sum(sizes)


class Worktrees(Review):
    id = "worktrees"
    desc = "worktrees git propres (rien de non commité) dont la branche est mergée, ou poussée et inactive"

    def candidates(self):
        repos = find_repos()
        with ThreadPoolExecutor(8) as pool:
            return [c for cs in pool.map(self._repo_candidates, repos) for c in cs]

    def _repo_candidates(self, repo):
        state = repo_state(repo)
        out, registered = [], set()
        for wt in state["worktrees"]:
            path = Path(wt["worktree"])
            registered.add(path.resolve() if path.exists() else path)
            if wt["main"] or wt.get("locked") or ("/.claude/worktrees/" in str(path) and not INCLUDE_APP_WORKTREES):
                continue
            base = {"key": str(path), "path": str(path), "repo": str(repo), "branch": wt["branch_name"],
                    "app_managed": "/.claude/worktrees/" in str(path)}
            if not path.exists():
                out.append({**base, "size": 0, "reason": "dossier absent → git worktree prune"})
                continue
            _, gitdir = git(path, "rev-parse", "--absolute-git-dir")
            gd = Path(gitdir.strip())
            idle = age_days(gd / "logs/HEAD", gd / "index", gd / "HEAD")  # before any status call
            if idle < MIN_IDLE_DAYS:
                continue
            _, dirty = git(path, "status", "--porcelain")
            if dirty.strip():
                continue
            name = wt["branch_name"]
            landed = branch_landed(state, name) if name else (
                "HEAD détachée déjà dans " + state["default"]
                if state["default"] and git(repo, "merge-base", "--is-ancestor", wt["HEAD"], state["default"])[0] == 0 else None)
            if not landed:
                pushed = git(repo, "branch", "-r", "--contains", wt["HEAD"])[1].strip()
                if pushed and idle > STALE_DAYS:
                    landed = f"inactif {idle:.0f} j, commits déjà poussés (branche conservée)"
            if landed:
                out.append({**base, "size": du(path), "idle_days": round(idle), "reason": landed})
        wt_root = repo / ".claude/worktrees"
        if wt_root.is_dir() and INCLUDE_APP_WORKTREES:
            for d in wt_root.iterdir():
                if d.is_dir() and d.resolve() not in registered:
                    out.append({"key": str(d), "path": str(d), "repo": str(repo), "branch": None, "app_managed": True,
                                "size": du(d), "idle_days": round(age_days(d)),
                                "reason": "ORPHELIN: dossier non enregistré comme worktree, contenu non vérifiable"})
        return out

    def remove(self, item):
        repo = item["repo"]
        if not Path(item["path"]).exists():
            sh(["git", "-C", repo, "worktree", "prune"])
        elif item["reason"].startswith("ORPHELIN"):
            rm(item["path"])
        else:
            if sh(["git", "-C", repo, "worktree", "remove", item["path"]]) == 0 and item["branch"]:
                state = repo_state(Path(repo))
                if branch_landed(state, item["branch"]):
                    sh(["git", "-C", repo, "branch", "-D", item["branch"]])


class Branches(Review):
    id = "branches"
    desc = "branches locales mergées (ou squash-mergées via PR au même commit), hors branche courante/défaut/worktrees"

    def candidates(self):
        with ThreadPoolExecutor(8) as pool:
            return [c for cs in pool.map(self._repo_candidates, find_repos()) for c in cs]

    def _repo_candidates(self, repo):
        state = repo_state(repo)
        if not state["default"]:
            return []
        protected = {state["default"].split("/", 1)[1], "main", "master", "develop"}
        protected |= {wt["branch_name"] for wt in state["worktrees"] if wt["branch_name"]}
        names = [n for n in state["branches"] if n not in protected]
        with ThreadPoolExecutor(6) as pool:
            verdicts = list(pool.map(lambda n: branch_landed(state, n), names))
        return [{"key": f"{repo}::{n}", "path": str(repo), "repo": str(repo), "branch": n, "size": 0, "reason": v}
                for n, v in zip(names, verdicts) if v]

    def remove(self, item):
        sh(["git", "-C", item["repo"], "branch", "-D", item["branch"]])


ARTIFACT_DIRS = {"node_modules", ".next", ".nuxt", ".turbo", ".parcel-cache", ".svelte-kit", ".angular",
                 "coverage", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".gradle", ".vite"}


class ProjectDeps(Review):
    id = "project-deps"
    desc = f"node_modules et artefacts ignorés par git des checkouts inactifs depuis > {STALE_DAYS} j (réinstallables)"

    def candidates(self):
        checkouts = []
        for repo in find_repos():
            for wt in repo_state(repo)["worktrees"]:
                p = Path(wt["worktree"])
                if p.exists():
                    checkouts.append(p)
        with ThreadPoolExecutor(8) as pool:
            return [c for cs in pool.map(self._checkout, checkouts) for c in cs]

    def _checkout(self, path):
        _, gitdir = git(path, "rev-parse", "--absolute-git-dir")
        gd = Path(gitdir.strip())
        idle = age_days(gd / "logs/HEAD", gd / "index", gd / "HEAD")
        if idle <= STALE_DAYS:
            return []
        found = []
        for dirpath, dirnames, _ in os.walk(path):
            rel = Path(dirpath).relative_to(path)
            if len(rel.parts) >= 4 or ".git" in rel.parts or (".claude" in rel.parts and "worktrees" in rel.parts):
                dirnames[:] = []
                continue
            hits = [d for d in dirnames if d in ARTIFACT_DIRS]
            found += [Path(dirpath) / d for d in hits]
            dirnames[:] = [d for d in dirnames if d not in ARTIFACT_DIRS and d != ".git"
                           and not (rel == Path(".claude") and d == "worktrees")]
        out = []
        for d in found:
            if git(path, "check-ignore", "-q", str(d.relative_to(path)))[0] == 0:  # only git-ignored dirs
                out.append({"key": str(d), "path": str(d), "size": du(d), "idle_days": round(idle),
                            "reason": f"checkout inactif {idle:.0f} j"})
        return out


class NvmVersions(Review):
    id = "nvm"
    desc = "versions Node (nvm) ni par défaut, ni la plus récente de leur majeure, ni épinglées par un .nvmrc/.node-version"

    def candidates(self):
        base = HOME / ".nvm/versions/node"
        if not base.is_dir():
            return []
        vers = {p.name.lstrip("v"): p for p in base.iterdir() if re.match(r"v\d", p.name)}
        keep = set()
        by_major = {}
        for v in vers:
            by_major.setdefault(v.split(".")[0], []).append(v)
        keep |= {max(vs, key=version_key) for vs in by_major.values()}
        pins = set()
        default = HOME / ".nvm/alias/default"
        if default.exists():
            pins.add(default.read_text().strip().lstrip("v"))
        rc, cur = run(["node", "--version"])
        if rc == 0:
            pins.add(cur.strip().lstrip("v"))
        for root in DEV_ROOTS:
            for f in list(root.glob("*/.nvmrc")) + list(root.glob("*/.node-version")) + list(root.glob("*/*/.nvmrc")):
                pins.add(f.read_text().strip().lstrip("v"))
        for pin in pins:
            keep |= {v for v in vers if v == pin}
        return [{"key": v, "path": str(p), "size": du(p), "reason": "ni défaut, ni dernière de sa majeure, ni épinglée"}
                for v, p in sorted(vers.items(), key=lambda kv: version_key(kv[0])) if v not in keep]


class ClaudeTranscripts(Review):
    id = "claude-transcripts"
    desc = "transcripts Claude Code (~/.claude/projects) dont le dossier de travail n'existe plus ; memory/ toujours conservé"

    @staticmethod
    def cwds_of(project):
        """First cwd recorded in each transcript of the project dir."""
        cwds = set()
        for f in project.glob("*.jsonl"):
            with open(f, errors="ignore") as fh:
                for _, line in zip(range(200), fh):
                    if '"cwd"' in line:
                        try:
                            cwds.add(json.loads(line)["cwd"])
                            break
                        except (json.JSONDecodeError, KeyError):
                            continue
        return cwds

    @staticmethod
    def encode(path):
        # Claude Code names a project dir after its path with every non-alphanumeric char as '-'
        return re.sub(r"[^A-Za-z0-9]", "-", str(path))

    def candidates(self):
        base = HOME / ".claude/projects"
        live = {self.encode(Path(wt["worktree"])) for repo in find_repos()
                for wt in parse_worktrees(repo) if Path(wt["worktree"]).exists()}
        out = []
        for proj in base.iterdir() if base.is_dir() else []:
            cwds = self.cwds_of(proj)
            if proj.name in live or not cwds or any(Path(c).exists() for c in cwds):
                continue
            cwd = sorted(cwds)[0]
            if True:
                parts = [p for p in proj.iterdir() if p.name != "memory"]
                app = "/.claude/worktrees/" in cwd
                out.append({"key": proj.name, "path": str(proj), "size": du(*parts), "cwd": cwd,
                            "app_managed": app, "keeps_memory": (proj / "memory").exists(),
                            "reason": ("SESSION APP: conversation d'une session Claude (reprise impossible après) — "
                                       if app else "") + f"dossier de travail supprimé: {cwd}"})
        return out

    def remove(self, item):
        proj = Path(item["path"])
        for p in proj.iterdir():
            if p.name != "memory":
                rm(p)
        if not DRY and not any(proj.iterdir()):
            proj.rmdir()


class BrowserBinaries(Review):
    id = "browser-binaries"
    desc = "navigateurs de test (puppeteer, playwright) en ancienne version ; garde la plus récente de chaque produit"

    def candidates(self):
        groups = {}
        pup = HOME / ".cache/puppeteer"
        for product in pup.iterdir() if pup.is_dir() else []:
            if product.is_dir():
                groups[f"puppeteer/{product.name}"] = [p for p in product.iterdir() if p.is_dir()]
        for pw in (CACHES / "ms-playwright", HOME / ".cache/ms-playwright"):
            for p in pw.iterdir() if pw.is_dir() else []:
                if p.is_dir() and "-" in p.name:
                    groups.setdefault(f"playwright/{p.name.rsplit('-', 1)[0]}", []).append(p)
        out = []
        for group, dirs in groups.items():
            # dotted versions (mac_arm-142.0.7444.175) are newer than legacy revision numbers (mac-1069273)
            for p in sorted(dirs, key=lambda d: (len(version_key(d.name)) >= 3, version_key(d.name)))[:-1]:
                out.append({"key": str(p), "path": str(p), "size": du(p), "reason": f"{group}: version plus récente présente"})
        return out


class MlModels(Review):
    id = "ml-models"
    desc = "modèles Hugging Face en cache (re-téléchargeables, souvent volumineux)"

    def candidates(self):
        hub = HOME / ".cache/huggingface/hub"
        return [{"key": p.name, "path": str(p), "size": du(p), "idle_days": round(age_days(p)), "reason": "modèle en cache"}
                for p in (hub.iterdir() if hub.is_dir() else []) if p.name.startswith(("models--", "datasets--"))]


class UserCaches(Review):
    id = "user-caches"
    desc = "gros dossiers de ~/Library/Caches (> 100 Mo) non couverts ailleurs — quitter l'app concernée avant"
    HANDLED = {"pnpm", "Yarn", "pip", "go-build", "Homebrew", "ms-playwright"}

    def candidates(self):
        out = []
        for p in CACHES.iterdir() if CACHES.is_dir() else []:
            if p.name in self.HANDLED or not p.is_dir():
                continue
            size = du(p)
            if size > 100 * 1024 ** 2:
                out.append({"key": p.name, "path": str(p), "size": size, "reason": "cache applicatif"})
        return out

    def remove(self, item):
        rm_contents(item["path"])


class DockerUnused(Review):
    id = "docker-unused"
    desc = "Docker: conteneurs arrêtés, images et volumes non utilisés (docker system prune -a --volumes)"

    def candidates(self):
        if not DockerSafe().up():
            return []
        return [{"key": "all", "path": "docker", "size": DockerSafe().measure(),
                 "reason": "supprime aussi les volumes non attachés (données de bases locales…)"}]

    def remove(self, item):
        sh(["docker", "system", "prune", "-a", "-f", "--volumes"])


class Trash(Review):
    id = "trash"
    desc = "vider la Corbeille (définitif)"

    def candidates(self):
        t = HOME / ".Trash"
        size = du(t)
        return [{"key": "trash", "path": str(t), "size": size, "reason": "suppression définitive"}] if size > 1024 ** 2 else []

    def remove(self, item):
        rm_contents(item["path"])


CATEGORIES = {c.id: c for c in (
    Pnpm(), Npm(), Yarn(), Bun(), Brew(), Python(), Gradle(), Go(), Corepack(), AppCaches(), ClaudeVersions(),
    ClaudeEphemeral(), DockerSafe(),
    Worktrees(), Branches(), ProjectDeps(), NvmVersions(), ClaudeTranscripts(), BrowserBinaries(), MlModels(),
    UserCaches(), DockerUnused(), Trash())}


# ---------- CLI ----------

GIT_CATEGORIES = {"worktrees", "branches", "project-deps"}


def cmd_scan(as_json):
    warm_repos()
    def measure(c):
        if c.tier == "safe":
            return c.measure(), None
        items = c.candidates()
        return sum(i["size"] for i in items if isinstance(i["size"], int)), len(items)

    with ThreadPoolExecutor(6) as pool:
        results = dict(zip(CATEGORIES, pool.map(measure, CATEGORIES.values())))
    rows = [{"id": c.id, "tier": c.tier, "size": results[c.id][0], "count": results[c.id][1], "desc": c.desc}
            for c in CATEGORIES.values()]
    if as_json:
        print(json.dumps({"free": free_space(), "categories": rows}, indent=1, default=str))
        return
    print(f"Espace libre: {human(free_space())}   (STALE_DAYS={STALE_DAYS}, DEV_ROOTS={':'.join(map(str, DEV_ROOTS))})\n")
    for tier in ("safe", "review"):
        print(f"== {tier} ==")
        for r in rows:
            if r["tier"] == tier and (r["size"] or r["count"]):
                count = f"{r['count']:>4} élt" if r["count"] is not None else " " * 8
                print(f"  {r['id']:<20} {human(r['size']):>12} {count}  {r['desc']}")
        print()


def cmd_list(cat, as_json):
    if cat.id in GIT_CATEGORIES:
        warm_repos()
    items = cat.candidates()
    if as_json:
        print(json.dumps(items, indent=1, default=str))
        return
    total = sum(i["size"] for i in items if isinstance(i["size"], int))
    print(f"{cat.id}: {len(items)} candidat(s), {human(total)}")
    for i in sorted(items, key=lambda i: -i["size"] if isinstance(i["size"], int) else 0):
        extra = " [app Claude]" if i.get("app_managed") else ""
        if "idle_days" in i:
            extra += f" (inactif {i['idle_days']} j)"
        print(f"  {human(i['size']):>10}  {i['key']}{extra}\n              ↳ {i['reason']}")


def cmd_clean(cat, keys, all_items):
    if cat.id in GIT_CATEGORIES:
        warm_repos()
    before = free_space()
    if cat.tier == "safe":
        print(f"→ {cat.id}")
        cat.clean()
    else:
        cands = {c["key"]: c for c in cat.candidates()}
        wanted = list(cands) if all_items else keys
        if not wanted:
            sys.exit("clean d'une catégorie review: donner des KEY (voir `list`) ou --all")
        for k in wanted:
            if k not in cands:
                print(f"  refusé (n'est pas/plus candidat): {k}")
                continue
            print(f"→ {k}")
            cat.remove(cands[k])
    if not DRY:
        print(f"Libéré: {human(max(free_space() - before, 0))} — espace libre: {human(free_space())}")


def main():
    global DRY
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--json", action="store_true")
    l = sub.add_parser("list")
    l.add_argument("category", choices=[c for c, v in CATEGORIES.items() if v.tier == "review"])
    l.add_argument("--json", action="store_true")
    c = sub.add_parser("clean")
    c.add_argument("category", choices=list(CATEGORIES))
    c.add_argument("keys", nargs="*")
    c.add_argument("--all", action="store_true")
    c.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "scan":
        cmd_scan(a.json)
    elif a.cmd == "list":
        cmd_list(CATEGORIES[a.category], a.json)
    else:
        DRY = a.dry_run
        cmd_clean(CATEGORIES[a.category], a.keys, a.all)


if __name__ == "__main__":
    main()
