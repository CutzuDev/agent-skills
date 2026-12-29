# macOS Agent Skills

Global AI agent skills for macOS (`Antigravity`, `Claude Code`, `Codex`, and `~/.agents/skills`):

- **[`awake`](./awake/SKILL.md)** — Start, check, extend, or stop detached macOS `caffeinate` sessions (for a duration, until a clock time/timestamp, or indefinitely; defaults to keeping both screen ON and system awake) plus display brightness dimming & auto-restore via macOS `DisplayServices`.
- **[`fan`](./fan/SKILL.md)** — Read and set macOS MacBook/Mac fan speeds for both fans (or left/right individually) directly via IOKit `AppleSMC` (RPM, percentage, `min`/`mid`/`max`/`auto`, Apple Silicon `Ftst` + `flt ` and Intel `fpe2` + `FS! ` support).

## Install on a New Mac

```bash
git clone https://github.com/CutzuDev/agent-skills.git ~/.gemini/config/skills
cd ~/.gemini/config/skills
./install.sh
```

`install.sh` compiles `fan/scripts/smc_fan` (using Xcode Command Line Tools `clang`) and symlinks both skills into:
- `~/.gemini/config/skills/`
- `~/.claude/skills/`
- `~/.codex/skills/`
- `~/.agents/skills/`

## Quick Usage

```bash
# Awake
python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py guide
python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --until 18:00 --brightness 25% --restore-brightness
python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py status
python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py stop

# Fan
python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py guide
python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py status
sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50%
sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py auto
```
