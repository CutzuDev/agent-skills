#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DISPLAY="${DISPLAY:-:99}"

CDP_URL="${BROWSER_CDP_URL:-http://127.0.0.1:9222}"
INIT_SCRIPT="$HOME/.local/share/playwright-win11-init.cjs"

# Auto-detect whether this host runs edge-browser.service or chromium-browser.service
if systemctl --user list-unit-files edge-browser.service >/dev/null 2>&1 \
  && systemctl --user list-unit-files edge-browser.service 2>/dev/null | grep -q "edge-browser.service"; then
  BROWSER_KIND="edge"
  BROWSER_LABEL="Microsoft Edge"
  BROWSER_SVC="edge-browser"
  PROFILE_DIR="$HOME/.local/share/edge-t3-profile"
  WM_PATTERN="edge"
  PROC_PATTERN="msedge"
  FOCUS_HELPER="$HOME/.local/bin/edge-launch-or-focus"
else
  BROWSER_KIND="chromium"
  BROWSER_LABEL="Chromium"
  BROWSER_SVC="chromium-browser"
  PROFILE_DIR="$HOME/.local/share/chromium-t3-profile"
  WM_PATTERN="chromium"
  PROC_PATTERN="chrom"
  FOCUS_HELPER="$HOME/.local/bin/chromium-launch-or-focus"
fi

SERVICES=(vnc-display openbox-display tint2-panel novnc "$BROWSER_SVC")

novnc_url() {
  if [ -n "${BROWSER_NOVNC_URL:-}" ]; then
    echo "$BROWSER_NOVNC_URL"
    return
  fi
  local ip
  ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  echo "http://${ip:-127.0.0.1}:6080/"
}

cmd="${1:-status}"
shift || true

check_cdp() {
  curl -fsS --max-time 3 "$CDP_URL/json/version"
}

