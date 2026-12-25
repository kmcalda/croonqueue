# Web + API Verification

## Local preview environment

- `croonqueue-mobile-preview` container listens on `http://127.0.0.1:8001` and bind-mounts `api/` to `/app` and `web/build/` to `/web/build`.
- After web changes:
  ```powershell
  cd web
  npm.cmd run check
  npm.cmd run build
  ```
  `npm.cmd run build` writes `web/build` and regenerates `web/build/service-worker.js`; the preview container serves it immediately.
- After API/backend changes:
  ```powershell
  docker restart croonqueue-mobile-preview
  ```
  Confirm `http://127.0.0.1:8001/health` returns `{"status":"ok"}`.
- A separate `croonqueue` container may run on `:8000`; leave it alone unless the user asks.

## Checks

- Frontend type/Svelte diagnostics: `cd web && npm.cmd run check`
- Frontend production build: `cd web && npm.cmd run build`
- Backend tests (works from repo root on this machine):
  ```powershell
  docker run --rm -v "C:\Users\kcalda\Downloads\croonqueue\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q"
  ```

## Headless Chrome verification

- Chrome: `C:\Program Files\Google\Chrome\Application\chrome.exe`.
- Launch a fresh profile on CDP port 9333 (under `%TEMP%\opencode`):
  ```powershell
  $profile = Join-Path $env:TEMP ("opencode\chrome-check-" + (Get-Date -Format 'yyyyMMddHHmmss'))
  New-Item -ItemType Directory -Force -Path $profile | Out-Null
  Start-Process 'C:\Program Files\Google\Chrome\Application\chrome.exe' -ArgumentList @(
    '--headless=new','--remote-debugging-port=9333',"--user-data-dir=$profile",
    '--no-first-run','--no-default-browser-check','--disable-gpu','--window-size=1280,720','about:blank'
  )
  ```
- Drive it from a Node script using global `fetch` + `WebSocket` (Node 24) against `http://127.0.0.1:9333/json/list`.
- Stop verification Chrome when done:
  ```powershell
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
    Where-Object { $_.CommandLine -match 'remote-debugging-port=9333' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  ```
- Use `Network.setCacheDisabled` and a fresh profile. Screenshots: `Page.captureScreenshot` base64 decoded to a temp file; read/view images directly.
- Avoid measuring a sliding panel during its CSS entrance animation; wait ~500ms after `.tv-upnext` appears before geometry checks.

### Typical TV-page setup

1. `POST /api/rooms` → `{ code, host_pin, tv_token, room }`.
2. Open `${BASE}/tv-check.html` (no SvelteKit service worker), set:
   - `localStorage['croonqueue.tv.' + code] = tv_token`
   - `localStorage['croonqueue.tv.last'] = code`
3. Navigate to `/tv/{code}`.
4. Host calls use `X-Host-Pin`: search `GET /api/rooms/{code}/host/search?q=...&mode=karaoke`, queue `POST /api/rooms/{code}/host/queue {video_id}`, command `POST /api/rooms/{code}/host/command {command: ...}` (`continue` enters `PLAYBACK`; `set_ad_free`, `set_ai_dj*`, `set_qr`, etc.).
5. TV calls use `X-TV-Token`. A test TV WebSocket at `/ws/rooms/{code}?role=tv&token=...` can send `player_state`/`ended`; inject `Page.addScriptToEvaluateOnNewDocument` to drop page-originated `player_state`/`ended`/`player_error` when controlling state manually.
6. Clean up with `DELETE /api/rooms/{code}` and `X-TV-Token`.

### Viewports to verify

- Desktop: `1280x720` and often `1920x1080`, DPR 1, `mobile: false`.
- Compact phone landscape: `852x393` (also `844x390`/`914x251` when relevant), DPR 2, `mobile: true`.
- Phone portrait: `390x844`, DPR 2, `mobile: true`.
- Check both screenshots and DOM geometry: computed `display`, element rects inside viewport, no overlap with corner actions/dialogs, no horizontal overflow.
- For countdown overlays, queue/skips happen fast; capture while phase is `INTRO`/`NEXT`.
- For the playback end panel, set `PLAYBACK` with the TV WebSocket `player_state` position within the last 15 seconds; when the queue is empty, `.tv-upnext.join-panel` shows the QR.

## Production deploy checks

- Pushing `main` triggers Render auto-deploy (`https://croonqueue.onrender.com`).
- Verify `GET https://croonqueue.onrender.com/health` = 200.
- Poll `GET https://croonqueue.onrender.com/service-worker.js` for the new `CACHE_PREFIX + 'shell-<hash>'` from `web/build/service-worker.js`, then confirm assets referenced by `/` match the new build.
- Production Android releases are independent of Render; they come from GitHub Releases (see `android-release.md`).

## Gotchas

- SvelteKit 3 uses `#lib/...` imports and `web/vite.config.ts`; do not reintroduce `$lib`/`svelte.config.js`.
- `web/static/legacy-polyfills.js` adds `legacy-layout`/`legacy-no-has`; verify `:has()` fallback behavior remains correct for old TV browsers.
- Service worker skips `/tv`, `/tv-check.html`, `/api`, `/ws`, `/health`, media/Range/cross-origin requests and `service-worker.js`; navigation is network-first.
- Wrangling element geometry inside an animated `Dialog`/overlay: compose/state timing on the emulator is slow; wait for the animation/state settle before concluding a tap or click failed.
