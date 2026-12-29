#!/usr/bin/env python3
"""Manage a detached macOS caffeinate process for a duration, until a time, or indefinitely."""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

CAFFEINATE_BIN = "/usr/bin/caffeinate"
STATE_DIR = Path(os.environ.get("AWAKE_STATE_DIR", str(Path.home() / ".cache" / "awake")))
STATE_FILE = STATE_DIR / "state.json"
BRIGHTNESS_FILE = STATE_DIR / "brightness.json"

MODE_FLAGS = {
    "all": "-dims",
    "system": "-ims",
    "display": "-di",
}

DURATION_UNIT_SECONDS = {
    "s": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hour": 3600,
    "hours": 3600,
    "d": 86400,
    "day": 86400,
    "days": 86400,
}


def ensure_macos() -> None:
    if platform.system() != "Darwin" or not Path(CAFFEINATE_BIN).exists():
        raise SystemExit(f"Error: {CAFFEINATE_BIN} is only available on macOS.")


_DISPLAY_SERVICES: tuple[Any, Any] | None = None


def _load_display_services() -> tuple[Any, Any]:
    global _DISPLAY_SERVICES
    if _DISPLAY_SERVICES is not None:
        return _DISPLAY_SERVICES
    ds = ctypes.CDLL(
        "/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices"
    )
    cg = ctypes.CDLL(
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
    )
    cg.CGMainDisplayID.restype = ctypes.c_uint32
    ds.DisplayServicesGetBrightness.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_float),
    ]
    ds.DisplayServicesGetBrightness.restype = ctypes.c_int
    ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    ds.DisplayServicesSetBrightness.restype = ctypes.c_int
    _DISPLAY_SERVICES = (ds, cg)
    return _DISPLAY_SERVICES


def get_display_brightness() -> float | None:
    try:
        ds, cg = _load_display_services()
        display_id = cg.CGMainDisplayID()
        val = ctypes.c_float()
        rc = ds.DisplayServicesGetBrightness(display_id, ctypes.byref(val))
        if rc != 0:
            return None
        return round(float(val.value), 4)
    except OSError:
        return None


def set_display_brightness(level: float) -> float:
    if not (0.0 <= level <= 1.0):
        raise ValueError(f"Brightness level {level!r} must be between 0.0 and 1.0.")
    try:
        ds, cg = _load_display_services()
    except OSError as exc:
        raise RuntimeError(f"macOS DisplayServices framework unavailable: {exc}") from exc
    display_id = cg.CGMainDisplayID()
    rc = ds.DisplayServicesSetBrightness(display_id, ctypes.c_float(level))
    if rc != 0:
        raise RuntimeError(
            f"DisplayServicesSetBrightness failed for display {display_id} (rc={rc}). "
            "Built-in/Apple displays are supported; external DDC monitors may not respond."
        )
    actual = get_display_brightness()
    return actual if actual is not None else round(level, 4)


def parse_brightness(spec: str) -> float:
    raw = spec.strip()
    if not raw:
        raise ValueError("Brightness cannot be empty.")
    if raw.endswith("%"):
        num_str = raw[:-1].strip()
        try:
            pct = float(num_str)
        except ValueError as exc:
            raise ValueError(f"Invalid brightness percentage {spec!r}.") from exc
        if not (0.0 <= pct <= 100.0):
            raise ValueError(f"Brightness percentage must be 0%–100%, got {spec!r}.")
        return pct / 100.0

    try:
        val = float(raw)
    except ValueError as exc:
        raise ValueError(
            f"Could not parse brightness {spec!r}. Examples: '25%', '25', '0.25', '100%'."
        ) from exc

    if "." in raw and 0.0 <= val <= 1.0:
        return val
    if 0.0 <= val <= 100.0:
        return val / 100.0
    raise ValueError(
        f"Brightness {spec!r} out of range. Use 0%–100% (e.g. '25%', '25') or 0.0–1.0 (e.g. '0.25')."
    )


def format_brightness(level: float) -> str:
    return f"{level * 100:.1f}%"