print_status() {
  local ok=0
  echo "=== systemd --user services ($BROWSER_LABEL) ==="
  for svc in "${SERVICES[@]}"; do
    local state
    state="$(systemctl --user is-active "${svc}.service" 2>/dev/null || true)"
    printf "  %-26s %s\n" "${svc}.service" "${state:-unknown}"
    if [ "$state" != "active" ]; then
      ok=1
    fi
  done

  echo "=== X11 display ($DISPLAY) ==="
  local dims=""
  if dims="$(xdpyinfo 2>/dev/null | awk '/dimensions:/ {print $2; exit}')"; then
    echo "  resolution: ${dims:-unknown}"
    local w="${dims%%x*}"
    if [[ "$w" =~ ^[0-9]+$ ]] && [ "$w" -lt 1024 ]; then
      echo "  WARNING: Narrow display (${dims} — likely resized by a phone in noVNC). Use browser_resize or '$0 reset-viewport'."
    fi
  else
    echo "  ERROR: Cannot query $DISPLAY"
    ok=1
  fi

  echo "=== $BROWSER_LABEL window & memory ==="
  local wins
  wins="$(wmctrl -lx 2>/dev/null | awk -v pat="$WM_PATTERN" 'tolower($3) ~ pat {print "  " $0}' || true)"
  if [ -n "$wins" ]; then
    echo "$wins"
  else
    echo "  WARNING: No $BROWSER_LABEL X11 window found on $DISPLAY"
  fi
  local proc_stats
  proc_stats="$(ps -eo rss=,comm= | awk -v pat="$PROC_PATTERN" 'tolower($2) ~ pat {cnt++; rss+=$1} END {printf "  processes: %d | RSS: %.0f MiB\n", cnt+0, rss/1024}')"
  echo "$proc_stats"

  echo "=== Win11 init script ==="
  if [ -f "$INIT_SCRIPT" ]; then
    echo "  present: $INIT_SCRIPT"
  else
    echo "  WARNING: Missing $INIT_SCRIPT"
  fi

  echo "=== noVNC ==="
  echo "  url: $(novnc_url)"

  echo "=== CDP ($CDP_URL) ==="
  local ver
  if ver="$(check_cdp 2>/dev/null)"; then
    echo "$ver" | jq -r '"  browser: \(.Browser)\n  user-agent: \(."User-Agent")"' 2>/dev/null || echo "  $ver"
    local pages
    pages="$(curl -fsS --max-time 3 "$CDP_URL/json/list" 2>/dev/null | jq -r '[.[] | select(.type=="page")] | "  open page tabs: \(length)", (.[] | "    - \(.title // "(untitled)") | \(.url)")' 2>/dev/null || true)"
    [ -n "$pages" ] && echo "$pages"
  else
    echo "  ERROR: CDP unreachable at $CDP_URL"
    ok=1
  fi

  return "$ok"
}

focus_browser() {
  if [ -x "$FOCUS_HELPER" ]; then
    "$FOCUS_HELPER"
  else
    local win
    win="$(wmctrl -lx 2>/dev/null | awk -v pat="$WM_PATTERN" 'tolower($3) ~ pat {print $1; exit}')"
    if [ -n "$win" ]; then
      wmctrl -i -a "$win"
    else
      echo "No $BROWSER_LABEL window found on $DISPLAY. Run '$0 status' or '$0 recover'." >&2
      return 1
    fi
  fi
  echo "Focused $BROWSER_LABEL on $DISPLAY (noVNC: $(novnc_url))."
}

reset_viewport() {
  local mode="${1:-}"
  if [ -z "$mode" ]; then
    if xrandr --current 2>/dev/null | grep -q "2880x1620"; then
      mode="2880x1620"
    else
      mode="1920x1080"
    fi
  fi
  if xrandr --output VNC-0 --mode "$mode" 2>/dev/null; then
    echo "Set $DISPLAY (VNC-0) to $mode."
  else
    echo "Mode '$mode' unavailable on VNC-0. Available modes:" >&2
    xrandr --current >&2 || true
    return 1
  fi
}

recover_stack() {
  local force=0
  if [ "${1:-}" = "--force" ]; then
    force=1
  fi

  for svc in vnc-display openbox-display tint2-panel novnc; do
    if [ "$(systemctl --user is-active "${svc}.service" 2>/dev/null || true)" != "active" ]; then
      echo "Starting ${svc}.service..."
      systemctl --user start "${svc}.service"
      sleep 1
    fi
  done

  if [ "$force" -eq 0 ] && check_cdp >/dev/null 2>&1; then
    echo "CDP at $CDP_URL is already healthy; skipping ${BROWSER_SVC} restart to preserve open tabs."
    echo "(Pass --force only if $BROWSER_LABEL is genuinely hung.)"
    print_status
    return 0
  fi

  echo "Recovering ${BROWSER_SVC}.service..."
  systemctl --user stop "${BROWSER_SVC}.service" || true

  for _ in $(seq 1 16); do
    if ! pgrep -f "$PROFILE_DIR" >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done

  if ! pgrep -f "$PROFILE_DIR" >/dev/null 2>&1; then
    rm -f "$PROFILE_DIR/SingletonLock" "$PROFILE_DIR/SingletonSocket" "$PROFILE_DIR/SingletonCookie"
  else
    echo "WARNING: browser processes still running against $PROFILE_DIR; skipping SingletonLock removal." >&2
  fi

  systemctl --user start "${BROWSER_SVC}.service"

  for _ in $(seq 1 30); do
    if check_cdp >/dev/null 2>&1; then
      echo "CDP is back online."
      print_status
      return 0
    fi
    sleep 0.5
  done

  echo "ERROR: $BROWSER_LABEL started but CDP did not respond within 15s." >&2
  journalctl --user -u "${BROWSER_SVC}.service" -n 25 --no-pager >&2 || true
  return 1
}

case "$cmd" in
  status)
    print_status
    ;;
  focus)
    focus_browser
    ;;
  reset-viewport)
    reset_viewport "${1:-}"
    ;;
  recover)
    recover_stack "${1:-}"
    ;;
  *)
    echo "Usage: $0 {status|focus|reset-viewport [WxH]|recover [--force]}" >&2
    exit 2
    ;;
esac
