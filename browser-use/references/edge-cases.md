# Edge Cases & Troubleshooting Playbook (Linux Headed Browser)

Read the relevant section below whenever standard `playwright-edge / playwright-browser` actions behave unexpectedly.

---

## 1. Stale `ref`s, Overlays, Cookie Banners & Scroll Containers

- **Stale `ref` after click/navigation/SPA re-render:** Accessibility `ref` IDs are snapshot-scoped. After any route change, modal open/close, infinite-scroll load, or React re-render, run `browser_find` or `browser_snapshot` to obtain fresh refs before clicking again.
- **Click intercepted / timeout:** A cookie consent banner, toast, modal backdrop, or sticky header is covering the element.
  1. Run `browser_find({ text: "Accept" })` / `browser_snapshot({ depth: 4 })` to spot and dismiss the overlay.
  2. If covered by a sticky header/footer, scroll the target into center view first via `browser_evaluate`:
     ```js
     (el) => { el.scrollIntoView({ block: "center", inline: "center" }); }
     ```
     (passing `target` with the element's `ref`), or send `browser_press_key({ key: "PageDown" })`.
- **Huge DOMs (Gmail, GitHub PR diffs, Slack, X, long tables):** Never call unconstrained `browser_snapshot()` repeatedly. Use `browser_find({ text: "..." })` or `browser_find({ regex: "..." })`, scope `browser_snapshot({ target: "<ref>", depth: 4 })`, or dump to a file with `browser_snapshot({ filename: "$HOME/.local/share/playwright-mcp-output/snap.yaml" })` and inspect slices with `rg`/shell read tools.

---

## 2. Tricky Inputs: Controlled Forms, Autocomplete & Rich-Text Editors

- **Multi-field forms:** Prefer `browser_fill_form`—it handles textboxes, checkboxes, radios, comboboxes, and sliders reliably in a single round trip.
- **Controlled React/Vue inputs or search autocompletes that ignore instant fill:**
  - Click the input, then call `browser_type({ target, text, slowly: true })` so per-keystroke `keydown`/`input`/`keyup` events fire.
  - Wait for suggestions with `browser_wait_for({ text: "..." })`, then click the option or send `browser_press_key({ key: "ArrowDown" })` + `browser_press_key({ key: "Enter" })`.
- **Clearing stubborn pre-filled fields:** Click the input -> `browser_press_key({ key: "Control+a" })` -> `browser_press_key({ key: "Backspace" })`. (Always use `Control+`, never `Meta+`—Edge runs on Linux X11 and spoofs Windows 11, both of which use `Control`.)
- **Rich-text / code editors (ProseMirror, Slate, Lexical, TipTap, CodeMirror, Monaco):**
  - `browser_type` may drop newlines or trigger unwanted auto-indent/auto-close.
  - Click inside the editor, then use `browser_run_code_unsafe` with `await page.keyboard.insertText(text)` (dispatches clean text insertion without mangling key combinations), or set the editor value cleanly through its exposed instance if testing your own app.

---

## 3. Native Dialogs (`alert`, `confirm`, `prompt`, `beforeunload`)

- When a webpage opens a native browser dialog, Playwright MCP records a modal state and blocks normal clicks/navigation until handled.
- Immediately call `browser_handle_dialog({ accept: true })` (or `accept: false`, plus `promptText: "..."` for `prompt()`).
- If closing a tab with unsaved form state triggers a `beforeunload` ("Leave site?") prompt, accept it with `browser_handle_dialog({ accept: true })` when intentionally discarding changes.

---

## 4. File Uploads, Drag-and-Drop & Downloads

- **Standard file input / file chooser:**
  1. Playwright MCP restricts file tool paths (`browser_file_upload`, `browser_drop`, `filename`) to **two allowed roots**: the current workspace directory and `$HOME/.local/share/playwright-mcp-output`. Never pass Windows `C:\...`, macOS `/Users/...`, or arbitrary `/tmp/...` paths—if a file is outside both roots (e.g., in `~/Downloads` or `/tmp`), copy it into `$HOME/.local/share/playwright-mcp-output/` first.
  2. Click the upload button/input to trigger the file chooser, then call `browser_file_upload({ paths: ["$HOME/.local/share/playwright-mcp-output/file.ext"] })` (or a path inside the workspace).
  3. If a hidden `<input type="file">` exists and clicking the button doesn't open a chooser cleanly, use `browser_run_code_unsafe`:
     ```js
     async (page) => { await page.locator('input[type="file"]').setInputFiles('/abs/path/file.ext'); }
     ```
- **Drag-and-drop upload zones (no file chooser):** Use `browser_drop({ target: "<dropzone-ref>", paths: ["/abs/path/file.ext"] })` (or pass `data` for synthetic MIME payloads).
- **File downloads:**
  - Triggered downloads land in `$HOME/.local/share/playwright-mcp-output` (Playwright MCP's configured `--output-dir`, reported as an absolute path in the tool response) or `$HOME/Downloads` (Edge's native folder). Check `ls -lt ~/.local/share/playwright-mcp-output ~/Downloads 2>/dev/null`.
  - Wait until any `.crdownload` or `.tmp` file disappears before reading or parsing the downloaded file.
  - For deterministic capture when a click starts a download, `browser_run_code_unsafe` can await it directly:
    ```js
    async (page) => {
      const [download] = await Promise.all([
        page.waitForEvent('download'),
        page.getByRole('button', { name: 'Export CSV' }).click(),
      ]);
      const dest = '/tmp/' + download.suggestedFilename();
      await download.saveAs(dest);
      return dest;
    }
    ```

---

## 5. Shadow DOM, Cross-Origin `<iframe>`s & `<canvas>`/WebGL

- **Open Shadow DOM:** Usually pierced automatically in `browser_snapshot` and Playwright locators.
- **Cross-origin `<iframe>`s (OAuth embeds, Stripe/payment frames, embedded docs/forms):**
  - Check whether `browser_snapshot` already lists the iframe subtree.
  - If refs inside a frame fail or don't appear, inspect visually with `browser_take_screenshot` or target the frame via `browser_run_code_unsafe` (`page.frameLocator('iframe[src*="..."]').getByRole(...)`).
  - Never automate payment card entry without explicit user confirmation; hand off via noVNC (`http://<host-lan-ip>:6080/`) when appropriate.
- **`<canvas>`, WebGL, maps, charts:** Canvas internals have no accessibility refs. Inspect with `browser_take_screenshot`, or read underlying app state via `browser_evaluate` / network API responses (`browser_network_request`) instead of blind coordinate clicks.

---

## 6. Phone-Resized `:99` Viewport Trap (Mobile Layout on Desktop)

Because noVNC uses `resize=remote`, if the user last viewed `http://<host-lan-ip>:6080/` from a **phone or narrow tablet**, virtual display `:99` may have shrunk (e.g., `390x844`), causing responsive websites to render mobile layouts or collapse navigation into hamburger menus.

- **Detect:** Run `browser_evaluate({ function: "() => ({ innerWidth: window.innerWidth, innerHeight: window.innerHeight, screenW: screen.width, screenH: screen.height })" })` or `./scripts/browser-health.sh status`.
- **Fix per page (standard 16:9 target):** Call `browser_resize({ width: 1920, height: 1080 })` (also applied automatically on newly initialized pages by `$HOME/.local/share/playwright-win11-init.cjs`).
- **Fix virtual display `:99` (if Edge window itself is stuck tiny):** Run `./scripts/browser-health.sh reset-viewport 2880x1620` (uses `xrandr --output VNC-0 --mode ...`), then `browser_resize`.

---

## 7. Windows 11 Spoofing Caveats

this host spoofs the user's Windows 11 Pro Microsoft Edge (`Edg/159.0.4402.78`):
- Edge launches with `--user-agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0"`.
- Playwright MCP applies `$HOME/.local/share/playwright-win11-init.cjs` (`Emulation.setUserAgentOverride`) to set `navigator.platform = "Win32"` and Windows 11 `userAgentData` Client Hints.

Watch for these edge cases:
1. **Manual tabs or `window.open` popups:** Tabs opened manually in noVNC before Playwright attached—or certain popup tabs—may have the Windows `User-Agent` string but Linux `navigator.platform` until initialized by Playwright. Verify with `browser_evaluate({ function: "() => ({ ua: navigator.userAgent, platform: navigator.platform, uad: navigator.userAgentData?.platform })" })`; if it shows `Linux`, open the URL via `browser_tabs({ action: "new", url })`.
2. **Download pages offer Windows `.exe`/`.msi` installers:** Because the browser presents as Windows x64, software download buttons default to Windows builds. Explicitly choose Linux `x86_64` / `.deb` / `.tar.gz` if downloading tools to run on this host.
3. **Timezone & language:** System timezone is `Europe/Bucharest`; `Accept-Language` is `en-US,en;q=0.9`.

---

## 8. Testing Local Dev Servers, HTTPS & Media Queries

- **Loopback access works directly:** Edge runs inside this host, so `http://127.0.0.1:<port>` and `http://localhost:<port>` work immediately with no port forwarding.
- **Avoid `ERR_CONNECTION_REFUSED` races:** Confirm the server is listening (`ss -tlnp | grep :<port>` or `curl -fsS -o /dev/null http://127.0.0.1:<port>`) before calling `browser_navigate`.
- **Self-signed HTTPS on localhost:** Edge displays an interstitial (`Your connection isn't private`). Prefer HTTP for local dev, or click `Advanced` -> `Continue to localhost (unsafe)` if HTTPS is required.
- **Dark mode / reduced motion / print CSS:** Use `browser_emulate_media({ colorScheme: "dark" })` (or `"light"`, `reducedMotion: "reduce"`, `media: "print"`). Reset overrides with `null` when finished so you don't leave the tab in a weird media mode.
- **Isolated clean-state testing:** When testing login/onboarding/cookie-banner flows without disturbing or using the user's logged-in cookies, open a tab with `browser_tabs({ action: "new", url: "http://127.0.0.1:3000", isolatedContext: true })`.

---

## 9. Console, Network & `.playwright-mcp/` Repo Hygiene

- **Filter network noise:** Always start with `browser_network_requests({ static: false })` (and optional `filter: "api"`), then inspect only the failing/interesting entries with `browser_network_request({ index: N, part: "responseBody" })` or `"requestHeaders"`.
- **Screenshots back to chat & allowed file roots:**
  - Always verify/enforce `1920×1080` (16:9) via `browser_resize({ width: 1920, height: 1080 })` before taking a screenshot unless another size was requested.
  - `browser_take_screenshot` requires `scale: "device"` (or `"device"`). With a `1920×1080` viewport and `scale: "device"`, omitting `filename` writes an exact `1920×1080` PNG directly to `$HOME/.local/share/playwright-mcp-output/page-<timestamp>.png` and returns the absolute path (`--file-paths=absolute`).
  - Returning an image in an MCP tool result only shows it to the agent; embed `![Caption]($HOME/.local/share/playwright-mcp-output/page-....png)` in the assistant message so T3 Code renders it inline for the user (and survives container reboots).
  - Never combine `fullPage: true` with `target` (Playwright MCP rejects it).
- **Auth tokens in logs:** Console/network logs saved in `$HOME/.local/share/playwright-mcp-output` (or any explicit relative path in a workspace) can contain bearer tokens, cookies, or session IDs.
  - Never commit saved logs or screenshots into a git repo (`git status` before committing).
  - Never paste raw cookies or Authorization headers into public issues, PRs, or logs.

---

## 10. Concurrency, Tab Hygiene & 8 GiB RAM Limit

- **Multiple agents or user active at once:**
  - Never overwrite tab 0 or navigate a tab you didn't create unless explicitly asked.
  - Before closing multiple tabs you created, call `browser_tabs({ action: "list" })` again—closing index `2` shifts index `3` down to `2`.
  - Edge can only paint one active foreground tab at a time on `:99`. If `browser_tabs` shows another tab became active unexpectedly, re-select your tab (`browser_tabs({ action: "select", index: N })`) instead of interacting blindly.
- **Memory ceiling (host RAM ceiling):** Heavy SPAs (Figma, YouTube, dashboards) consume hundreds of MB per tab. Leave tabs open by default unless the user explicitly asks to close them; if total RAM gets tight or many old tabs pile up, mention it or suggest cleaning up old tabs (check `./scripts/browser-health.sh status` for tab count and RSS MB).

---

## 11. Service Failures, CDP Disconnects & `systemd --user` Bus Errors

- **`systemctl --user` fails with `Failed to connect to bus`:** Non-login shells sometimes omit `XDG_RUNTIME_DIR`. Always export `XDG_RUNTIME_DIR="/run/user/$(id -u)"` (already handled inside `./scripts/browser-health.sh`).
- **`ECONNREFUSED 127.0.0.1:9222` or Edge crashed:**
  1. Run `./scripts/browser-health.sh status` to inspect all 5 user units (`vnc-display`, `openbox-display`, `tint2-panel`, `novnc`, `edge-browser`).
  2. Run `./scripts/browser-health.sh recover` — starts any dead unit in dependency order, removes stale `SingletonLock`/`SingletonSocket`/`SingletonCookie` only if no `msedge` process is running, restarts `edge-browser`, and waits for CDP `127.0.0.1:9222/json/version`.
- **`Target closed` / `Browser has been closed` mid-session:** Usually means Edge restarted (crash, OOM, or manual restart). Verify CDP is back via `./scripts/browser-health.sh status`, then retry `browser_tabs({ action: "list" })`. If the MCP client holds a dead socket, tell the user a fresh thread/turn reconnects `playwright-edge / playwright-browser` cleanly.
- **Edge running & CDP healthy, but invisible in noVNC (minimized or behind terminal):** Run `./scripts/browser-health.sh focus` — never restart `edge-browser` just to unminimize it.
- **Emergency force restart (only if Edge is genuinely hung with dead CDP or frozen renderer):** Run `./scripts/browser-health.sh recover --force` and warn the user that open tabs were reloaded.


---

## 12. Recording Browser Videos & Downloading Photos/Videos for Chat

- **Embedding photos & videos in T3 Code chat:**
  - Use Markdown image syntax with an absolute path on this host:
    - `![Page screenshot]($HOME/.local/share/playwright-mcp-output/page-....png)`
    - `![Walkthrough recording]($HOME/.local/share/playwright-mcp-output/recording-....mp4)`
  - Avoid spaces, `()`, or `[]` in filenames (they break Markdown image parsing). Always pass `--restrict-filenames` to `yt-dlp` or rename downloaded files cleanly.
- **Recording live `1920×1080` browser videos (`./scripts/browser-record.sh`):**
  - Uses `ffmpeg -f x11grab` on `DISPLAY=:99` (`libx264`, `-pix_fmt yuv420p`, `-movflags +faststart`) so videos play cleanly on Windows, macOS, Safari/iOS, Android, and T3 Code.
  - Because `:99` has no audio server, X11 screen recordings are video-only (`-an`). Downloaded videos keep full audio.
  - Never kill `ffmpeg` with `kill -9` (`SIGKILL`); always run `./scripts/browser-record.sh stop` (sends `SIGINT` so `ffmpeg` writes the MP4 `moov` atom).
  - Recordings automatically enforce a 5-minute safety cap (`--max-seconds 300`) so an abandoned capture cannot fill disk.
- **Downloading authenticated photos/videos from Edge:**
  - Direct `<img src>` or `<video src>` behind a login can be saved cleanly without SQLite cookie locks using `browser_run_code_unsafe`:
    ```js
    async (page) => {
      const fs = require('fs');
      const res = await page.context().request.get('https://example.com/media/clip.mp4');
      const out = '$HOME/.local/share/playwright-mcp-output/clip.mp4';
      fs.writeFileSync(out, await res.body());
      return { out, status: res.status(), bytes: (await res.body()).length };
    }
    ```
  - For HLS (`.m3u8`) streams seen in `browser_network_requests`, pass the `.m3u8` URL (and `Referer` header if required via `--add-header "Referer:..."`) to `yt-dlp --restrict-filenames -S "vcodec:h264,res:1080,acodec:aac" --merge-output-format mp4 -o "$HOME/.local/share/playwright-mcp-output/video-%(id)s.%(ext)s" "<m3u8-url>"`.
  - If a downloaded video isn't H.264/AAC (e.g., AV1/VP9 `.webm` or `.mkv` that won't play in Safari/iOS), remux/transcode with:
    ```bash
    ffmpeg -y -i input.webm -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p -c:a aac -movflags +faststart $HOME/.local/share/playwright-mcp-output/output.mp4
    ```
  - **Reddit original-quality photos, galleries & videos (verified pattern):**
  - **Why CLI fails:** Direct `curl` / `yt-dlp` against `www.reddit.com/...` gets `HTTP 403: Blocked` / `Account authentication is required`. Always inspect the page inside `playwright-edge / playwright-browser` first.
  - **Single photo (full original resolution, NOT thumbnail):** Inline `<img>` tags point to downscaled `preview.redd.it/...?width=640&auto=webp...`. Read `shreddit-post[content-href]` (which gives `https://i.redd.it/<id>.<ext>`) and download that URL with the Windows Edge `User-Agent` (or `page.context().request.get(url)`).
  - **Multi-photo gallery (`post-type="gallery"`):** Inside `gallery-carousel`, collect full-res `https://i.redd.it/<id>.<ext>` URLs directly (or rewrite any `preview.redd.it/...-v0-<id>.<ext>?...` to `https://i.redd.it/<id>.<ext>`).
  - **Video (full original resolution + original AAC audio, lossless mux):**
    1. From Edge DOM, read `shreddit-post[content-href]` -> `https://v.redd.it/<id>`.
    2. Download **`https://v.redd.it/<id>/DASHPlaylist.mpd`** with `yt-dlp --restrict-filenames -f "bv*+ba/b" --merge-output-format mp4 -o "$HOME/.local/share/playwright-mcp-output/reddit-<id>.%(ext)s" "https://v.redd.it/<id>/DASHPlaylist.mpd"` (downloads highest-res H.264 DASH video + highest-bitrate AAC DASH audio separately and muxes losslessly via `ffmpeg`, zero re-encode).
    3. *Fallback 1:* Pass `shreddit-player[src]` (`HLSPlaylist.m3u8?...`) to the same `yt-dlp` command.
    4. *Fallback 2:* Parse `shreddit-player[packaged-media-json]` -> `playbackMp4s.permutations` and download the entry with the highest `dimensions.height` / `bitrateBps`.
  - Verify original resolution & audio streams with `ffprobe` if accuracy matters, then embed the saved `$HOME/.local/share/playwright-mcp-output/...` path via Markdown `![Caption](/abs/path)`.
- DRM-protected streams (Widevine/PlayReady) cannot be downloaded or bypassed.