def load_saved_brightness() -> dict[str, Any] | None:
    if not BRIGHTNESS_FILE.exists():
        return None
    try:
        return json.loads(BRIGHTNESS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_previous_brightness(level: float, source: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = BRIGHTNESS_FILE.with_suffix(".json.tmp")
    tmp_file.write_text(
        json.dumps(
            {
                "previous_brightness": round(level, 4),
                "saved_at": local_now().isoformat(timespec="seconds"),
                "source": source,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    tmp_file.replace(BRIGHTNESS_FILE)


def clear_saved_brightness() -> None:
    try:
        BRIGHTNESS_FILE.unlink()
    except FileNotFoundError:
        pass


def local_now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def parse_duration(spec: str) -> int:
    raw = spec.strip().lower()
    if not raw:
        raise ValueError("Duration cannot be empty.")

    # Plain number -> interpret as minutes if explicitly invalid? No, require unit or treat bare integer as seconds?
    # Better: reject bare numbers unless formatted cleanly, or support HH:MM:SS.
    hms_match = re.fullmatch(r"(\d+):(\d{1,2})(?::(\d{1,2}))?", raw)
    if hms_match:
        h = int(hms_match.group(1))
        m = int(hms_match.group(2))
        s = int(hms_match.group(3) or 0)
        total = h * 3600 + m * 60 + s
        if total <= 0:
            raise ValueError("Duration must be greater than 0 seconds.")
        return total

    # Strip connectors like "and", ",", "+"
    cleaned = re.sub(r"\band\b|[,+]", " ", raw)
    token_pattern = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)")
    pos = 0
    total_seconds = 0.0
    matched_any = False

    for match in token_pattern.finditer(cleaned):
        gap = cleaned[pos : match.start()].strip()
        if gap:
            raise ValueError(f"Unrecognized duration fragment: {gap!r} in {spec!r}")
        value = float(match.group(1))
        unit = match.group(2)
        if unit not in DURATION_UNIT_SECONDS:
            raise ValueError(f"Unsupported duration unit: {unit!r} in {spec!r}")
        total_seconds += value * DURATION_UNIT_SECONDS[unit]
        pos = match.end()
        matched_any = True

    trailing = cleaned[pos:].strip()
    if not matched_any or trailing:
        raise ValueError(
            f"Could not parse duration {spec!r}. Examples: '30m', '2h', '1h30m', '90 minutes', '1.5h', '45s'."
        )

    seconds = int(math.ceil(total_seconds))
    if seconds <= 0:
        raise ValueError("Duration must be greater than 0 seconds.")
    return seconds


def parse_until(spec: str, now: dt.datetime) -> dt.datetime:
    raw = spec.strip()
    if not raw:
        raise ValueError("Target time cannot be empty.")

    lower = re.sub(r"\s+", " ", raw.lower())
    tz = now.tzinfo

    # Optional leading "today" / "tomorrow"
    day_offset: int | None = None
    if lower.startswith("today "):
        day_offset = 0
        lower = lower[len("today ") :].strip()
    elif lower.startswith("tomorrow "):
        day_offset = 1
        lower = lower[len("tomorrow ") :].strip()

    # Full ISO-like date + time (YYYY-MM-DD[T ]HH:MM[:SS][ am/pm])
    iso_match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})[t ](\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?",
        lower,
    )
    if iso_match:
        date_part = dt.date.fromisoformat(iso_match.group(1))
        hour = int(iso_match.group(2))
        minute = int(iso_match.group(3) or 0)
        second = int(iso_match.group(4) or 0)
        ampm = iso_match.group(5)
        hour = _normalize_hour(hour, ampm, spec)
        target = dt.datetime(
            date_part.year, date_part.month, date_part.day, hour, minute, second, tzinfo=tz
        )
        if target <= now:
            raise ValueError(
                f"Target timestamp {target.isoformat(timespec='seconds')} is in the past."
            )
        return target

    # Time of day: HH[:MM[:SS]] [am|pm]
    time_match = re.fullmatch(
        r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?",
        lower,
    )
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        second = int(time_match.group(3) or 0)
        ampm = time_match.group(4)
        if time_match.group(2) is None and ampm is None:
            raise ValueError(
                f"Ambiguous time {spec!r}. Use HH:MM (e.g. '11:30') or include am/pm (e.g. '5pm')."
            )
        hour = _normalize_hour(hour, ampm, spec)
        if not (0 <= minute <= 59 and 0 <= second <= 59):
            raise ValueError(f"Invalid minute/second in time {spec!r}.")

        base_date = now.date() + dt.timedelta(days=day_offset or 0)
        target = dt.datetime(
            base_date.year, base_date.month, base_date.day, hour, minute, second, tzinfo=tz
        )
        if day_offset is None and target <= now:
            target += dt.timedelta(days=1)
        elif target <= now:
            raise ValueError(
                f"Target time {target.isoformat(timespec='seconds')} is already in the past."
            )
        return target

    raise ValueError(
        f"Could not parse target time {spec!r}. Examples: '11:30', '23:15', '5pm', '5:30pm', 'tomorrow 09:00', '2026-12-29 18:00'."
    )


def _normalize_hour(hour: int, ampm: str | None, spec: str) -> int:
    if ampm is not None:
        if not (1 <= hour <= 12):
            raise ValueError(f"Invalid 12-hour value {hour} in {spec!r}.")
        if ampm == "am":
            return 0 if hour == 12 else hour
        return 12 if hour == 12 else hour + 12
    if not (0 <= hour <= 23):
        raise ValueError(f"Invalid 24-hour value {hour} in {spec!r}.")
    return hour


def validate_flags(flags: str) -> str:
    cleaned = flags.strip()
    if not cleaned:
        raise ValueError("Flags cannot be empty.")
    if not cleaned.startswith("-"):
        cleaned = "-" + cleaned
    letters = cleaned[1:]
    allowed = set("dimsu")
    if not letters or any(ch not in allowed for ch in letters):
        raise ValueError(
            f"Invalid caffeinate flags {flags!r}. Allowed assertion flags: -d, -i, -m, -s, -u."
        )
    # Deduplicate preserving order
    deduped = "".join(dict.fromkeys(letters))
    return "-" + deduped


def get_process_info(pid: int) -> dict[str, str] | None:
    try:
        proc = subprocess.run(
            ["/bin/ps", "-p", str(pid), "-o", "comm=,lstart=,args="],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    line = proc.stdout.strip()
    if not line:
        return None

    # Fetch comm and lstart separately for reliable parsing
    comm_proc = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "comm="],
        capture_output=True,
        text=True,
        check=False,
    )
    lstart_proc = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "lstart="],
        capture_output=True,
        text=True,
        check=False,
    )
    args_proc = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "args="],
        capture_output=True,
        text=True,
        check=False,
    )
    comm = comm_proc.stdout.strip()
    lstart = lstart_proc.stdout.strip()
    args = args_proc.stdout.strip()
    if not comm:
        return None
    return {"comm": comm, "lstart": lstart, "args": args}


