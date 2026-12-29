#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FORCE_ALL=0

for arg in "$@"; do
  case "$arg" in
    --all) FORCE_ALL=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--all]"
      echo "  Detects installed AI agent harnesses and links all skills from this repo."
      echo "  --all   Create and link into all known harness directories even if not detected."
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

# Auto-discover every top-level skill folder containing SKILL.md
SKILLS=()
for skill_md in "$REPO_DIR"/*/SKILL.md; do
  [[ -f "$skill_md" ]] || continue
  SKILLS+=("$(basename "$(dirname "$skill_md")")")
done

if [[ ${#SKILLS[@]} -eq 0 ]]; then
  echo "Error: no skills found in $REPO_DIR" >&2
  exit 1
fi

for script in "$REPO_DIR"/*/scripts/*.py; do
  [[ -f "$script" ]] && chmod +x "$script"
done

if [[ "$(uname -s)" == "Darwin" && -f "$REPO_DIR/fan/scripts/smc_fan.c" ]]; then
  if command -v clang >/dev/null 2>&1; then
    echo "Compiling fan/scripts/smc_fan..."
    clang -O2 -Wall -Wextra -Werror \
      -framework IOKit -framework CoreFoundation \
      "$REPO_DIR/fan/scripts/smc_fan.c" \
      -o "$REPO_DIR/fan/scripts/smc_fan"
  else
    echo "Warning: clang not found; install Xcode Command Line Tools before using the fan skill." >&2
  fi
fi

is_installed_antigravity() {
  [[ -d "$HOME/.gemini" || -d "$HOME/.t3/userdata/providers/antigravity" ]] \
    || command -v agy >/dev/null 2>&1 \
    || command -v gemini >/dev/null 2>&1
}

is_installed_claude() {
  [[ -d "$HOME/.claude" ]] || command -v claude >/dev/null 2>&1
}

is_installed_codex() {
  [[ -d "$HOME/.codex" ]] || command -v codex >/dev/null 2>&1
}

is_installed_agents() {
  [[ -d "$HOME/.agents" ]]
}

link_provider() {
  local name="$1"
  local check_fn="$2"
  local target_dir="$3"

  if [[ "$FORCE_ALL" -eq 0 ]] && ! "$check_fn"; then
    echo "Skipped $name (harness not detected)"
    return 0
  fi

  mkdir -p "$target_dir"
  local resolved_target
  resolved_target="$(cd "$target_dir" && pwd)"

  if [[ "$resolved_target" == "$REPO_DIR" ]]; then
    echo "$name: skills already live in $target_dir"
    return 0
  fi

  for skill in "${SKILLS[@]}"; do
    ln -sfn "$REPO_DIR/$skill" "$target_dir/$skill"
    echo "$name: linked $target_dir/$skill -> $REPO_DIR/$skill"
  done
}

link_provider "Antigravity"   is_installed_antigravity "$HOME/.gemini/config/skills"
link_provider "Claude Code"   is_installed_claude      "$HOME/.claude/skills"
link_provider "Codex"         is_installed_codex       "$HOME/.codex/skills"
link_provider "Shared Agents" is_installed_agents      "$HOME/.agents/skills"

echo "Done. Skills available: ${SKILLS[*]}"
