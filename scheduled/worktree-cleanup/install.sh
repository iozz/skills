#!/usr/bin/env bash
# Installs the daily worktree-cleanup LaunchAgent for this machine (macOS).
#
#   install.sh                        dry run: the agent only logs what it would do
#   install.sh --apply                the agent really removes worktrees
#   install.sh --roots /a:/b          code folders (default: ~/Developer and ~/Documents/dev, whichever exist)
#   install.sh --print                print the LaunchAgent that would be installed, change nothing
#   install.sh --uninstall            unload and delete the LaunchAgent
#
# The agent runs the script from this clone, so `git pull` updates it. Re-run this script to change
# mode or folders, or if the clone moves.
set -euo pipefail

LABEL=com.laurent.worktree-cleanup
HERE="$(cd "$(dirname "$0")" && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
APPLY=0
ROOTS=""
PRINT=0

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --roots) ROOTS="${2:?--roots needs a value}"; shift ;;
    --print) PRINT=1 ;;
    --uninstall)
      launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
      rm -f "$PLIST"
      echo "Removed $LABEL"
      exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

command -v python3 >/dev/null || { echo "python3 not found" >&2; exit 1; }
command -v git >/dev/null || { echo "git not found" >&2; exit 1; }
PYTHON="$(command -v python3)"

# The code folders must exist, or the agent would silently do nothing.
if [ -n "$ROOTS" ]; then
  IFS=: read -r -a dirs <<<"$ROOTS"
  for d in "${dirs[@]}"; do
    [ -d "$d" ] || { echo "not a folder: $d" >&2; exit 1; }
  done
elif [ ! -d "$HOME/Developer" ] && [ ! -d "$HOME/Documents/dev" ]; then
  echo "Neither ~/Developer nor ~/Documents/dev exists: pass --roots <folder>[:<folder>]" >&2
  exit 1
fi

apply_line=""
[ "$APPLY" = 1 ] && apply_line="    <string>--apply</string>
"
roots_line=""
[ -n "$ROOTS" ] && roots_line="    <key>CLEANUP_DEV_ROOTS</key><string>$ROOTS</string>
"

# launchd starts with a bare PATH. Give it the folders of the tools the script calls (git, gh, docker,
# pnpm and the node it needs...) as found now, not the whole interactive PATH (it holds session-only
# entries).
agent_path=""
add_dir() {
  case ":$agent_path:" in *":$1:"*) ;; *) agent_path="${agent_path:+$agent_path:}$1" ;; esac
}
for tool in python3 git gh docker pnpm node; do
  p="$(command -v "$tool" 2>/dev/null || true)"
  [ -n "$p" ] || continue
  dir="$(dirname "$p")"
  # fnm puts node in a per-shell folder that disappears; its "default" alias is stable.
  case "$dir" in
    */fnm_multishells/*)
      [ -d "$HOME/.local/share/fnm/aliases/default/bin" ] && dir="$HOME/.local/share/fnm/aliases/default/bin" || continue ;;
  esac
  add_dir "$dir"
done
for dir in /usr/local/bin /usr/bin /bin /usr/sbin /sbin; do add_dir "$dir"; done
PATH_VALUE="$agent_path"

# Fill the template. Values go through awk's ENVIRON so that '/', '&' and the like need no escaping.

RENDERED="$(mktemp)"
trap 'rm -f "$RENDERED"' EXIT
PYTHON="$PYTHON" SCRIPT="$HERE/worktree-cleanup.py" HOME_DIR="$HOME" PATH_VALUE="$PATH_VALUE" \
APPLY_LINE="$apply_line" ROOTS_LINE="$roots_line" \
awk '
  function sub_all(s, token, value,   out, i) {
    out = ""
    while ((i = index(s, token)) > 0) { out = out substr(s, 1, i - 1) value; s = substr(s, i + length(token)) }
    return out s
  }
  {
    line = $0
    if (line == "@APPLY@  </array>") { printf "%s", ENVIRON["APPLY_LINE"]; print "  </array>"; next }
    if (line == "@ROOTS@  </dict>") { printf "%s", ENVIRON["ROOTS_LINE"]; print "  </dict>"; next }
    line = sub_all(line, "@PYTHON@", ENVIRON["PYTHON"])
    line = sub_all(line, "@SCRIPT@", ENVIRON["SCRIPT"])
    line = sub_all(line, "@HOME@", ENVIRON["HOME_DIR"])
    line = sub_all(line, "@PATH@", ENVIRON["PATH_VALUE"])
    print line
  }
' "$HERE/$LABEL.plist.template" >"$RENDERED"

plutil -lint "$RENDERED" >/dev/null

if [ "$PRINT" = 1 ]; then
  cat "$RENDERED"
  exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cp "$RENDERED" "$PLIST"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

mode="dry run (logs only)"
[ "$APPLY" = 1 ] && mode="REAL (removes worktrees)"
echo "Installed $LABEL: daily at 13:00, $mode"
echo "  script : $HERE/worktree-cleanup.py"
echo "  log    : ~/Library/Logs/worktree-cleanup.log"
