# macOS Agent Skills

Global AI agent skills for macOS (`Antigravity`, `Claude Code`, `Codex`, and `~/.agents/skills`):

- **[`awake`](./awake/SKILL.md)** — Start, check, extend, or stop detached macOS `caffeinate` sessions (for a duration, until a clock time/timestamp, or indefinitely; defaults to keeping both screen ON and system awake) plus display brightness dimming & auto-restore via macOS `DisplayServices`.
- **[`fan`](./fan/SKILL.md)** — Read and set macOS MacBook/Mac fan speeds for both fans (or left/right individually) directly via IOKit `AppleSMC` (RPM, percentage, `min`/`mid`/`max`/`auto`, Apple Silicon `Ftst` + `flt ` and Intel `fpe2` + `FS! ` support).

## Install with an AI Agent

Paste this prompt into **Claude Code**, **Codex**, **Antigravity**, or **T3 Code**:

```text
Install my global macOS agent skills from https://github.com/CutzuDev/agent-skills:
1. Clone (or `git pull` if already cloned) the repo into `~/.local/share/agent-skills` (using `gh repo clone CutzuDev/agent-skills ~/.local/share/agent-skills` or `git clone`).
2. Run `~/.local/share/agent-skills/install.sh` so it compiles `fan/scripts/smc_fan` and links each skill only into the agent harnesses installed on this machine (Antigravity, Claude Code, Codex, `~/.agents/skills`).
3. Verify both skills without changing system state by running:
   - `python3 ~/.local/share/agent-skills/awake/scripts/caffeinate_ctl.py status`
   - `python3 ~/.local/share/agent-skills/fan/scripts/fan_ctl.py status`
4. Report which harnesses were linked vs skipped and confirm both skills are ready.
```

## Manual Install

```bash
git clone https://github.com/CutzuDev/agent-skills.git ~/.local/share/agent-skills
cd ~/.local/share/agent-skills
./install.sh
```

`install.sh` compiles `fan/scripts/smc_fan` (using Xcode Command Line Tools `clang`), checks which agent harnesses are installed on the machine, and links all skills only into detected providers (pass `./install.sh --all` to force all targets):
- **Antigravity** (`~/.gemini/config/skills/`) — detected via `~/.gemini`, T3 Antigravity provider, `agy`, or `gemini`
- **Claude Code** (`~/.claude/skills/`) — detected via `~/.claude` or `claude`
- **Codex** (`~/.codex/skills/`) — detected via `~/.codex` or `codex`
- **Shared Agents** (`~/.agents/skills/`) — detected via `~/.agents`

## Quick Usage

```bash
# Awake
python3 awake/scripts/caffeinate_ctl.py guide
python3 awake/scripts/caffeinate_ctl.py start --until 18:00 --brightness 25% --restore-brightness
python3 awake/scripts/caffeinate_ctl.py status
python3 awake/scripts/caffeinate_ctl.py stop

# Fan
python3 fan/scripts/fan_ctl.py guide
python3 fan/scripts/fan_ctl.py status
sudo python3 fan/scripts/fan_ctl.py set 50%
sudo python3 fan/scripts/fan_ctl.py auto
```
