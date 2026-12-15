# CroonQueue

A browser-based karaoke room: the TV/laptop browser creates a room and plays YouTube videos, guests join from their phones to search and queue karaoke songs, and a PIN-gated host panel controls the party.

Built with **SvelteKit** (static SPA, minimal browser bundle) and **FastAPI** (REST + WebSockets + room state), packaged as a single Render-ready Docker service.

## Features (MVP)

- TV room creation with QR code, 6-character room code, and host PIN
- Guest join/leave, 20-guest limit, 6-char code join page, guest tokens stored locally
- Karaoke-only YouTube search (InnerTube WEB) with genre pills, YouTube autocomplete suggestions, recent searches, skeleton loading, infinite scroll, persisted results per room/tab, add/remove queued songs, per-owner duplicate prevention (different guests can each queue the same song), 4-song queue quota per guest
- Search result states distinguish **Playing** (your currently playing song) from **Queued** (your upcoming songs), with non-blocking hints when someone else has queued/playing the song
- Long song titles scroll smoothly on TV, guest, and host title surfaces via a lightweight measurable marquee (only animates on overflow, pauses on hover, respects reduced motion)
- Device-local guest Favorites tab (stars on search/queue/now-playing, one-tap re-add, Clear all) stored in `localStorage` under `croonqueue.favorites`
- Playful animated party styling with layered aurora glows, sweeping light beams, floating music-note tiles, bokeh orbs, twinkling specks, and subtle equalizer bars; inline SVG icon set, responsive mobile/desktop/TV layouts, accessible focus states, and reduced-motion support
- Rotation queue (up to 2 songs per singer per turn, host-added songs get their own turn, one-time host shuffle)
- TV phases: waiting screen, 13s intro/countdown, ad-free direct playback when available (split video/audio streams), 5s score card with stars, 13s next-singer intro, final-15s up-next panel
- Playback resolver chain: local `yt-dlp` resolver → public Invidious browser resolver → official YouTube IFrame fallback
- Host panel: play/pause, start now, skip, stop, pause/resume countdown, remove song, clear queue, shuffle queue, show/hide TV QR, lock joins, clear guest sessions, host search/add
- Live snapshots over WebSocket (progress updates, queue changes, personalized turn info and skip permissions)
- Mobile-first guest UI with Home and Search tabs

### Deferred / non-goals for now

- TV show effects: sound effects, confetti/particles, score count-up
- In-app updates
- Room persistence across restarts (in-memory only)

## Local development

Requirements: Node 20+ (tested with Node 26) and Python 3.12 for a native backend; Docker is enough to run the backend here.

### Quickest: Docker

```powershell
docker build -t croonqueue .
docker run --rm -p 8000:8000 croonqueue
# open http://localhost:8000
```

### Split dev servers

Backend:

```powershell
cd api
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Frontend (proxies `/api`, `/ws`, `/health` to port 8000):

```powershell
cd web
npm install        # or npm.cmd install if npm.ps1 execution is blocked
npm run dev
# open http://localhost:5173
```

On this Windows machine, `npm.ps1` is blocked by execution policy, so use `npm.cmd`. If Python is not installed, run backend tests through Docker:

```powershell
docker run --rm -v "${PWD}\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q"
```

### Run on your local network (phone access)

Phones need the host machine's LAN address, not `localhost`. On Windows, run:

```powershell
.\scripts\run-lan.ps1
# if PowerShell blocks local scripts:
powershell -ExecutionPolicy Bypass -File .\scripts\run-lan.ps1
```

The script finds the active IPv4 address, builds/starts the `croonqueue` container with `PUBLIC_BASE_URL=http://<LAN-IP>:8000`, and prints the URL to open on the TV/laptop. Then:

1. Open the printed URL (for example `http://192.168.1.20:8000`) on the TV/laptop browser and click **Start a karaoke room**.
2. The QR code and join link will use the LAN address automatically.
3. Make sure the phone is on the same Wi-Fi/LAN and Windows Firewall allows Docker/port 8000. Guest networks with AP/client isolation block phone-to-PC connections.
4. If your LAN IP changes, re-run the script (or set `PUBLIC_BASE_URL` when starting the container).

Manual equivalent:

```powershell
docker run --rm -p 8000:8000 -e PUBLIC_BASE_URL="http://<LAN-IP>:8000" croonqueue
```

### Verification

```powershell
cd web
npm.cmd run check
npm.cmd run build
```

Backend tests live in `api/tests/` and use a deterministic fake search provider. They cover rotation, quotas/auth, phase transitions, WebSockets, QR static serving, search parsing/filtering, resolver format selection, and the TV resolve endpoint.

Live yt-dlp extraction is an opt-in smoke test:

```powershell
docker run --rm -e CROONQUEUE_LIVE_TEST=1 -v "${PWD}\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q tests/test_playback.py"
```

## How to use a room

