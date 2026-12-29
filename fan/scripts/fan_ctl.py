#!/usr/bin/env python3
"""Read and control macOS fan speeds for both fans (or individual fans) via AppleSMC."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
SMC_SRC = SCRIPT_DIR / "smc_fan.c"
SMC_BIN = Path(os.environ.get("FAN_SMC_BIN", str(SCRIPT_DIR / "smc_fan")))
EXIT_PERM_DENIED = 13


def ensure_macos() -> None:
    if platform.system() != "Darwin":
        raise SystemExit("Error: AppleSMC fan control is only available on macOS.")


def ensure_smc_binary() -> Path:
    ensure_macos()
    if SMC_BIN.exists() and os.access(SMC_BIN, os.X_OK):
        # Rebuild automatically only if using the bundled path and source is newer
        if SMC_BIN == SCRIPT_DIR / "smc_fan" and SMC_SRC.exists():
            if SMC_SRC.stat().st_mtime > SMC_BIN.stat().st_mtime:
                _compile_smc_binary(SMC_BIN)
        return SMC_BIN

    if not SMC_SRC.exists():
        raise SystemExit(f"Error: missing helper source {SMC_SRC}.")
    _compile_smc_binary(SMC_BIN)
    return SMC_BIN


def _compile_smc_binary(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    proc = subprocess.run(
        [
            "/usr/bin/clang",
            "-O2",
            "-Wall",
            "-Wextra",
            "-framework",
            "IOKit",
            "-framework",
            "CoreFoundation",
            str(SMC_SRC),
            "-o",
            str(tmp),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"Error compiling smc_fan helper:\n{proc.stderr.strip()}")
    tmp.chmod(0o755)
    tmp.replace(target)


def run_smc(args: list[str], require_root: bool = False) -> subprocess.CompletedProcess[str]:
    binary = ensure_smc_binary()
    cmd = [str(binary), *args]
    if require_root and os.geteuid() != 0:
        # Try passwordless sudo if configured; otherwise run directly so we report a clear error
        probe = subprocess.run(
            ["/usr/bin/sudo", "-n", str(binary), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0:
            return probe
        if "password is required" in probe.stderr.lower() or "a password is required" in probe.stderr.lower():
            raise PermissionError(
                "Writing AppleSMC fan keys requires root privileges (sudo). "
                "Re-run with sudo (e.g. `sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py ...`)."
            )
        return probe

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode == EXIT_PERM_DENIED:
        raise PermissionError(
            proc.stderr.strip()
            or "Permission denied writing AppleSMC keys. Re-run with sudo."
        )
    return proc


def read_smc_status() -> dict[str, Any]:
    proc = run_smc(["status"], require_root=False)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Failed to read AppleSMC fan status.")
    data = json.loads(proc.stdout)
    for fan in data.get("fans", []):
        mn = fan.get("min_rpm")
        mx = fan.get("max_rpm")
        ac = fan.get("actual_rpm")
        tg = fan.get("target_rpm")
        if mn is not None and mx is not None and mx > mn:
            fan["actual_percent"] = (
                round(max(0.0, min(100.0, (ac - mn) / (mx - mn) * 100.0)), 1)
                if ac is not None
                else None
            )
            fan["target_percent"] = (
                round(max(0.0, min(100.0, (tg - mn) / (mx - mn) * 100.0)), 1)
                if tg is not None
                else None
            )
        else:
            fan["actual_percent"] = None
            fan["target_percent"] = None
    return data


def detect_fan_apps() -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["/bin/ps", "-ax", "-o", "pid=,args="],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    patterns = (
        ("Macs Fan Control", "Macs Fan Control.app/Contents/MacOS/Macs Fan Control"),
        ("TG Pro", "TG Pro.app/Contents/MacOS/TG Pro"),
    )
    found: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(\d+)\s+(.*)$", line)
        if not m:
            continue
        pid = int(m.group(1))
        cmd = m.group(2)
        for name, needle in patterns:
            if needle in cmd:
                found.append({"name": name, "pid": pid})
    return found


def quit_macs_fan_control() -> bool:
    apps = [a for a in detect_fan_apps() if a["name"] == "Macs Fan Control"]
    if not apps:
        return False
    subprocess.run(
        ["/usr/bin/osascript", "-e", 'tell application "Macs Fan Control" to quit'],
        capture_output=True,
        text=True,
        check=False,
    )
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if not [a for a in detect_fan_apps() if a["name"] == "Macs Fan Control"]:
            return True
        time.sleep(0.1)
    return True


def parse_fan_selector(selector: str, fan_count: int) -> list[int]:
    raw = selector.strip().lower()
    if raw in ("all", "both", "*"):
        return list(range(fan_count))
    if raw in ("left", "l", "0", "fan0", "fan-0"):
        if fan_count < 1:
            raise ValueError("No fans detected.")
        return [0]
    if raw in ("right", "r", "1", "fan1", "fan-1"):
        if fan_count < 2:
            raise ValueError(f"Fan 1 (right) does not exist (detected {fan_count} fan(s)).")
        return [1]

    indices: list[int] = []
    for part in re.split(r"[,+\s]+", raw):
        if not part:
            continue
        part = re.sub(r"^fan[-_]?", "", part)
        if not part.isdigit():
            raise ValueError(
                f"Invalid fan selector {selector!r}. Use 'all', 'both', 'left'/'0', 'right'/'1', or comma-separated indices."
            )
        idx = int(part)
        if not (0 <= idx < fan_count):
            raise ValueError(f"Fan index {idx} out of range (0..{fan_count - 1}).")
        if idx not in indices:
            indices.append(idx)
    if not indices:
        raise ValueError(f"Invalid fan selector {selector!r}.")
    return indices


def parse_speed_spec(
    spec: str, min_rpm: float, max_rpm: float, allow_zero: bool = False
) -> tuple[str, float | None, bool]:
    """Return (mode, target_rpm_or_None, was_clamped)."""
    raw = spec.strip().lower()
    if not raw:
        raise ValueError("Speed cannot be empty.")
    if raw in ("auto", "default", "system", "reset"):
        return ("auto", None, False)
    if raw in ("min", "minimum", "quiet", "low"):
        return ("manual", round(min_rpm, 1), False)
    if raw in ("mid", "medium", "half"):
        return ("manual", round(min_rpm + 0.5 * (max_rpm - min_rpm), 1), False)
    if raw in ("max", "maximum", "full", "blast", "fullblast", "full-blast"):
        return ("manual", round(max_rpm, 1), False)

    if raw.endswith("%"):
        num_str = raw[:-1].strip()
        try:
            pct = float(num_str)
        except ValueError as exc:
            raise ValueError(f"Invalid percentage {spec!r}.") from exc
        if not (0.0 <= pct <= 100.0):
            raise ValueError(f"Percentage must be 0%–100%, got {spec!r}.")
        rpm = min_rpm + (pct / 100.0) * (max_rpm - min_rpm)
        return ("manual", round(rpm, 1), False)

    rpm_str = re.sub(r"\s*rpm$", "", raw).strip()
    try:
        rpm = float(rpm_str)
    except ValueError as exc:
        raise ValueError(
            f"Could not parse fan speed {spec!r}. Examples: '4000', '4000rpm', '50%', 'min', 'mid', 'max', 'auto'."
        ) from exc

    if rpm < 0:
        raise ValueError(f"RPM cannot be negative: {spec!r}.")
    if rpm == 0 and allow_zero:
        return ("manual", 0.0, False)

    clamped = False
    if rpm < min_rpm:
        rpm = min_rpm
        clamped = True
    elif rpm > max_rpm:
        rpm = max_rpm
        clamped = True
    return ("manual", round(rpm, 1), clamped)


def _write_key(kind: str, key: str, value: str, dry_run: bool, plan: list[str]) -> None:
    plan.append(f"{kind} {key} {value}")
    if dry_run:
        return
    proc = run_smc([kind, key, value], require_root=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"Failed to execute {kind} {key} {value}")


def apply_fan_targets(
    targets: dict[int, tuple[str, float | None, bool]],
    status_before: dict[str, Any],
    dry_run: bool = False,
) -> list[str]:
    plan: list[str] = []
    fans_by_idx = {int(f["index"]): f for f in status_before["fans"]}
    any_manual = any(mode == "manual" for mode, _, _ in targets.values())
    ftst_supported = bool(status_before.get("ftst_supported"))
    fs_supported = bool(status_before.get("fs_mask_supported"))
    ftst_was_zero = ftst_supported and (status_before.get("ftst") == 0)

    # Unlock Apple Silicon thermalmonitord if entering manual mode
    if any_manual and ftst_supported and status_before.get("ftst") != 1:
        _write_key("write-u8", "Ftst", "1", dry_run, plan)
        if not dry_run:
            # On Apple Silicon (M1–M4), thermalmonitord holds F{i}Md=3 until it observes
            # Ftst=1 (typically 2–5s) and drops F{i}Md to 0. Wait for handoff before writing.
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                cur = read_smc_status()
                if all(f.get("mode_raw") != 3 for f in cur["fans"]):
                    break
                time.sleep(0.25)

    def write_all_targets(record_plan: bool) -> None:
        p = plan if record_plan else []
        if fs_supported and not any(f.get("mode_supported") for f in fans_by_idx.values()):
            # Legacy Intel FS! bitmask
            mask = int(status_before.get("fs_mask") or 0)
            for idx, (mode, _, _) in sorted(targets.items()):
                if mode == "manual":
                    mask |= 1 << idx
                else:
                    mask &= ~(1 << idx)
            _write_key("write-u16", "FS! ", str(mask), dry_run, p)
            for idx, (mode, rpm, _) in sorted(targets.items()):
                if mode == "manual" and rpm is not None:
                    _write_key("write-float", f"F{idx}Tg", f"{rpm:.1f}", dry_run, p)
            return

        for idx, (mode, rpm, _) in sorted(targets.items()):
            if mode == "manual":
                _write_key("write-u8", f"F{idx}Md", "1", dry_run, p)
                if rpm is not None:
                    _write_key("write-float", f"F{idx}Tg", f"{rpm:.1f}", dry_run, p)
            else:
                _write_key("write-u8", f"F{idx}Md", "0", dry_run, p)

    if dry_run:
        write_all_targets(record_plan=True)
        # Predict whether all fans will be auto
        final_modes = {
            int(f["index"]): f["mode"] for f in status_before["fans"]
        }
        for idx, (mode, _, _) in targets.items():
            final_modes[idx] = mode
        if ftst_supported and all(m == "auto" for m in final_modes.values()):
            _write_key("write-u8", "Ftst", "0", dry_run=True, plan=plan)
        return plan

    # Retry briefly in case thermalmonitord finishes releasing right as we write.
    attempts = 10 if (any_manual and ftst_was_zero) else 3
    last_err: Exception | None = None
    for attempt in range(attempts):
        try:
            write_all_targets(record_plan=(attempt == 0))
            last_err = None
            after_check = read_smc_status()
            after_map = {int(f["index"]): f for f in after_check["fans"]}
            all_stuck = True
            for idx, (mode, rpm, _) in targets.items():
                f = after_map[idx]
                if f["mode"] != mode:
                    all_stuck = False
                    break
                if mode == "manual" and rpm is not None and f.get("target_rpm") is not None:
                    if abs(float(f["target_rpm"]) - rpm) > 25.0:
                        all_stuck = False
                        break
            if all_stuck:
                break
        except PermissionError:
            raise
        except RuntimeError as exc:
            last_err = exc
        time.sleep(0.5)

    if last_err is not None:
        raise last_err

    # If all fans are now in auto mode, release Ftst back to 0 so macOS thermalmonitord fully resumes
    if ftst_supported:
        after_check = read_smc_status()
        if all(f["mode"] == "auto" for f in after_check["fans"]) and after_check.get("ftst") != 0:
            _write_key("write-u8", "Ftst", "0", dry_run=False, plan=plan)

    return plan


def print_status_human(data: dict[str, Any], apps: list[dict[str, Any]]) -> None:
    ftst = data.get("ftst")
    ftst_str = f"Ftst={ftst}" if data.get("ftst_supported") else "Ftst=n/a"
    print(f"Fans detected: {data['fan_count']} ({ftst_str})")
    for fan in data["fans"]:
        ac = fan["actual_rpm"]
        tg = fan["target_rpm"]
        mn = fan["min_rpm"]
        mx = fan["max_rpm"]
        ac_pct = fan.get("actual_percent")
        tg_pct = fan.get("target_percent")
        ac_s = f"{ac:.0f} RPM" + (f" ({ac_pct:.0f}%)" if ac_pct is not None else "") if ac is not None else "n/a"
        tg_s = f"{tg:.0f} RPM" + (f" ({tg_pct:.0f}%)" if tg_pct is not None else "") if tg is not None else "n/a"
        rng_s = f"{mn:.0f}–{mx:.0f} RPM" if (mn is not None and mx is not None) else "n/a"
        print(
            f"  Fan {fan['index']} ({fan['label']}): mode={fan['mode']}, "
            f"actual={ac_s}, target={tg_s}, range={rng_s}"
        )
    if apps:
        names = ", ".join(f"{a['name']} (PID {a['pid']})" for a in apps)
        print(f"Note: Running fan control app(s): {names} — may override manual SMC settings.")


def cmd_status(args: argparse.Namespace) -> int:
    data = read_smc_status()
    apps = detect_fan_apps()
    payload = {**data, "running_fan_apps": apps}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print_status_human(data, apps)
    return 0


def _execute_targets(
    targets_specs: dict[int, str],
    allow_zero: bool,
    dry_run: bool,
    quit_mfc: bool,
    as_json: bool,
) -> int:
    status_before = read_smc_status()
    fans_by_idx = {int(f["index"]): f for f in status_before["fans"]}

    parsed: dict[int, tuple[str, float | None, bool]] = {}
    clamped_notes: list[str] = []
    for idx, spec in sorted(targets_specs.items()):
        if idx not in fans_by_idx:
            raise ValueError(f"Fan {idx} not found (detected {status_before['fan_count']} fan(s)).")
        fan = fans_by_idx[idx]
        mn = float(fan["min_rpm"])
        mx = float(fan["max_rpm"])
        mode, rpm, clamped = parse_speed_spec(spec, mn, mx, allow_zero=allow_zero)
        parsed[idx] = (mode, rpm, clamped)
        if clamped and rpm is not None:
            clamped_notes.append(
                f"Fan {idx} ({fan['label']}) clamped from {spec!r} to hardware range [{mn:.0f}, {mx:.0f}] -> {rpm:.0f} RPM"
            )

    quit_done = False
    if quit_mfc and not dry_run:
        quit_done = quit_macs_fan_control()

    plan = apply_fan_targets(parsed, status_before, dry_run=dry_run)
    status_after = status_before if dry_run else read_smc_status()
    apps = detect_fan_apps()

    payload = {
        "dry_run": dry_run,
        "quit_macs_fan_control": quit_done,
        "smc_writes": plan,
        "clamped": clamped_notes,
        "requested": {
            str(idx): {"mode": mode, "target_rpm": rpm}
            for idx, (mode, rpm, _) in sorted(parsed.items())
        },
        "status": status_after,
        "running_fan_apps": apps,
    }

    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        if dry_run:
            print("Dry run — planned SMC writes:")
            for step in plan:
                print(f"  - {step}")
        else:
            if quit_done:
                print("Quit Macs Fan Control before applying SMC targets.")
            print("Updated fan targets:")
            for idx, (mode, rpm, _) in sorted(parsed.items()):
                label = fans_by_idx[idx]["label"]
                if mode == "auto":
                    print(f"  Fan {idx} ({label}) -> auto")
                else:
                    print(f"  Fan {idx} ({label}) -> manual {rpm:.0f} RPM")
        for note in clamped_notes:
            print(f"Note: {note}")
        if not dry_run:
            print_status_human(status_after, apps)
    return 0


def cmd_set(args: argparse.Namespace) -> int:
    status_before = read_smc_status()
    fan_count = int(status_before["fan_count"])

    targets_specs: dict[int, str] = {}
    per_fan_left = args.left if args.left is not None else args.fan0
    per_fan_right = args.right if args.right is not None else args.fan1

    if args.speed is not None and (per_fan_left is not None or per_fan_right is not None):
        raise ValueError("Use either a positional speed (with optional --fan) OR --left/--right (--fan0/--fan1), not both.")

    if per_fan_left is not None or per_fan_right is not None:
        if per_fan_left is not None:
            targets_specs[0] = per_fan_left
        if per_fan_right is not None:
            if fan_count < 2:
                raise ValueError(f"Right fan (Fan 1) not present (detected {fan_count} fan(s)).")
            targets_specs[1] = per_fan_right
    elif args.speed is not None:
        indices = parse_fan_selector(args.fan, fan_count)
        for idx in indices:
            targets_specs[idx] = args.speed
    else:
        raise ValueError("Provide a speed (e.g. '4000', '50%', 'max', 'auto') or --left/--right.")

    return _execute_targets(
        targets_specs=targets_specs,
        allow_zero=args.allow_zero,
        dry_run=args.dry_run,
        quit_mfc=args.quit_mfc,
        as_json=args.json,
    )


def cmd_preset(preset: str) -> Any:
    def _handler(args: argparse.Namespace) -> int:
        status_before = read_smc_status()
        indices = parse_fan_selector(args.fan, int(status_before["fan_count"]))
        return _execute_targets(
            targets_specs={idx: preset for idx in indices},
            allow_zero=False,
            dry_run=args.dry_run,
            quit_mfc=args.quit_mfc,
            as_json=args.json,
        )

    return _handler


GUIDE_TEXT = """Fan (macOS AppleSMC) Skill — Quick Guide
========================================

