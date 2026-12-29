# Agent Skills

Global AI agent skills for **Antigravity**, **Claude Code**, **Codex**, and **Pi** (`~/.agents/skills`).

## Cross-Platform Skills (macOS, Linux, Windows)

- **[`vercel-token-pass`](./vercel-token-pass/SKILL.md)** — Check live **Vercel Token Pass** usage, remaining monthly allowance, 5-hour window cap, reset countdowns, and AI Gateway credit balance via `GET https://ai-gateway.vercel.sh/v1/credits` with fixed-width `[█···]` text progress bars (zero-dependency Node.js 18+ script; auto-reads `AI_GATEWAY_API_KEY` or Pi's `auth.json` without printing secrets).

## Linux Headed-Browser Skills

- **[`browser-use`](./browser-use/SKILL.md)** — Operate a persistent, non-headless Linux Edge or Chromium browser via Playwright MCP (CDP `127.0.0.1:9222`, `1920x1080`, live noVNC `:6080`) with bundled health/recovery (`browser-health.sh`), `ffmpeg` 1080p MP4 recording (`browser-record.sh`), Win11 UA init script (`playwright-win11-init.cjs`), and troubleshooting playbook (`references/edge-cases.md`). Auto-detects Edge vs Chromium and LAN IP at runtime (no hardcoded host IPs or credentials).

## macOS Skills

- **[`awake`](./awake/SKILL.md)** — Start, check, extend, or stop detached macOS `caffeinate` sessions (for a duration, until a clock time/timestamp, or indefinitely; defaults to keeping both screen ON and system awake) plus display brightness dimming & auto-restore via macOS `DisplayServices`.
- **[`fan`](./fan/SKILL.md)** — Read and set macOS MacBook/Mac fan speeds for both fans (or left/right individually) directly via IOKit `AppleSMC` (RPM, percentage, `min`/`mid`/`max`/`auto`, Apple Silicon `Ftst` + `flt ` and Intel `fpe2` + `FS! ` support).

## Install with an AI Agent

Paste this prompt into **Claude Code**, **Codex**, **Antigravity**, **Pi**, or **T3 Code**:

```text
Install my global agent skills from https://github.com/CutzuDev/agent-skills:
1. Clone (or `git pull` if already cloned) the repo into `~/.local/share/agent-skills` (using `gh repo clone CutzuDev/agent-skills ~/.local/share/agent-skills` or `git clone`).
2. Run the installer for this OS:
   - macOS / Linux: `~/.local/share/agent-skills/install.sh` (compiles `fan/scripts/smc_fan` on macOS, installs only OS-compatible skills, preserves any existing host-customized skill dirs unless `--force` is passed, and links into detected harnesses: Antigravity + T3 Antigravity `skills.json`, Claude Code, Codex, and `~/.agents/skills` for Pi).
   - Windows (PowerShell): `& "$HOME\.local\share\agent-skills\install.ps1"` (links cross-platform skills via NTFS junctions into detected harnesses).
3. Verify installed skills without changing system state:
   - All platforms: `node ~/.local/share/agent-skills/vercel-token-pass/scripts/token_pass_usage.mjs status`
   - Linux browser hosts: `bash ~/.agents/skills/browser-use/scripts/browser-health.sh status`
   - macOS only:
     - `python3 ~/.local/share/agent-skills/awake/scripts/caffeinate_ctl.py status`
     - `python3 ~/.local/share/agent-skills/fan/scripts/fan_ctl.py status`
4. Report which harnesses were linked vs skipped and confirm all compatible skills are ready.
```

## Manual Install

### macOS & Linux

```bash
git clone https://github.com/CutzuDev/agent-skills.git ~/.local/share/agent-skills
cd ~/.local/share/agent-skills
./install.sh
```

### Windows (PowerShell)

```powershell
git clone https://github.com/CutzuDev/agent-skills.git "$HOME\.local\share\agent-skills"
& "$HOME\.local\share\agent-skills\install.ps1"
```

### How the Installer Works

Both `install.sh` and `install.ps1` auto-detect installed harnesses and link only compatible skills for the current OS (`--all` / `-All` links all harness dirs, `--all-os` / `-AllOs` includes all OS-specific skills, `--skill <name>` / `-Skill <name>` installs specific skills, and `--force` replaces existing real skill directories):

- **Antigravity** (`~/.gemini/config/skills/` + registers in `~/.t3/userdata/providers/antigravity/*/config/skills.json` when T3 Code Antigravity is present)
- **Claude Code** (`~/.claude/skills/`)
- **Codex** (`~/.codex/skills/`)
- **Pi / Shared Agents** (`~/.agents/skills/`)

On macOS, `install.sh` also compiles `fan/scripts/smc_fan` via Xcode Command Line Tools `clang`.

## Quick Usage

```bash
# Vercel Token Pass (macOS, Linux, Windows)
node vercel-token-pass/scripts/token_pass_usage.mjs status
node vercel-token-pass/scripts/token_pass_usage.mjs status --json
node vercel-token-pass/scripts/token_pass_usage.mjs guide

# Browser Use (Linux headed browser hosts)
bash browser-use/scripts/browser-health.sh status
bash browser-use/scripts/browser-health.sh focus
bash browser-use/scripts/browser-record.sh clip 8

# Awake (macOS)
python3 awake/scripts/caffeinate_ctl.py guide
python3 awake/scripts/caffeinate_ctl.py start --until 18:00 --brightness 25% --restore-brightness
python3 awake/scripts/caffeinate_ctl.py status
python3 awake/scripts/caffeinate_ctl.py stop

# Fan (macOS)
python3 fan/scripts/fan_ctl.py guide
python3 fan/scripts/fan_ctl.py status
sudo python3 fan/scripts/fan_ctl.py set 50%
sudo python3 fan/scripts/fan_ctl.py auto
```