def is_pid_matching(pid: int, expected_comm_names: set[str], expected_lstart: str | None) -> bool:
    info = get_process_info(pid)
    if not info:
        return False
    if Path(info["comm"]).name not in expected_comm_names:
        return False
    if expected_lstart and info["lstart"] and info["lstart"] != expected_lstart:
        return False
    return True


def is_managed_process_alive(state: dict[str, Any] | None) -> bool:
    if not state or "pid" not in state:
        return False
    return is_pid_matching(int(state["pid"]), {"caffeinate"}, state.get("lstart"))


def stop_restore_watcher(state: dict[str, Any] | None) -> None:
    if not state or not state.get("restore_watcher_pid"):
        return
    watcher_pid = int(state["restore_watcher_pid"])
    watcher_lstart = state.get("restore_watcher_lstart")
    info = get_process_info(watcher_pid)
    if not info:
        return
    if watcher_lstart and info["lstart"] and info["lstart"] != watcher_lstart:
        return
    if "_restore-after" not in info.get("args", ""):
        return
    try:
        os.kill(watcher_pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def spawn_restore_watcher(
    caffeinate_pid: int, caffeinate_lstart: str, target_brightness: float
) -> tuple[int, str] | None:
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "_restore-after",
        "--pid",
        str(caffeinate_pid),
        "--lstart",
        caffeinate_lstart,
        "--brightness",
        f"{target_brightness:.4f}",
    ]
    env = os.environ.copy()
    env["AWAKE_STATE_DIR"] = str(STATE_DIR)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
        env=env,
    )
    time.sleep(0.05)
    info = get_process_info(proc.pid)
    if not info:
        return None
    return proc.pid, info["lstart"]


