#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS=(awake fan)
TARGETS=(
  "$HOME/.gemini/config/skills"
  "$HOME/.claude/skills"
  "$HOME/.codex/skills"
  "$HOME/.agents/skills"
)

chmod +x "$REPO_DIR/awake/scripts/caffeinate_ctl.py" "$REPO_DIR/fan/scripts/fan_ctl.py"

if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "Compiling fan/scripts/smc_fan..."
  /usr/bin/clang -O2 -Wall -Wextra -Werror \
    -framework IOKit -framework CoreFoundation \
    "$REPO_DIR/fan/scripts/smc_fan.c" \
    -o "$REPO_DIR/fan/scripts/smc_fan"
fi

for target_dir in "${TARGETS[@]}"; do
  mkdir -p "$target_dir"
  resolved_target="$(cd "$target_dir" && pwd)"
  if [[ "$resolved_target" == "$REPO_DIR" ]]; then
    continue
  fi
  for skill in "${SKILLS[@]}"; do
    ln -sfn "$REPO_DIR/$skill" "$target_dir/$skill"
    echo "Linked $target_dir/$skill -> $REPO_DIR/$skill"
  done
done

echo "Installed skills: ${SKILLS[*]}"