1. Open the deployed URL on the TV/laptop and click **Start a karaoke room**.
2. The TV screen shows the room code, join URL, QR, host PIN, and host panel URL.
3. Guests scan the QR or open `/join/<CODE>`, enter a name, then search and add songs.
4. Open `/host/<CODE>` on the host device and enter the PIN shown on the TV.
5. The first queued song starts automatically after a 13-second intro. Click **Tap to enable sound** on the TV once (browsers require a user gesture before audio can play).

Rooms are in-memory. A server restart, deploy, or Render free-tier spin-down clears rooms; the UI handles this by showing room-unavailable / returning guests to the join screen.

## Playback and search notes

### Playback and resolver chain

The TV tries these sources in order for each song:

1. **Local server resolver** — `GET /api/rooms/{code}/resolve/{video_id}` (TV-token auth). Uses `yt-dlp` from the CroonQueue host's network (your residential IP) and returns direct video/audio `googlevideo` URLs. Enabled when `PLAYBACK_MODE=auto` (local default); disabled when `PLAYBACK_MODE=iframe` (Render default).
2. **Public Invidious browser resolver** — the TV browser fetches `/api/v1/videos/{id}` directly from public Invidious instances that advertise API+CORS support (from `api.invidious.io/instances.json`, plus `yt.chocolatemoo53.com` / `eu.yt.chocolatemoo53.com` fallbacks). It picks H.264 MP4 ≤720p + M4A audio and plays them via the same split-stream browser player. Responses are cached in memory for 5 minutes; failed instances cool down for 30 seconds; after 2 consecutive browser-resolver failures it is disabled for that TV session. Disable entirely with `BROWSER_RESOLVER=0`.
3. **Official YouTube IFrame fallback** — if both resolvers fail, the TV uses the IFrame API. Ads are shown and embed-disabled videos (errors 101/150) are skipped with a notice.

All direct streams are played client-side by `<video>`/`<audio>`; media bytes never pass through the server. `PLAYBACK_MODE=iframe` only disables the server-side local resolver — the public Invidious browser resolver still runs on Render. On Render's datacenter IP, `yt-dlp` extraction is blocked, so `render.yaml` sets `PLAYBACK_MODE=iframe`; the browser resolver can still deliver ad-free playback when a public Invidious instance is healthy. If you want pure IFrame playback, set both `PLAYBACK_MODE=iframe` and `BROWSER_RESOLVER=0`.

Notes:

- Direct browser `fetch` to YouTube's InnerTube endpoints is blocked by CORS/Origin checks; `youtubei.js`'s own browser example uses a local proxy for this reason. Invidious works because its API returns CORS headers and resolves streams server-side, but it is a third-party dependency: instances can rate-limit, disable their API, or disappear, and they see the requested video IDs. The player always falls back to IFrame.

### Search

- **Search is server-side** via raw InnerTube WEB requests in `api/app/search.py` and a strict karaoke filter. Plain song/artist queries without a karaoke term are automatically augmented with `karaoke` (e.g. `Tattoo` → `Tattoo karaoke`) before querying YouTube, so they aren't filtered down to zero results. It needs to be verified from Render's IP before production use; the provider is isolated so it can be replaced or moved to a small Node helper if Render blocks search. Search cursor tokens are bound to a guest/host and expire after 10 minutes.

## Deploying to Render

- `render.yaml` defines a Docker web service with health check `/health`.
- The container builds `web/` with Node, then runs FastAPI/Uvicorn on `$PORT` with ``--workers 1``.
- **Keep the service single-instance.** Room state is process-local; multiple instances or workers will not share rooms.
- `render.yaml` sets `PLAYBACK_MODE=iframe` because Render's datacenter IP is blocked by YouTube for extraction. The TV still tries the public Invidious browser resolver and falls back to YouTube IFrame; set `BROWSER_RESOLVER=0` too if you want to force IFrame-only playback.
- Optional `PUBLIC_BASE_URL` env var overrides the origin used in QR codes/join links. Without it, the app derives the URL from `X-Forwarded-Proto`/`X-Forwarded-Host`.
- Render free services can spin down when idle, clearing rooms; use an always-on instance for a party if needed.
- WebSocket reconnect and close codes (`4404` room gone, `4401` expired token/PIN, `4400` bad request) are handled by the Svelte UI.

## Project structure

```text
api/app/main.py          FastAPI app, REST routes, WebSocket hub, static SPA serving, QR SVG
api/app/room_service.py  In-memory rooms, queue rotation, phase timers, TV outbox
api/app/search.py        InnerTube WEB search, parsing, karaoke filter
api/app/playback.py      yt-dlp direct stream resolver (local IP, cached, TV-auth endpoint)
api/app/models.py        Pydantic API/snapshot models
api/tests/               pytest suite (FakeSearchProvider + fake resolver)
web/src/routes/          SvelteKit pages (/, /tv/[code], /join/[code], /room/[code], /host/[code])
web/src/lib/             API/WebSocket clients, DirectPlayer split-stream player, Invidious browser resolver, favorites storage, Icon/SearchPanel components
web/vite.config.ts       SvelteKit adapter-static + dev proxy config
Dockerfile               Multi-stage static web build + Python runtime
render.yaml              Render Blueprint (Docker, single free instance)
```
