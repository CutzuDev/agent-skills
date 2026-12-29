#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DISPLAY="${DISPLAY:-:99}"

OUT_DIR="$HOME/.local/share/playwright-mcp-output"
STATE_FILE="/tmp/browser-record.state"
LOG_FILE="/tmp/browser-record.log"

mkdir -p "$OUT_DIR"

is_running() {
  if [ -f "$STATE_FILE" ]; then
    local pid
    pid="$(awk -F= '/^PID=/{print $2}' "$STATE_FILE" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

ensure_display_16x9() {
  local keep_size="$1"
  if [ "$keep_size" -eq 0 ]; then
    local target="1920x1080"
    if xrandr --current 2>/dev/null | grep -q "2880x1620"; then
      target="2880x1620"
    fi
    local cur
    cur="$(xdpyinfo 2>/dev/null | awk '/dimensions:/ {print $2; exit}' || true)"
    if [ "$cur" != "$target" ]; then
      xrandr --output VNC-0 --mode "$target" 2>/dev/null || true
    fi
  fi
  xdpyinfo 2>/dev/null | awk '/dimensions:/ {print $2; exit}'
}

focus_browser_window() {
  local win
  win="$(wmctrl -lx 2>/dev/null | awk 'tolower($3) ~ /edge|chromium/ {print $1; exit}' || true)"
  if [ -n "$win" ]; then
    wmctrl -i -a "$win" 2>/dev/null || true
  fi
}

print_probe() {
  local file="$1"
  ffprobe -v error -select_streams v:0 \
    -show_entries stream=codec_name,pix_fmt,width,height,r_frame_rate:format=duration,size \
    -of default=noprint_wrappers=1 "$file" 2>/dev/null || true
}

cmd="${1:-status}"
shift || true

case "$cmd" in
  start)
    if is_running; then
      echo "Recording already active:"
      cat "$STATE_FILE"
      exit 1
    fi
    fps=30
    max_sec=300
    keep_size=0
    out_file=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --fps) fps="$2"; shift 2 ;;
        --max-seconds) max_sec="$2"; shift 2 ;;
        --keep-size) keep_size=1; shift ;;
        --out) out_file="$2"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
      esac
    done
    dims="$(ensure_display_16x9 "$keep_size")"
    [ -n "$dims" ] || { echo "ERROR: Cannot query X11 display $DISPLAY" >&2; exit 1; }
    focus_browser_window
    if [ -z "$out_file" ]; then
      out_file="$OUT_DIR/recording-$(date -u +%Y-%m-%dT%H-%M-%SZ).mp4"
    fi
    mkdir -p "$(dirname "$out_file")"
    nohup ffmpeg -nostdin -y -loglevel error \
      -f x11grab -framerate "$fps" -video_size "$dims" -draw_mouse 1 -i "${DISPLAY}.0" \
      -t "$max_sec" -an \
      -vf "scale=1920:1080:flags=lanczos" -c:v libx264 -preset veryfast -crf 21 -pix_fmt yuv420p -movflags +faststart \
      "$out_file" >"$LOG_FILE" 2>&1 </dev/null &
    pid=$!
    sleep 0.6
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "ERROR: ffmpeg exited prematurely:" >&2
      cat "$LOG_FILE" >&2 || true
      exit 1
    fi
    printf "PID=%s\nOUT=%s\nDIMS=%s\nFPS=%s\n" "$pid" "$out_file" "$dims" "$fps" > "$STATE_FILE"
    echo "Started recording ($dims @ ${fps}fps, max ${max_sec}s, PID $pid)"
    echo "Output: $out_file"
    ;;

  stop)
    if [ ! -f "$STATE_FILE" ]; then
      echo "No active recording state found." >&2
      exit 1
    fi
    pid="$(awk -F= '/^PID=/{print $2}' "$STATE_FILE")"
    out_file="$(awk -F= '/^OUT=/{print $2}' "$STATE_FILE")"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill -INT "$pid" 2>/dev/null || true
      for _ in $(seq 1 40); do
        if ! kill -0 "$pid" 2>/dev/null; then
          break
        fi
        sleep 0.25
      done
      if kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid" 2>/dev/null || true
        sleep 1
      fi
    fi
    rm -f "$STATE_FILE"
    if [ ! -s "$out_file" ]; then
      echo "ERROR: Output video missing or empty: $out_file" >&2
      cat "$LOG_FILE" >&2 || true
      exit 1
    fi
    echo "Saved recording: $out_file"
    print_probe "$out_file"
    ;;

  clip)
    secs="${1:-5}"
    shift || true
    fps=30
    keep_size=0
    out_file=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --fps) fps="$2"; shift 2 ;;
        --keep-size) keep_size=1; shift ;;
        --out) out_file="$2"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
      esac
    done
    if is_running; then
      echo "Recording already active; stop it first." >&2
      exit 1
    fi
    dims="$(ensure_display_16x9 "$keep_size")"
    [ -n "$dims" ] || { echo "ERROR: Cannot query X11 display $DISPLAY" >&2; exit 1; }
    focus_browser_window
    if [ -z "$out_file" ]; then
      out_file="$OUT_DIR/clip-$(date -u +%Y-%m-%dT%H-%M-%SZ).mp4"
    fi
    mkdir -p "$(dirname "$out_file")"
    ffmpeg -nostdin -y -loglevel error \
      -f x11grab -framerate "$fps" -video_size "$dims" -draw_mouse 1 -i "${DISPLAY}.0" \
      -t "$secs" -an \
      -vf "scale=1920:1080:flags=lanczos" -c:v libx264 -preset veryfast -crf 21 -pix_fmt yuv420p -movflags +faststart \
      "$out_file"
    echo "Saved clip: $out_file"
    print_probe "$out_file"
    ;;

  status)
    if is_running; then
      echo "Recording ACTIVE:"
      cat "$STATE_FILE"
      out_file="$(awk -F= '/^OUT=/{print $2}' "$STATE_FILE")"
      [ -f "$out_file" ] && ls -lh "$out_file"
    else
      echo "No active recording."
      rm -f "$STATE_FILE"
    fi
    ;;

  *)
    echo "Usage: $0 {start [--fps 30] [--max-seconds 300] [--keep-size] [--out path.mp4]|stop|clip <secs> [--fps 30] [--keep-size] [--out path.mp4]|status}" >&2
    exit 2
    ;;
esac