Commands:
  status            Show RPM, target RPM, min/max range, mode & Ftst for all fans (no sudo needed)
  set <speed>       Set fan speed for BOTH fans (default) or selected fan(s) (requires sudo)
  auto              Restore automatic macOS fan control for both fans (or --fan) (requires sudo)
  max               Set both fans (or --fan) to 100% / max RPM (requires sudo)
  min               Set both fans (or --fan) to 0% / min RPM (requires sudo)
  help              Show this guide (alias: guide)

Speed formats (for `set`):
  <rpm>             Exact RPM, clamped to hardware [min, max] (e.g. 3500, 4500rpm)
  <pct>%            Percentage of [min, max] RPM range (e.g. 0%, 50%, 100%)
  presets           min | mid | max | auto

Fan selection (for `set`, `auto`, `max`, `min`):
  --fan all|both    (default) Apply to all fans (Fan 0 + Fan 1)
  --fan 0|left      Left fan (Fan 0) only
  --fan 1|right     Right fan (Fan 1) only
  --left / --right  (set) Set different speeds for Fan 0 and Fan 1 at once (aliases: --fan0, --fan1)

Other options:
  --dry-run         Preview exact AppleSMC writes without changing hardware (no sudo needed)
  --quit-mfc        Quit Macs Fan Control.app before writing SMC so it won't override targets
  --allow-zero      (set) Allow setting 0 RPM instead of clamping to hardware min RPM
  --json            Output machine-readable JSON