def load_state() -> dict[str, Any] | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = STATE_FILE.with_suffix(".json.tmp")
    tmp_file.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp_file.replace(STATE_FILE)


def clear_state() -> None:
    try:
        STATE_FILE.unlink()
    except FileNotFoundError:
        pass


def stop_managed_instance() -> dict[str, Any]:
    state = load_state()
    if not state:
        return {"stopped": False, "reason": "no_managed_instance", "state": None}

    stop_restore_watcher(state)
    pid = int(state["pid"])
    if not is_managed_process_alive(state):
        clear_state()
        return {"stopped": False, "pid": pid, "reason": "already_exited", "state": state}

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        clear_state()
        return {"stopped": False, "pid": pid, "reason": "already_exited", "state": state}

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if not is_managed_process_alive(state):
            break
        time.sleep(0.05)

    if is_managed_process_alive(state):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    clear_state()
    return {"stopped": True, "pid": pid, "state": state}


def list_all_caffeinate_processes(exclude_pid: int | None = None) -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["/bin/ps", "-ax", "-o", "pid=,ppid=,args="],
        capture_output=True,
        text=True,
        check=False,
    )
    results: list[dict[str, Any]] = []
    if proc.returncode != 0:
        return results
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(\d+)\s+(\d+)\s+(.*)$", line)
        if not match:
            continue
        pid = int(match.group(1))
        ppid = int(match.group(2))
        cmd = match.group(3).strip()
        first_token = cmd.split()[0] if cmd else ""
        if Path(first_token).name != "caffeinate":
            continue
        if exclude_pid is not None and pid == exclude_pid:
            continue
        results.append({"pid": pid, "ppid": ppid, "command": cmd})
    return results


