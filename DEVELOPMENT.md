# Development

Developer workflow for CroonQueue. For runtime design and internals, see [`ARCHITECTURE.md`](ARCHITECTURE.md). For the end-user guide, see [`README.md`](README.md).

## Requirements

- Node.js 20+ (tested with Node 26; Docker image uses `node:24-slim`)
- Python 3.12 for a native backend, or Docker
- Windows note: `npm.ps1` is blocked by execution policy on this machine — use `npm.cmd` and `npx.cmd`.

## Quick start

### Docker (recommended)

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

Frontend (Vite proxies `/api`, `/ws`, and `/health` to port 8000):

```powershell
cd web
npm.cmd install
npm.cmd run dev
# open http://localhost:5173
```

### LAN / phone access

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-lan.ps1
```

The script finds the active LAN IPv4 address, builds/starts the `croonqueue` container with `PUBLIC_BASE_URL=http://<LAN-IP>:8000`, and prints the LAN URL. Phones must be on the same Wi-Fi/LAN and Windows Firewall must allow port 8000.

Manual equivalent:

```powershell
docker build -t croonqueue .
docker run --rm -p 8000:8000 -e PUBLIC_BASE_URL="http://<LAN-IP>:8000" croonqueue
```

## Verification

Frontend:

```powershell
cd web
npm.cmd run check
npm.cmd run build
```

Backend tests (Docker when Python is not installed locally):

```powershell
docker run --rm -v "C:\Users\kcalda\Downloads\croonqueue\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q"
```

The suite uses a deterministic fake search provider and fake resolver. It covers rotation, auth/limits, phases/player events, cursors/filtering, host guest list/kick, close-room auth, TV pause, API routes, WebSocket auth/snapshots, static/SPA fallback, direct resolver selection, and IFrame-mode disabling.

Live yt-dlp smoke test (opt-in):

```powershell
docker run --rm -e CROONQUEUE_LIVE_TEST=1 -v "C:\Users\kcalda\Downloads\croonqueue\api:/app" -w /app python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && pytest -q tests/test_playback.py"
```

## Environment variables

| Variable | Purpose |
| --- | --- |
| `PORT` | Uvicorn port (default `8000`; Render sets it automatically) |
| `PUBLIC_BASE_URL` | Origin used for QR/join links, e.g. `http://192.168.1.20:8000`. If unset, derived from forwarded headers/request URL. |
| `PLAYBACK_MODE` | `auto` (local default) enables the server-side yt-dlp resolver; `iframe` disables only the server resolver. Public browser Invidious/Piped resolution remains controlled by `BROWSER_RESOLVER`. |
| `BROWSER_RESOLVER` | Set to `0` to disable the public Invidious/Piped browser resolvers (and relay) and force IFrame-only fallback. |
| `PUBLIC_RELAY` | Default on (`1`). Enables the TV-token `/resolve-public/{video_id}` server-side metadata relay for public Invidious/Piped resolvers, including media preflight and Invidious `?local=true` proxy fallback when direct URLs return 403. Set to `0` to disable only the relay. |
| `CROONQUEUE_LIVE_TEST` | Set to `1` to run the opt-in live yt-dlp smoke test. |

## Frontend conventions

- SvelteKit 3 + Svelte 5 runes, Vite 8, `@sveltejs/adapter-static` (SPA output with `200.html` fallback).
- Path alias `#lib/*` is defined in both `web/package.json` `imports` and `web/tsconfig.json` `paths`; keep them in sync.
- Browser baseline: **Baseline 2024**. The `modern-web-guidance` skill/CLI can search/retrieve relevant guidance and run `legacy-scan web/src` before editing HTML/CSS/client JS.
- Typography: self-hosted Plus Jakarta Sans variable WOFF2 (`web/static/fonts/plus-jakarta-sans-latin-wght-normal-5.3.1.woff2`) with OFL license alongside it, preloaded in `web/src/app.html`.
- Shared components live in `web/src/lib/components/`: `AmbientBackground`, `ConfirmDialog` (native `<dialog>`), `Icon`, `Marquee` (overflow-only), `SearchPanel`, `ConfettiBurst`.
- Client helpers live in `web/src/lib/`: `api.ts`, `ws.ts`, `session.ts` (TV/guest/host tokens), `favorites.ts`, `scoreSounds.ts` (Web Audio), `directPlayer.ts`, `invidious.ts`, `youtube.ts`, `format.ts`.
- Use `AbortSignal.timeout` for timeout fetches, native `<dialog>` for destructive confirmations, and respect `prefers-reduced-motion`.

## Backend conventions

- FastAPI app in `api/app/main.py`; `RoomService` in `api/app/room_service.py` is the single source of truth. Rooms are in memory.
- Run Uvicorn with **one worker**; multiple workers/instances would split room state.
- All state-changing host commands and TV events broadcast snapshots through `Hub`.
- Auth headers: `X-Host-Pin` (host), `X-Guest-Token` or `Authorization: Bearer` (guest), `X-TV-Token` (TV).
- Host-only data (guest list) must only be populated by `snapshot_for(..., host=True)`; never expose guest tokens or `owner_guest_id` to clients.

## Making common changes

- **Search UI / suggestions / genres / favorites:** `web/src/lib/components/SearchPanel.svelte` and `web/src/routes/room/[code]/+page.svelte`.
- **TV player / countdown / score effects / HUD:** `web/src/routes/tv/[code]/+page.svelte`, `web/src/lib/components/ConfettiBurst.svelte`, `web/src/lib/scoreSounds.ts`, `web/src/app.css`.
- **Host controls / guests / tabs:** `web/src/routes/host/[code]/+page.svelte`.
- **Home active sessions:** `web/src/routes/+page.svelte`, `web/src/lib/session.ts`.
- **Queue rotation / phases / commands:** `api/app/room_service.py`.
- **Playback resolver:** `api/app/playback.py`, `web/src/lib/publicResolver.ts`, `web/src/lib/invidious.ts`, `web/src/lib/piped.ts`, and `web/src/lib/directPlayer.ts`.
- **Search provider/filter:** `api/app/search.py`.

## Project structure

```text
api/app/main.py          FastAPI app, REST routes, WebSocket hub, static SPA serving, QR SVG
api/app/room_service.py  In-memory rooms, rotation, phase timers, scores, TV outbox
api/app/search.py        InnerTube WEB search, parsing, Karaoke/Lyrics/Official MV filters
api/app/playback.py      yt-dlp direct stream resolver (local IP, cached, TV-auth endpoint)
api/app/public_resolve.py Server-side public Invidious/Piped metadata relay + media preflight/proxy fallback
api/app/models.py        Pydantic API/snapshot models
api/tests/               pytest suite (FakeSearchProvider + fake resolver)
web/src/routes/          SvelteKit pages (/, /tv/[code], /join/[code], /room/[code], /host/[code])
web/src/lib/             API/ws/session helpers, players, components, icons, sounds
web/static/fonts/        Plus Jakarta Sans WOFF2 + OFL license
web/static/audio/        Score applause/chime and countdown tick audio
docs/screenshots/        README screenshots
static/                  Branding source assets (runtime copies in web/static/)
scripts/run-lan.ps1      LAN Docker build/run helper
Dockerfile               Multi-stage static web build + Python runtime
render.yaml              Render Blueprint (Docker, single free instance)
```

## License and notices

CroonQueue is MIT-licensed (`LICENSE`). Dependency and font notices are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
