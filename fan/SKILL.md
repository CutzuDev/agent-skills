---
name: fan
description: >-
  Read or set macOS MacBook/Mac fan speeds for both fans (or an individual fan)
  via AppleSMC — by exact RPM, percentage (0%–100%), or presets (auto, min, mid,
  max). Use this skill whenever the user asks to check fan RPM/status, set fan
  speed for both fans or left/right fan, crank fans to max/full blast, quiet
  fans down, or restore automatic macOS fan control.
---

# Fan (macOS AppleSMC Fan Control)

Read and control macOS fan speeds for all detected fans (e.g., both Left/Fan 0
and Right/Fan 1 on dual-fan MacBook Pros) directly through `AppleSMC` via
IOKit, supporting both Apple Silicon (`flt ` + `Ftst` unlock) and Intel
(`fpe2` + `FS! `) Macs.

## Helper Scripts

- [scripts/fan_ctl.py](./scripts/fan_ctl.py) — main Python 3 CLI
- [scripts/smc_fan.c](./scripts/smc_fan.c) — native IOKit `AppleSMC` helper source (compiled to `scripts/smc_fan`)

Canonical path:
`~/.gemini/config/skills/fan/scripts/fan_ctl.py`

## Workflow

1. **Determine the user's intent**:
   - **Check fan speeds / status** ("check fan speed", "`$fan status`") → `status` (**no `sudo` required**).
   - **Set both fans to the same speed**:
     - Exact RPM: `set 4000` or `set 4000rpm`
     - Percentage of each fan's `[min, max]` range: `set 50%` (`0%` = min RPM, `100%` = max RPM)
     - Presets: `set min`, `set mid`, `set max`, `set auto` (or subcommands `min`, `max`, `auto`)
   - **Set each fan independently**:
     - `set --left 3500 --right 4500` or `set --fan0 50% --fan1 70%`
   - **Set a single fan**:
     - `set 4000 --fan 0` (or `--fan left` / `--fan 1` / `--fan right`)
   - **Restore automatic macOS fan control**:
     - `auto` (resets both fans to `F{i}Md = 0` and clears Apple Silicon `Ftst = 0` when all fans are auto)
   - **Help / guide** ("`$fan guide`", "`$fan help`") → `guide` (or `help`).

2. **Privileges for writing SMC keys**:
   - `status`, `guide`, and `--dry-run` run **without `sudo`**.
   - Writing fan speeds (`set`, `auto`, `min`, `max`) requires root privileges (`sudo`) because `AppleSMC` rejects non-root writes.
   - First check if `sudo -n` works (e.g., if the user configured a `sudoers` rule for `smc_fan` or has an active sudo timestamp).
   - If `sudo -n` fails in T3 Code, use `request_secret` (`delivery: "file"`) to obtain the user's sudo password (reusing the thread's valid sudo file if one already exists), then run:
     ```bash
     sudo -S -p '' python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50% < "$SECRET_FILE"
     ```
   - Never ask for a sudo password in plain chat text.

3. **Run the command**:

   ```bash
   # Check current RPM, target RPM, min/max, mode, and Ftst (no sudo needed)
   python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py status

   # Set BOTH fans to 50% of their RPM range
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50%

   # Set BOTH fans to 4000 RPM
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 4000

   # Set Left (Fan 0) and Right (Fan 1) fans to different speeds
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set --left 3500 --right 4500

   # Shortcuts for both fans
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py max
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py min
   sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py auto

   # Preview SMC writes without root or hardware changes
   python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50% --dry-run

   # Show quick usage guide
   python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py guide
   ```

4. **Verify and report**:
   - Report each fan's mode (`auto`/`manual`), target RPM, current actual RPM (fans take a few seconds to spin up/down), and min–max range.
   - If **Macs Fan Control** (or TG Pro) is running, warn the user that the app may overwrite SMC fan targets back to its active preset unless quit (pass `--quit-mfc` only if the user asks to quit Macs Fan Control).

## Safety & Behavior Notes

- **Safe RPM clamping**: Target RPMs are clamped to each fan's hardware `[min, max]` range read from `F{i}Mn` and `F{i}Mx` so fans are never accidentally stopped (`0 RPM`) unless `--allow-zero` is explicitly passed.
- **Apple Silicon `Ftst` handling**: On Apple Silicon Macs, `fan_ctl.py` automatically sets `Ftst = 1` before manual control (retrying briefly while `thermalmonitord` hands off control) and resets `Ftst = 0` when all fans return to `auto`.
- **Optional passwordless sudo**: If the user asks to skip sudo prompts in the future, they can install a root-owned copy of `smc_fan` (e.g. `/usr/local/bin/smc_fan`) and add a narrow `/etc/sudoers.d/smc_fan` rule scoped solely to that binary.
- **macOS only**: Requires `AppleSMC` via IOKit on macOS.