def get_pmset_assertions_for_pid(pid: int) -> list[str]:
    proc = subprocess.run(
        ["/usr/bin/pmset", "-g", "assertions"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    needle = f"pid {pid}("
    return [line.strip() for line in proc.stdout.splitlines() if needle in line]


def cmd_start(args: argparse.Namespace) -> int:
    ensure_macos()
    now = local_now()

    duration_seconds: int | None = None
    ends_at: dt.datetime | None = None
    trigger_spec: str

    if args.indefinite:
        trigger_spec = "indefinite"
    elif args.for_duration is not None:
        duration_seconds = parse_duration(args.for_duration)
        ends_at = now + dt.timedelta(seconds=duration_seconds)
        trigger_spec = f"for:{args.for_duration}"
    elif args.until is not None:
        ends_at = parse_until(args.until, now)
        duration_seconds = max(1, int(math.ceil((ends_at - now).total_seconds())))
        trigger_spec = f"until:{args.until}"
    else:
        raise ValueError("Specify one of --for, --until, or --indefinite.")

    if args.flags:
        flags = validate_flags(args.flags)
    elif args.mode == "all" and duration_seconds is not None:
        flags = "-dimsu"
    else:
        flags = MODE_FLAGS[args.mode]
    if "u" in flags and duration_seconds is None:
        raise ValueError(
            "Flag -u requires a timeout (--for or --until); without -t, macOS drops -u after 5 seconds."
        )

    target_brightness: float | None = None
    if args.brightness is not None:
        target_brightness = parse_brightness(args.brightness)
    if args.restore_brightness and target_brightness is None:
        raise ValueError("--restore-brightness requires --brightness <level>.")

    existing = load_state()
    replaced: dict[str, Any] | None = None
    inherited_prev_brightness: float | None = None
    if not args.keep_existing:
        if existing and is_managed_process_alive(existing):
            if existing.get("previous_brightness") is not None:
                inherited_prev_brightness = float(existing["previous_brightness"])
            replaced = stop_managed_instance()
            replaced.pop("state", None)

    previous_brightness: float | None = None
    applied_brightness: float | None = None
    if target_brightness is not None:
        current_brightness = get_display_brightness()
        if inherited_prev_brightness is not None:
            previous_brightness = inherited_prev_brightness
        elif current_brightness is not None:
            previous_brightness = current_brightness
        if previous_brightness is not None:
            save_previous_brightness(previous_brightness, source="start")
        applied_brightness = set_display_brightness(target_brightness)

    cmd = [CAFFEINATE_BIN, flags]
    if duration_seconds is not None:
        cmd.extend(["-t", str(duration_seconds)])

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )

    time.sleep(0.15)
    if proc.poll() is not None:
        raise SystemExit(
            f"Error: caffeinate exited immediately with code {proc.returncode}."
        )

    info = get_process_info(proc.pid)
    if not info or Path(info["comm"]).name != "caffeinate":
        raise SystemExit(f"Error: launched PID {proc.pid} is not running as caffeinate.")

    watcher_pid: int | None = None
    watcher_lstart: str | None = None
    if (
        args.restore_brightness
        and previous_brightness is not None
        and duration_seconds is not None
    ):
        watcher = spawn_restore_watcher(proc.pid, info["lstart"], previous_brightness)
        if watcher is not None:
            watcher_pid, watcher_lstart = watcher

    state: dict[str, Any] = {
        "pid": proc.pid,
        "lstart": info["lstart"],
        "flags": flags,
        "mode": args.mode if not args.flags else "custom",
        "trigger": trigger_spec,
        "command": " ".join(cmd),
        "started_at": now.isoformat(timespec="seconds"),
        "ends_at": ends_at.isoformat(timespec="seconds") if ends_at else None,
        "duration_seconds": duration_seconds,
        "brightness": applied_brightness,
        "previous_brightness": previous_brightness,
        "restore_brightness": bool(args.restore_brightness),
        "restore_watcher_pid": watcher_pid,
        "restore_watcher_lstart": watcher_lstart,
    }
    save_state(state)

    assertions = get_pmset_assertions_for_pid(proc.pid)
    payload = {
        "status": "running",
        **state,
        "remaining_seconds": duration_seconds,
        "replaced_previous": replaced,
        "pmset_assertions": assertions,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print("Status: running")
        print(f"PID: {proc.pid}")
        print(f"Command: {' '.join(cmd)}")
        print(f"Started: {state['started_at']}")
        if ends_at is not None and duration_seconds is not None:
            print(f"Ends: {state['ends_at']}")
            print(f"Duration: {format_duration(duration_seconds)} ({duration_seconds}s)")
        else:
            print("Ends: indefinite (stop manually)")
        if applied_brightness is not None:
            prev_note = (
                f" (was {format_brightness(previous_brightness)})"
                if previous_brightness is not None
                else ""
            )
            restore_note = " [auto-restore enabled]" if args.restore_brightness else ""
            print(
                f"Display brightness: {format_brightness(applied_brightness)}{prev_note}{restore_note}"
            )
        if replaced and replaced.get("stopped"):
            print(f"Replaced previous managed PID: {replaced['pid']}")
        if assertions:
            print(f"Active assertions verified: {len(assertions)}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    ensure_macos()
    now = local_now()
    state = load_state()
    alive = is_managed_process_alive(state)
    managed_pid = int(state["pid"]) if (state and alive) else None

    if state and not alive:
        clear_state()
        state = None

    remaining_seconds: int | None = None
    if state and state.get("ends_at"):
        ends_at = dt.datetime.fromisoformat(state["ends_at"])
        remaining_seconds = max(0, int(math.ceil((ends_at - now).total_seconds())))

    external = list_all_caffeinate_processes(exclude_pid=managed_pid)
    assertions = get_pmset_assertions_for_pid(managed_pid) if managed_pid else []
    current_brightness = get_display_brightness()
    saved_brightness = load_saved_brightness()

    payload = {
        "managed_running": alive,
        "managed": (
            {
                **state,
                "remaining_seconds": remaining_seconds,
                "pmset_assertions": assertions,
            }
            if state
            else None
        ),
        "display_brightness": current_brightness,
        "saved_previous_brightness": (
            saved_brightness.get("previous_brightness") if saved_brightness else None
        ),
        "external_caffeinate": external,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if state:
            print("Managed caffeinate: running")
            print(f"PID: {state['pid']}")
            print(f"Command: {state['command']}")
            print(f"Started: {state['started_at']}")
            if state.get("ends_at"):
                print(f"Ends: {state['ends_at']}")
                print(
                    f"Remaining: {format_duration(remaining_seconds or 0)} ({remaining_seconds}s)"
                )
            else:
                print("Ends: indefinite")
            if assertions:
                print(f"Active assertions: {len(assertions)}")
        else:
            print("Managed caffeinate: not running")

        if current_brightness is not None:
            saved_val = (
                saved_brightness.get("previous_brightness") if saved_brightness else None
            )
            saved_note = (
                f" (saved pre-dim: {format_brightness(float(saved_val))})"
                if saved_val is not None
                else ""
            )
            print(f"Display brightness: {format_brightness(current_brightness)}{saved_note}")

        if external:
            print("Other (unmanaged) caffeinate processes:")
            for proc in external:
                print(f"  - PID {proc['pid']} (PPID {proc['ppid']}): {proc['command']}")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    ensure_macos()
    result = stop_managed_instance()
    stopped_state = result.pop("state", None)

    restored_brightness: float | None = None
    should_restore = False
    if args.restore_brightness:
        should_restore = True
    elif not args.no_restore_brightness and stopped_state and stopped_state.get("restore_brightness"):
        should_restore = True

    if should_restore:
        prev_val: float | None = None
        if stopped_state and stopped_state.get("previous_brightness") is not None:
            prev_val = float(stopped_state["previous_brightness"])
        else:
            saved = load_saved_brightness()
            if saved and saved.get("previous_brightness") is not None:
                prev_val = float(saved["previous_brightness"])
        if prev_val is not None:
            restored_brightness = set_display_brightness(prev_val)
            clear_saved_brightness()

    stopped_external: list[dict[str, Any]] = []
    failed_external: list[dict[str, Any]] = []
    if args.all:
        for proc in list_all_caffeinate_processes():
            pid = int(proc["pid"])
            try:
                os.kill(pid, signal.SIGTERM)
                stopped_external.append(proc)
            except ProcessLookupError:
                pass
            except PermissionError as exc:
                failed_external.append({**proc, "error": str(exc)})
        if stopped_external:
            deadline = time.monotonic() + 2.0
            remaining_pids = {int(p["pid"]) for p in stopped_external}
            while remaining_pids and time.monotonic() < deadline:
                alive_now = {int(p["pid"]) for p in list_all_caffeinate_processes()}
                remaining_pids &= alive_now
                if remaining_pids:
                    time.sleep(0.05)
            for pid in remaining_pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass

    payload = {
        **result,
        "all": bool(args.all),
        "restored_brightness": restored_brightness,
        "stopped_external": stopped_external,
        "failed_external": failed_external,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        if result["stopped"]:
            print(f"Stopped managed caffeinate (PID {result['pid']}).")
        elif result.get("reason") == "already_exited":
            print(f"Managed caffeinate (PID {result['pid']}) had already exited; cleaned up state.")
        else:
            print("No managed caffeinate instance was running.")

        if restored_brightness is not None:
            print(f"Restored display brightness to {format_brightness(restored_brightness)}.")
        elif args.restore_brightness:
            print("No saved previous brightness to restore.")

        if args.all:
            if stopped_external:
                for proc in stopped_external:
                    print(
                        f"Stopped unmanaged caffeinate (PID {proc['pid']}, PPID {proc['ppid']}): {proc['command']}"
                    )
            else:
                print("No unmanaged caffeinate processes were running.")
            for proc in failed_external:
                print(
                    f"Failed to stop PID {proc['pid']}: {proc['error']}",
                    file=sys.stderr,
                )
    return 1 if failed_external else 0


def cmd_brightness(args: argparse.Namespace) -> int:
    ensure_macos()
    current = get_display_brightness()
    saved = load_saved_brightness()

    if args.level is None:
        payload = {
            "brightness": current,
            "brightness_percent": round(current * 100, 1) if current is not None else None,
            "saved_previous_brightness": (
                saved.get("previous_brightness") if saved else None
            ),
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            if current is None:
                print("Display brightness: unavailable on current main display.")
                return 1
            saved_val = saved.get("previous_brightness") if saved else None
            saved_note = (
                f" (saved pre-dim: {format_brightness(float(saved_val))})"
                if saved_val is not None
                else ""
            )
            print(f"Display brightness: {format_brightness(current)}{saved_note}")
        return 0

    if args.level.strip().lower() == "restore":
        if not saved or saved.get("previous_brightness") is None:
            raise ValueError("No saved previous brightness to restore.")
        target = float(saved["previous_brightness"])
        actual = set_display_brightness(target)
        clear_saved_brightness()
        payload = {
            "action": "restore",
            "previous_brightness": current,
            "brightness": actual,
            "brightness_percent": round(actual * 100, 1),
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"Restored display brightness to {format_brightness(actual)}.")
        return 0

    target = parse_brightness(args.level)
    if current is not None and not args.no_save:
        save_previous_brightness(current, source="brightness")
    actual = set_display_brightness(target)
    payload = {
        "action": "set",
        "previous_brightness": current,
        "brightness": actual,
        "brightness_percent": round(actual * 100, 1),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        prev_note = f" (was {format_brightness(current)})" if current is not None else ""
        print(f"Display brightness set to {format_brightness(actual)}{prev_note}.")
    return 0


def cmd_restore_after(args: argparse.Namespace) -> int:
    ensure_macos()
    pid = int(args.pid)
    lstart = args.lstart
    target_brightness = float(args.brightness)

    while is_pid_matching(pid, {"caffeinate"}, lstart):
        time.sleep(0.5)

    state = load_state()
    if state and int(state.get("pid", -1)) == pid and state.get("lstart") == lstart:
        try:
            set_display_brightness(target_brightness)
            clear_saved_brightness()
        except Exception:
            pass
        clear_state()
    return 0


GUIDE_TEXT = """Awake (macOS Caffeinate) Skill — Quick Guide
============================================

Commands:
  start       Start (or replace) a detached caffeinate session
  status      Show managed session, remaining time, display brightness & other caffeinate processes
  stop        Stop the managed caffeinate session (add --all to also stop unmanaged ones)
  brightness  Get, set, or restore main display brightness (alias: dim)
  help        Show this guide (alias: guide)

Timing options (required for `start`, pick one):
  --for <duration>     Stay awake for a duration
                       Examples: 30m, 2h, 1h30m, 1.5h, "2 hours 15 minutes", 01:30:00
  --until <time>       Stay awake until a local clock time or timestamp
                       Examples: 11:30, 17:30, 5:30pm, "tomorrow 09:00", "2026-12-29 18:00"
  --indefinite         Stay awake until manually stopped

Sleep-prevention modes (for `start`):
  --mode all           (default) -dimsu (timed) / -dims (indefinite)
                       Keep BOTH screen ON and system awake (wakes display if off + idle, display, disk, AC)
  --mode system                  -ims   Keep system awake, allow screen to sleep
  --mode display                 -di    Prevent display & idle sleep
  --flags <flags>                custom Subset of -dimsu (-u wakes display; requires --for/--until)

Display brightness options:
  --brightness <level> (start) Dim/set main display brightness (e.g. 25%, 25, 0.25, 100%)
  --restore-brightness (start) Auto-restore previous brightness when the timer ends or on `stop`
                       (stop)  Restore previously saved brightness when stopping
  brightness [level]   Get current brightness, set it (`25%`), or `restore` saved brightness

Other options:
  --keep-existing      (start) Keep any existing managed instance instead of replacing it
  --all                (stop)  Also terminate unmanaged caffeinate processes
  --json               (any)   Output machine-readable JSON

CLI examples:
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --for 1h30m
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --until 18:00 --brightness 25% --restore-brightness
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --until 18:00 --mode system
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py start --indefinite
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py brightness 25%
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py brightness restore
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py status
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py stop
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py stop --all
  python3 ~/.gemini/config/skills/awake/scripts/caffeinate_ctl.py guide

Agent / natural-language examples:
  - "Keep my Mac awake for 2 hours and dim brightness to 25%"
  - "Turn on caffeinate until 5:30 PM, allow screen to sleep"
  - "Dim my screen to 20%" / "Restore display brightness"
  - "$awake status"
  - "$awake stop"
  - "$awake guide"
"""


def cmd_help(args: argparse.Namespace) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "commands": ["start", "status", "stop", "brightness", "dim", "help", "guide"],
                    "modes": {
                        "all": {
                            "flags": "-dimsu (timed) / -dims (indefinite)",
                            "screen_awake": True,
                            "system_awake": True,
                            "default": True,
                        },
                        "system": {"flags": "-ims", "screen_awake": False, "system_awake": True},
                        "display": {"flags": "-di", "screen_awake": True, "system_awake": False},
                    },
                    "guide": GUIDE_TEXT.strip(),
                },
                indent=2,
            )
        )
    else:
        print(GUIDE_TEXT.rstrip())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage a detached macOS caffeinate process."
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_start = sub.add_parser("start", help="Start a detached caffeinate process.")
    timing = p_start.add_mutually_exclusive_group(required=True)
    timing.add_argument(
        "--for",
        dest="for_duration",
        help="Duration to stay awake (e.g. '30m', '2h', '1h30m', '90 minutes').",
    )
    timing.add_argument(
        "--until",
        help="Local clock time or timestamp (e.g. '11:30', '5:30pm', 'tomorrow 09:00', '2026-12-29 18:00').",
    )
    timing.add_argument(
        "--indefinite",
        action="store_true",
        help="Keep awake until explicitly stopped.",
    )
    p_start.add_argument(
        "--mode",
        choices=sorted(MODE_FLAGS.keys()),
        default="all",
        help="Sleep-prevention preset: all (default: -dimsu timed / -dims indefinite — keeps screen ON and system awake), system (-ims), display (-di).",
    )
    p_start.add_argument(
        "--flags",
        help="Custom caffeinate assertion flags override (subset of -dimsu).",
    )
    p_start.add_argument(
        "--brightness",
        help="Dim/set main display brightness while awake (e.g. '25%%', '25', '0.25').",
    )
    p_start.add_argument(
        "--restore-brightness",
        action="store_true",
        help="Automatically restore previous display brightness when the timer ends or when stopped.",
    )
    p_start.add_argument(
        "--keep-existing",
        action="store_true",
        help="Do not replace an existing managed caffeinate instance.",
    )
    p_start.add_argument("--json", action="store_true", help="Output JSON.")
    p_start.set_defaults(func=cmd_start)

    p_status = sub.add_parser("status", help="Show managed and external caffeinate status.")
    p_status.add_argument("--json", action="store_true", help="Output JSON.")
    p_status.set_defaults(func=cmd_status)

    p_stop = sub.add_parser("stop", help="Stop the managed caffeinate process.")
    p_stop.add_argument(
        "--all",
        action="store_true",
        help="Also stop all other user-owned (unmanaged) caffeinate processes. Use only when explicitly requested.",
    )
    p_stop.add_argument(
        "--restore-brightness",
        action="store_true",
        help="Restore previously saved display brightness after stopping.",
    )
    p_stop.add_argument(
        "--no-restore-brightness",
        action="store_true",
        help="Skip auto-restoring brightness even if --restore-brightness was enabled on start.",
    )
    p_stop.add_argument("--json", action="store_true", help="Output JSON.")
    p_stop.set_defaults(func=cmd_stop)

    p_brightness = sub.add_parser(
        "brightness",
        aliases=["dim"],
        help="Get, set, or restore main display brightness.",
    )
    p_brightness.add_argument(
        "level",
        nargs="?",
        help="Brightness level (e.g. '25%%', '25', '0.25'), 'restore', or omit to read current brightness.",
    )
    p_brightness.add_argument(
        "--no-save",
        action="store_true",
        help="Do not overwrite the saved previous brightness when setting a new level.",
    )
    p_brightness.add_argument("--json", action="store_true", help="Output JSON.")
    p_brightness.set_defaults(func=cmd_brightness)

    p_restore_after = sub.add_parser("_restore-after", help=argparse.SUPPRESS)
    p_restore_after.add_argument("--pid", required=True, type=int)
    p_restore_after.add_argument("--lstart", required=True)
    p_restore_after.add_argument("--brightness", required=True, type=float)
    p_restore_after.set_defaults(func=cmd_restore_after)

    p_help = sub.add_parser(
        "help",
        aliases=["guide"],
        help="Show a quick usage guide with examples and modes.",
    )
    p_help.add_argument("--json", action="store_true", help="Output JSON.")
    p_help.set_defaults(func=cmd_help)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
