#!/usr/bin/env sh
set -eu

TARGETS="${1:-all}"
PROJECT_LOCAL="${PROJECT_LOCAL:-0}"
FORCE="${FORCE:-0}"

SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd "$SCRIPT_DIR/.." && pwd)
SKILLS_ROOT="$REPO_ROOT/skills"
SKILL_NAMES="yada yada-doctor yada-zotero-setup"

expand_targets() {
  if [ "$TARGETS" = "all" ]; then
    printf '%s\n' codex claude opencode
  else
    printf '%s' "$TARGETS" | tr ',' '\n'
  fi
}

target_root() {
  name="$1"
  if [ "$PROJECT_LOCAL" = "1" ]; then
    case "$name" in
      codex) printf '%s\n' "$REPO_ROOT/.codex/skills" ;;
      claude) printf '%s\n' "$REPO_ROOT/.claude/skills" ;;
      opencode) printf '%s\n' "$REPO_ROOT/.opencode/skills" ;;
      *) echo "Unknown target: $name" >&2; exit 2 ;;
    esac
    return
  fi

  case "$name" in
    codex) printf '%s\n' "$HOME/.codex/skills" ;;
    claude) printf '%s\n' "$HOME/.claude/skills" ;;
    opencode) printf '%s\n' "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills" ;;
    *) echo "Unknown target: $name" >&2; exit 2 ;;
  esac
}

install_link() {
  source="$1"
  destination="$2"
  parent=$(dirname "$destination")
  mkdir -p "$parent"

  if [ -e "$destination" ] || [ -L "$destination" ]; then
    if [ "$FORCE" != "1" ] && [ ! -L "$destination" ]; then
      echo "Refusing to replace non-link path: $destination. Re-run with FORCE=1 if intended." >&2
      exit 1
    fi
    rm -rf "$destination"
  fi

  ln -s "$source" "$destination"
}

for target in $(expand_targets); do
  root=$(target_root "$target")
  for skill in $SKILL_NAMES; do
    install_link "$SKILLS_ROOT/$skill" "$root/$skill"
    echo "Linked $target skill $skill -> $SKILLS_ROOT/$skill"
  done
done
