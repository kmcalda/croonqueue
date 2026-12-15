# AGENTS.md

## Stack and layout

- SvelteKit 3 (Svelte 5, Vite 8, adapter-static) lives in `web/` and builds to `web/build/` with a `200.html` SPA fallback. FastAPI lives in `api/app/` and serves the static build, REST API, and WebSockets from one origin.
- SvelteKit 3 removed `$lib` and `svelte.config.js`. Frontend config is in `web/vite.config.ts`; `#lib/...` imports are mapped in `web/package.json` `imports` and `web/tsconfig.json` `paths`. Keep both in sync.
- Routes: `/` creates a TV room, `/tv/[code]` is the TV/player, `/join/[code]` joins, `/room/[code]` is the guest remote, `/host/[code]` is the PIN-gated host panel. Browser storage keys use the `croonqueue.*` prefix (`web/src/lib/session.ts`).
- Branding assets: root `app-icon.jpeg` / `app-logo.jpeg`, copied into `web/static/` for frontend use.

## Commands (verified on this machine)

- Frontend (PowerShell blocks `npm.ps1` here, so use `npm.cmd`):
  - `cd web && npm.cmd install`
  - `npm.cmd run check` (svelte-check)
  - `npm.cmd run build`
  - `npm.cmd run dev` (Vite proxies `/api`, `/ws`, `/health` to `127.0.0.1:8000`)
- Local Python is not installed on this Windows machine; run backend tests in Docker:
  - `docker run --rm -v "C:\Users\kcalda\Downloads\croonqueue\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q"`
  - Where Python 3.12 exists: `cd api && pip install -r requirements-dev.txt && pytest -q`
- Full image: `docker build -t croonqueue .` then `docker run --rm -p 8000:8000 croonqueue` (multi-stage build runs `npm run build`, then serves static + API). For phone/LAN access run `powershell -ExecutionPolicy Bypass -File .\scripts\run-lan.ps1` (execution policy blocks direct `.ps1` here); it sets `PUBLIC_BASE_URL=http://<LAN-IP>:8000` so QR/join links are not `localhost`.
- Run Uvicorn with **one worker** (Docker command uses `--workers 1`); rooms live in process memory and would split across workers.

## Runtime architecture and gotchas

