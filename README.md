# skills

Claude Code plugin `laurent`: personal skills shared across repos. Invoke as `/laurent:grill-me`, `/laurent:test-first`, etc.

| Skill | Purpose |
|---|---|
| `grill-me`, `grilling` | Stress-test a plan or design with a relentless interview |
| `codebase-design` | Deep-module vocabulary |
| `test-first` | What makes a test worth keeping; edge-case matrix and red tests before the code; adversarial mode for guards and parsers |
| `sync-main` | Merge origin/main into the branch before review, verify or push |
| `land` | Finished branch → sync, evidence, review, one full verify, PR, CI |
| `domain-modeling` | Glossary and ADRs for a project's domain language |
| `diagnosing-bugs` | Diagnosis loop for hard bugs and regressions |
| `writing-for-agents` | Writing skills, `AGENTS.md` and `CLAUDE.md` |
| `make-interfaces-feel-better` | UI polish details |
| `cleanup` | Free disk space on a Mac: dev and AI caches, stale worktrees and branches, idle `node_modules`, old Node versions. Asks before deleting |

## Two parts, installed separately

| Part | What | Where it runs | Install |
|---|---|---|---|
| Plugin `laurent` (`skills/`) | The skills above, `cleanup` included | Claude Code, per repo or per user | [Enable in a repo](#enable-in-a-repo) |
| Daily job (`scheduled/worktree-cleanup/`) | Removes merged, idle worktrees by itself at 13:00 | A macOS LaunchAgent, per machine | [`scheduled/worktree-cleanup/README.md`](scheduled/worktree-cleanup/README.md) |

They do not depend on each other. The skill is on demand and asks before each deletion; the job is unattended and only removes worktrees that are provably merged and idle.

### Code folder differs between machines

Both look for repositories in `CLEANUP_DEV_ROOTS` (colon-separated) or, when unset, in `~/Developer` and `~/Documents/dev`, whichever exist. A machine that uses either needs no configuration. For another folder:

- skill: export `CLEANUP_DEV_ROOTS` in the shell that starts Claude Code, or in `env` of `~/.claude/settings.json`;
- daily job: `install.sh --roots <folder>[:<folder>]`.

## Enable in a repo

Commit this in the repo's `.claude/settings.json`; it works locally and in Claude Cloud sessions, which clone the repo and read the file.

```json
{
  "extraKnownMarketplaces": {
    "laurent-skills": { "source": { "source": "github", "repo": "iozz/skills" } },
    "laurent-perso": { "source": { "source": "github", "repo": "iozz/review-gate" } }
  },
  "enabledPlugins": {
    "laurent@laurent-skills": true,
    "review-gate@laurent-perso": true
  }
}
```

Drop the `laurent-perso` / `review-gate` entries for a repo that does not use the review gate.

Pin a marketplace for reproducible installs by adding `"ref": "<tag or commit>"` to its `source`. Unpinned, it tracks `main`.

Local test without GitHub: `claude --plugin-dir <path to this repo>`.

## Adding a skill

Put it in `skills/<name>/`, list it in `THIRD-PARTY.md` if it comes from elsewhere, update the description in `.claude-plugin/marketplace.json`, then run `claude plugin validate .`. Bump `version` in `.claude-plugin/plugin.json` so installed copies update.

Sources and licences: see `THIRD-PARTY.md`.

## License

MIT, see `LICENSE`. Third-party skills keep their own licence: `THIRD-PARTY.md`.