CLI examples:
  python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py status
  sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50%
  sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 4000
  sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set --left 3500 --right 4500
  sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py max
  sudo python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py auto
  python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py set 50% --dry-run
  python3 ~/.gemini/config/skills/fan/scripts/fan_ctl.py guide

Agent / natural-language examples:
  - "$fan status"
  - "$fan set 50%"
  - "$fan set 4500 rpm"
  - "$fan set left 3500 right 4500"
  - "$fan max" / "$fan min" / "$fan auto"
  - "$fan guide"
"""


def cmd_help(args: argparse.Namespace) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "commands": ["status", "set", "auto", "max", "min", "help", "guide"],
                    "guide": GUIDE_TEXT.strip(),
                },
                indent=2,
            )
        )
    else:
        print(GUIDE_TEXT.rstrip())
    return 0


def _add_common_write_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--fan",
        default="all",
        help="Which fan(s): all/both (default), 0/left, 1/right, or comma list.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned AppleSMC writes without executing them.",
    )
    p.add_argument(
        "--quit-mfc",
        action="store_true",
        help="Quit Macs Fan Control.app before writing SMC keys.",
    )
    p.add_argument("--json", action="store_true", help="Output JSON.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read and control macOS fan speeds via AppleSMC."
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_status = sub.add_parser("status", help="Show current fan speeds and modes (no sudo needed).")
    p_status.add_argument("--json", action="store_true", help="Output JSON.")
    p_status.set_defaults(func=cmd_status)

    p_set = sub.add_parser("set", help="Set fan speed for both fans or specific fan(s).")
    p_set.add_argument(
        "speed",
        nargs="?",
        help="Target speed: RPM (e.g. 4000), percentage (e.g. 50%%), or preset (min, mid, max, auto).",
    )
    p_set.add_argument("--left", help="Target speed for Fan 0 (left).")
    p_set.add_argument("--right", help="Target speed for Fan 1 (right).")
    p_set.add_argument("--fan0", help="Alias for --left (Fan 0).")
    p_set.add_argument("--fan1", help="Alias for --right (Fan 1).")
    p_set.add_argument(
        "--allow-zero",
        action="store_true",
        help="Allow setting 0 RPM instead of clamping to hardware min RPM.",
    )
    _add_common_write_flags(p_set)
    p_set.set_defaults(func=cmd_set)

    for name, help_text in (
        ("auto", "Restore automatic macOS fan control."),
        ("max", "Set fan(s) to 100%% (max RPM)."),
        ("min", "Set fan(s) to 0%% (min RPM)."),
    ):
        p = sub.add_parser(name, help=help_text)
        _add_common_write_flags(p)
        p.set_defaults(func=cmd_preset(name))

    p_help = sub.add_parser(
        "help",
        aliases=["guide"],
        help="Show quick usage guide.",
    )
    p_help.add_argument("--json", action="store_true", help="Output JSON.")
    p_help.set_defaults(func=cmd_help)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except PermissionError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_PERM_DENIED
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