- `RoomService` (`api/app/room_service.py`) is the single source of truth; rooms are in memory. Multiple rooms are supported per process. Host auth: `X-Host-Pin`; guest auth: `X-Guest-Token` or `Authorization: Bearer`; TV auth: `X-TV-Token`. WebSocket: `/ws/rooms/{code}?role=guest|host|tv&token=...` (host token is the PIN).
- Snapshots are personalized per viewer (`can_skip`, `can_remove`, `guest_is_singing`, `guest_songs_ahead`). Never send internal `owner_guest_id` to clients; ownership is checked on the server, never by display name.
- Social limits: 20 guests, 4 queued songs per guest, 100 total queue. Rotation groups songs by owner with up to 2 songs per turn; host-added songs have their own group. Rotation re-sequences on every add/remove unless the one-time host shuffle set `rotation_locked`. Removing/clearing re-applies rotation. Clear queue keeps `now_playing`; Stop clears `now_playing` but keeps upcoming songs.
- Phase flow: first song auto-starts in `INTRO` (13s) -> `PLAYBACK`; natural end -> `SCORE` (5s) -> `NEXT` (13s) -> `PLAYBACK`; skip goes to `INTRO` and skips score. `RoomService.tick()` is called every 250ms by the FastAPI lifespan ticker and uses a monotonic clock. Countdown pause stores remaining time and removes the deadline.
- TV transitions append commands to `room.outbox` (`play`, `pause`, `stop`), drained by `Hub.broadcast_room`. On reconnect the server sends a `sync` message with video/position/playback. The TV reports `player_state`, `ended`, and `player_error` over WebSocket. Playback is driven by commands/sync, **not** by every snapshot. Non-PLAYBACK snapshots stop active playback. TV autoplay needs the user to click the sound-unlock button once.
- Playback supports two engines in the TV page (`web/src/routes/tv/[code]/+page.svelte`) behind one dispatcher, with these resolver sources in order:
  - **Server direct (local default):** `PLAYBACK_MODE=auto` enables `GET /api/rooms/{code}/resolve/{video_id}` (TV-token auth). `api/app/playback.py` uses `yt-dlp` from the host's residential IP and caches URLs for 10 min. It must exclude HLS/m3u8/fragmented formats (yt-dlp lists HLS variants at the same height with higher bitrate) and choose direct-http H.264 MP4 <=720p video-only + M4A audio-only. After 2 consecutive server-direct failures it is disabled for that TV session.
  - **Public Invidious browser resolver:** `web/src/lib/invidious.ts` calls `/api/v1/videos/{id}` directly from the TV browser on public Invidious instances (official `api.invidious.io/instances.json` filtered to `type=https`, `api=true`, `cors=true`, plus `yt.chocolatemoo53.com` / `eu.yt.chocolatemoo53.com` fallbacks). Parses `adaptiveFormats` (qualityLabel string, not `height`) into H.264 MP4 <=720p + M4A audio, caches streams 5 min, cools down failed instances 30s, and disables after 2 consecutive browser-resolver failures. Controlled by `BROWSER_RESOLVER` (default on; `HostState.browser_resolver`; set `0` to force IFrame only). This runs even when `PLAYBACK_MODE=iframe`, so Render can still be ad-free while a public instance works. It is a third-party dependency (availability/privacy) and always falls back to IFrame.
  - **IFrame fallback:** official YouTube IFrame API loaded lazily only if needed. The TV automatically falls back on resolve failure (502/503/network) or media error. `PLAYBACK_MODE=iframe` disables the *server* resolver (set in `render.yaml` because Render's datacenter IP is blocked by YouTube); it does **not** disable the browser Invidious resolver. IFrame ads remain and embed-disabled videos are skipped with a `notice`.
  - Both direct resolvers feed the same `web/src/lib/directPlayer.ts`: video-only muted in `<video>` + audio in `<audio>`, syncing clocks. Never proxy stream bytes through the server. Browser-only `youtubei.js`/InnerTube extraction is not viable: YouTube rejects third-party browser `Origin` requests (403) and lacks CORS headers; Invidious works because its API sends CORS headers and resolves streams server-side. Do not add browser `fetch` calls to YouTube InnerTube.
- Resolver selection/endpoint tests live in `api/tests/test_playback.py`; live yt-dlp smoke test is opt-in via `CROONQUEUE_LIVE_TEST=1` (see `README.md`). `HostState.direct_playback` / `HostState.browser_resolver` tell the TV which sources are enabled.
- Search is a raw InnerTube WEB `httpx` client in `api/app/search.py` (provider isolated behind `SearchProvider` for tests/replacement). Initial results are under `contents.twoColumnSearchResultsRenderer...`, but continuation responses come under `onResponseReceivedCommands[].appendContinuationItemsAction.continuationItems`; handle both. Karaoke terms are strictly required and reaction/tutorial/concert terms rejected; plain queries lacking a karaoke term are augmented with `karaoke` (`build_search_query`) before hitting YouTube so queries like `Tattoo` still return results. A video must have appeared in search (`known_videos`, 10-minute TTL) before it can be queued. Search cursors are guest/host-bound and expire after 10 minutes; rate limits are 10/min per guest and 60/min per host.
- QR codes are generated server-side as SVG at `/api/rooms/{code}/qr.svg`. Join URLs use `PUBLIC_BASE_URL` if set, otherwise `X-Forwarded-Proto` / `X-Forwarded-Host` (works behind Render and Vite dev proxy).
- FastAPI's catch-all serves files from `web/build` and falls back to `200.html`; unknown `/api/*` paths return JSON 404. `web/tsconfig.json` must extend `$app/tsconfig` (SvelteKit 3 built-in config).

## Deployment constraints

- `render.yaml` defines a single Docker web service with `/health`. In-memory rooms reset on deploy, restart, or Render free-tier spin-down; clients handle WS close codes 4404 (room gone) and 4401 (token/PIN invalid). The TV page shows a room-unavailable screen and guest/host pages recover.
- Do not proxy or extract YouTube video streams through Render; playback must remain client-side. Render uses `PLAYBACK_MODE=iframe` (server extraction off) with the browser Invidious resolver enabled by default; local/LAN runs use `auto`. Verify InnerTube search from Render's IP before relying on search in production, and keep `api/app/search.py` swappable if it gets blocked.
- Backend tests (19 passing, 1 opt-in live skipped by default) cover rotation, auth/limits, phases/player events, cursors/filtering, API routes, WebSocket auth/snapshots, static fallback, direct resolver format selection/endpoint, and iframe-mode disabling via `api/tests/` with `FakeSearchProvider`/fake resolver.
