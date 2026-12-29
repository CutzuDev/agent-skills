#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS_NAME="$(uname -s)"
FORCE_ALL_HARNESSES=0
FORCE_ALL_OS=0
FORCE_OVERWRITE=0
ONLY_SKILLS=()

# OS-specific skill filters (skipped on incompatible OS unless --all-os or --skill is given)
MACOS_ONLY_SKILLS=("awake" "fan")
LINUX_ONLY_SKILLS=("browser-use")

in_list() {
  local needle="$1"; shift
  for item in "$@"; do
    [[ "$item" == "$needle" ]] && return 0
  done
  return 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      FORCE_ALL_HARNESSES=1
      shift
      ;;
    --all-os)
      FORCE_ALL_OS=1
      shift
      ;;
    --force)
      FORCE_OVERWRITE=1
      shift
      ;;
    --skill)
      if [[ $# -lt 2 ]]; then
        echo "Error: --skill requires a skill name" >&2
        exit 2
      fi
      ONLY_SKILLS+=("$2")
      shift 2
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--all] [--all-os] [--force] [--skill <name>]..."
      echo "  Detects installed AI agent harnesses and links compatible skills from this repo."
      echo "  --all          Link into all known harness directories even if not detected."
      echo "  --all-os       Also link OS-specific skills (macOS awake/fan, Linux browser-use)."
      echo "  --force        Replace existing real (non-symlink) skill directories."
      echo "  --skill NAME   Install only the named skill(s) (repeatable)."
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

# Auto-discover every top-level skill folder containing SKILL.md
ALL_SKILLS=()
for skill_md in "$REPO_DIR"/*/SKILL.md; do
  [[ -f "$skill_md" ]] || continue
  ALL_SKILLS+=("$(basename "$(dirname "$skill_md")")")
done

if [[ ${#ALL_SKILLS[@]} -eq 0 ]]; then
  echo "Error: no skills found in $REPO_DIR" >&2
  exit 1
fi

SKILLS=()
SKIPPED_OS=()
if [[ ${#ONLY_SKILLS[@]} -gt 0 ]]; then
  for req in "${ONLY_SKILLS[@]}"; do
    if [[ ! -f "$REPO_DIR/$req/SKILL.md" ]]; then
      echo "Error: skill '$req' not found in $REPO_DIR" >&2
      exit 1
    fi
    SKILLS+=("$req")
  done
else
  for skill in "${ALL_SKILLS[@]}"; do
    if [[ "$FORCE_ALL_OS" -eq 0 ]]; then
      if [[ "$OS_NAME" != "Darwin" ]] && in_list "$skill" "${MACOS_ONLY_SKILLS[@]}"; then
        SKIPPED_OS+=("$skill")
        continue
      fi
      if [[ "$OS_NAME" != "Linux" ]] && in_list "$skill" "${LINUX_ONLY_SKILLS[@]}"; then
        SKIPPED_OS+=("$skill")
        continue
      fi
    fi
    SKILLS+=("$skill")
  done
fi

if [[ ${#SKILLS[@]} -eq 0 ]]; then
  echo "No compatible skills selected for $OS_NAME." >&2
  exit 1
fi

if [[ ${#SKIPPED_OS[@]} -gt 0 ]]; then
  echo "Skipped OS-specific skills on $OS_NAME: ${SKIPPED_OS[*]} (use --all-os to include)"
fi

for script in "$REPO_DIR"/*/scripts/*.py "$REPO_DIR"/*/scripts/*.mjs "$REPO_DIR"/*/scripts/*.sh; do
  [[ -f "$script" ]] && chmod +x "$script"
done

if [[ "$OS_NAME" == "Darwin" && -f "$REPO_DIR/fan/scripts/smc_fan.c" ]]; then
  for skill in "${SKILLS[@]}"; do
    if [[ "$skill" == "fan" ]]; then
      if command -v clang >/dev/null 2>&1; then
        echo "Compiling fan/scripts/smc_fan..."
        clang -O2 -Wall -Wextra -Werror \
          -framework IOKit -framework CoreFoundation \
          "$REPO_DIR/fan/scripts/smc_fan.c" \
          -o "$REPO_DIR/fan/scripts/smc_fan"
      else
        echo "Warning: clang not found; install Xcode Command Line Tools before using the fan skill." >&2
      fi
      break
    fi
  done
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

# ~/.agents/skills is natively discovered by Pi, Codex, and Agent Skills-compatible tools
is_installed_agents() {
  [[ -d "$HOME/.agents" || -d "$HOME/.pi" ]] || command -v pi >/dev/null 2>&1
}

ensure_t3_antigravity_skills_json() {
  local agy_root="$HOME/.t3/userdata/providers/antigravity"
  [[ -d "$agy_root" ]] || return 0
  command -v node >/dev/null 2>&1 || return 0

  for inst_dir in "$agy_root"/*; do
    [[ -d "$inst_dir" ]] || continue
    local cfg_dir="$inst_dir/config"
    local skills_json="$cfg_dir/skills.json"
    mkdir -p "$cfg_dir"
    node -e '
      const fs = require("fs");
      const file = process.argv[1];
      const target = process.argv[2];
      let doc = { entries: [] };
      if (fs.existsSync(file)) {
        try { doc = JSON.parse(fs.readFileSync(file, "utf8")); } catch {}
      }
      if (!Array.isArray(doc.entries)) doc.entries = [];
      if (!doc.entries.some(e => e && e.path === target)) {
        doc.entries.push({ path: target });
        fs.writeFileSync(file, JSON.stringify(doc) + "\n", { encoding: "utf8", mode: 0o600 });
        console.log("T3 Antigravity: registered " + target + " in " + file);
      }
    ' "$skills_json" "$HOME/.gemini/config/skills"
  done
}

link_provider() {
  local name="$1"
  local check_fn="$2"
  local target_dir="$3"

  if [[ "$FORCE_ALL_HARNESSES" -eq 0 ]] && ! "$check_fn"; then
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
    local dst="$target_dir/$skill"
    if [[ -d "$dst" && ! -L "$dst" ]]; then
      if [[ "$FORCE_OVERWRITE" -eq 1 ]]; then
        rm -rf "$dst"
      else
        echo "$name: kept existing custom directory $dst (pass --force to replace)"
        continue
      fi
    fi
    ln -sfn "$REPO_DIR/$skill" "$dst"
    echo "$name: linked $dst -> $REPO_DIR/$skill"
  done
}

link_provider "Antigravity"        is_installed_antigravity "$HOME/.gemini/config/skills"
if [[ "$FORCE_ALL_HARNESSES" -eq 1 ]] || is_installed_antigravity; then
  ensure_t3_antigravity_skills_json
fi
link_provider "Claude Code"        is_installed_claude      "$HOME/.claude/skills"
link_provider "Codex"              is_installed_codex       "$HOME/.codex/skills"
link_provider "Shared Agents / Pi" is_installed_agents      "$HOME/.agents/skills"

echo "Done. Skills available: ${SKILLS[*]}"
