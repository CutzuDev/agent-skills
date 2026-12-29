---
name: awake
description: >-
  Start, check, extend, or stop macOS caffeinate to keep the Mac awake for a
  specified duration (e.g., 30 minutes, 2 hours, 1h30m), until a specific clock
  time or timestamp (e.g., 11:30, 5:30 PM, 2026-12-29 18:00), or indefinitely,
  and optionally dim, set, or restore macOS display brightness. Use this skill
  whenever the user asks to turn on/off caffeinate, keep their Mac awake,
  prevent display or system sleep, dim or change display brightness, or check
  awake/caffeinate status.
---

# Awake (macOS Caffeinate)

Keep a macOS machine awake using `/usr/bin/caffeinate` via a detached helper
script so the assertion survives after the agent's shell command exits and
never disturbs other applications' `caffeinate` assertions.

## Helper Script

Use the bundled Python 3 helper script located alongside this skill:

- [scripts/caffeinate_ctl.py](./scripts/caffeinate_ctl.py)

Canonical path:
`~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py`

## Workflow

1. **Determine the user's intent**:
   - **Duration** ("for 45 minutes", "for 2h30m", "for 1.5 hours") → use `start --for <duration>`.
   - **Until a time** ("until 11:30", "until 5pm", "until 23:00", "until tomorrow 9am") → use `start --until <time>`.
     - Prefer unambiguous 24-hour `HH:MM` or explicit `am`/`pm` (e.g., `11:30`, `17:30`, `5:30pm`, `2026-12-29 18:00`).
     - If the user writes an ambiguous 12-hour time like "until 2:30" and context does not make AM vs PM obvious, pick the upcoming occurrence (e.g. `14:30` if it is currently morning) and state the resolved timestamp clearly, or ask if genuinely uncertain.
   - **Indefinite** ("keep awake until I say stop", "turn on caffeinate") → use `start --indefinite`.
   - **Check status** ("is caffeinate running?", "how long left?") → use `status`.
   - **Turn off / cancel** ("turn off caffeinate", "stop caffeinate") → use `stop` (add `--restore-brightness` to restore pre-dim brightness, or `--all` only if explicitly asked to stop unmanaged processes too).
   - **Display brightness** ("dim brightness to 25%", "set brightness to 50%", "what's my brightness?", "restore brightness") → use `brightness <level>` (alias `dim`), `brightness` (read), or `brightness restore`.
   - **Help / guide** ("how do I use awake?", "`$awake help`", "`$awake guide`") → use `guide` (or `help`) and show the usage guide cleanly.

2. **Choose the sleep-prevention mode and optional brightness** (default keeps **both the screen ON and the system awake**):
   - `--mode all` (**default**): `-dimsu` for timed sessions (`--for` / `--until`) or `-dims` for `--indefinite` — keeps **both the display ON and the system awake** (prevents display sleep, idle sleep, disk idle sleep, AC system sleep, and asserts `UserIsActive` on timed runs so the screen wakes if off and stays on). No `--mode` flag is needed unless the user specifically asks to let the screen sleep.
   - `--mode system`: `-i -m -s` — keeps system and disks awake while allowing the display to sleep.
   - `--mode display`: `-d -i` — prevents display and idle sleep.
   - `--flags <flags>`: pass explicit `caffeinate` assertion flags (e.g., `--flags -dims`) when requested.
   - `--brightness <level>`: dim or set main display brightness when starting (accepts `25%`, `25`, or `0.25`) and saves the prior level.
   - `--restore-brightness`: automatically restore the saved brightness when the timer expires or when `stop` is called.

3. **Run the command**:

   ```bash
   # Keep awake for a time period
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --for 2h30m

   # Keep awake until a specific time and dim display to 25% (auto-restoring when done)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --until 11:30 --brightness 25% --restore-brightness

   # Keep awake with display allowed to sleep
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --for 1h --mode system

   # Keep awake indefinitely until stopped
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --indefinite

   # Check, dim, or restore main display brightness directly (alias: dim)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py brightness
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py brightness 25%
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py brightness restore

   # Check status (shows managed instance, brightness & any external caffeinate processes)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py status

   # Stop the agent-managed caffeinate instance (add --restore-brightness to restore saved brightness)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py stop

   # Stop ALL caffeinate processes including unmanaged ones (ONLY if explicitly requested)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py stop --all

   # Show the built-in quick guide (aliases: help, guide)
   python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py guide
   ```

4. **Verify and report**:
   - Confirm the script exited `0` and printed `Status: running` with a valid PID.
   - Report the PID, active flags, exact end time (with timezone/date if tomorrow), and remaining duration to the user.

## Safety & Behavior Notes

- **Detached execution**: The script launches `/usr/bin/caffeinate` in a new session (`setsid`) with stdio redirected to `/dev/null` so the shell tool returns immediately and the process keeps running after the agent finishes.
- **Safe replacement**: Starting a new managed caffeinate replaces any previously managed instance tracked in `~/.cache/awake/state.json` (pass `--keep-existing` to keep it).
- **Never blindly `pkill caffeinate`**: Other apps (such as T3 Code, builds, or installers) run their own `caffeinate -w <pid>` processes. `stop` only terminates the agent-managed PID after verifying both its process name and start timestamp. Only pass `stop --all` when the user explicitly asks to terminate unmanaged `caffeinate` processes too.
- **macOS only**: This skill relies on `/usr/bin/caffeinate`, `/usr/bin/pmset`, and macOS `DisplayServices` (for built-in/Apple display brightness control).
