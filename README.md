# CroonQueue

A browser-based karaoke party: open it on a TV/laptop to create a room and play YouTube karaoke videos, while guests scan a QR code and use their phones to search, queue, and favorite songs. A PIN-gated host panel runs the party from another phone or laptop.

No app install required, no accounts — just a browser on the same network (or the deployed URL). CroonQueue is also installable as a PWA for home-screen launch and an offline app shell.

<p align="center">
  <img src="docs/screenshots/landing.jpg" alt="CroonQueue landing page" width="820" />
</p>

## How it works

1. **Start a room on the TV/laptop** — you get a 6-character room code, join QR/link, and host PIN.
2. **Guests join from their phones** — scan the QR, enter a display name, then search karaoke songs and add them to the queue.
3. **Host controls the show** — play/pause, skip, manage the queue, lock joins, monitor guests, and kick guests if needed.
4. **TV runs the show** — animated countdown with the singer's name, playback with auto-hiding controls, an end-of-song up-next/QR panel, and a score card with stars, confetti, and applause.

### TV room waiting screen

<p align="center">
  <img src="docs/screenshots/tv-waiting.jpg" alt="TV waiting screen with room code and QR code" width="820" />
</p>

### Countdown with first/next singer

<p align="center">
  <img src="docs/screenshots/tv-countdown.jpg" alt="TV countdown card showing first singer, progress ring, and ticking timer" width="820" />
</p>

### Guest remote

<p align="center">
  <img src="docs/screenshots/guest-remote.jpg" alt="Guest remote on a phone showing now playing and queue" width="320" />
</p>

### Host panel & guest management

<p align="center">
  <img src="docs/screenshots/host-panel.jpg" alt="Host panel with transport controls, queue, and TV display settings" width="820" />
</p>

<p align="center">
  <img src="docs/screenshots/host-guests.jpg" alt="Host guests tab with kick buttons and invite QR" width="320" />
</p>

### Score celebration

<p align="center">
  <img src="docs/screenshots/tv-score.jpg" alt="TV score card with stars, score count-up, badge, and confetti" width="820" />
</p>

## Features

- **TV room** — create a room with room code, join QR/link, host PIN, ambient desktop background, waiting-screen fullscreen toggle.
- **Guest remote** — join/leave, display name shown in the header, Home / Search / Favorites tabs, **Karaoke / Lyrics / Official MV** search modes, YouTube autocomplete suggestions, genre pills, recent searches, skeleton loading, infinite scroll, favorites saved locally (re-added in their saved search mode), per-owner duplicate prevention, configurable active-song quota per guest (default 10 including the song currently playing; unlimited in First come, first served mode), and Playing/Queued status on search and favorite buttons.
- **Rotation queue** — each singer gets a turn (up to 2 songs per turn, configurable); host-added songs get their own turn; one-time host shuffle; upcoming rotation turns are summarized on the TV waiting/up-next screens and in the host and guest queues.
- **Host panel** — Home / Search / Guests tabs (header **Leave** confirmation signs out the host panel, frees the host slot, and keeps the room/TV/guests active):
  - Home: now playing with requester, play/pause, start now, skip, stop, Mute TV/Unmute TV (synced with the TV mute state), pause/resume countdown, shuffle/clear queue, grouped upcoming turns, Recently played history with Re-queue, TV QR/lock joins/Prefer ad-free toggles, TV connection status, End room.
  - Search: add songs from the host device.
  - Guests: live guest list with queued/singing status, kick guest, clear guest sessions, invite QR/link/PIN, Queue rules card (require join approval — optional lobby where host/admin admits guests; songs per guest 1–10, songs per turn 1–5, First come first served), pending Join requests with Admit/Deny.
- **TV show flow** — waiting screen, 10-second first-song intro / 5-second between-song countdown (shortened to 5s / 3s when AI DJ countdown voice is active on an AI-DJ-capable TV) with requester mic/name, animated progress ring, ticking sound (the countdown screen stays up with a pulsing “starting” label until playback actually begins, holds for 2 seconds of playback, then fades/scales out smoothly), playback HUD with auto-hide controls (persistent fullscreen toggle available in the TV corner on every screen), TV keyboard shortcuts (Space play/pause, S skip, F fullscreen, M mute/unmute), up-next panel in the final 15 seconds (with QR join panel when the queue is empty), and 5-second score card with count-up, stars, badge, confetti, and applause/chime.
- **Shared sessions** — TV, guest, and host sessions are remembered on the home page with Resume/Leave/End room actions. Returning to home from the TV pauses playback so remotes show Paused instead of frozen Playing.
- **Native Android TV app (`android-tv/`)** - TV-only Kotlin/Compose player with configurable CroonQueue server URL, room QR/host PIN, WebSocket sync, on-device YouTube stream playback via InnerTubeX + Media3/ExoPlayer, and launch-time GitHub Release update checks with signed release APK workflow. See [`android-tv/README.md`](android-tv/README.md).
- **Super-admin panel (`/admin`)** — GitHub OAuth login restricted to the configured account (`kmcalda`). Shows live active rooms, guests, connection/session counts, host PIN/join link/host link, host invite QR (opens the host panel directly using the current PIN), now playing, queue, and history, plus admin overrides (play/pause/skip/stop/mute/clear queue), kick guest, Kick host (disconnects the host panel and rotates the host PIN), per-room Host login toggle (blocking host panel access disconnects the active host, rotates the PIN, hides host invite/PIN on the admin panel and TV, leaves admin controls working, and keeps both web TV and Android TV playback controls working via TV-token auth; re-enabling restores PIN login), and end room. All `/api/admin/*` endpoints are cookie-gated; OAuth settings come from `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `SUPER_ADMIN_SESSION_SECRET`, optional `SUPER_ADMIN_GITHUB_LOGIN` (default `kmcalda`) and `SUPER_ADMIN_GITHUB_ID`.
- **Accessible modern UI** — self-hosted Plus Jakarta Sans, reduced-motion support, native confirm dialogs, responsive mobile/tablet/TV layouts, F-key fullscreen toggle on the home and TV pages, and no framework-heavy client bundle.
- **Installable PWA** — web app manifest with regular and maskable icons plus a production service worker (skipped on `/tv/*`): network-first pages with a cached app-shell fallback, cache-first hashed `/_app/immutable/*` and font assets, network-only `/api/*`, `/ws/*`, and media streams, and an optional landing-page **Install app** button when the browser offers installation.

## Quick start

### Docker

For local settings/secrets (GitHub OAuth for `/admin`, etc.), copy `.env.example` to `.env`
(untracked by Git) and fill in the values, then run the helper script:

```powershell
Copy-Item .env.example .env
# edit .env with your local GitHub OAuth App credentials and session secret
powershell -ExecutionPolicy Bypass -File .\scripts\run-local.ps1
# open http://localhost:8000 (admin: http://localhost:8000/admin)
```

Or run Docker manually with the env file:

```powershell
docker build -t croonqueue .
docker run --rm -p 8000:8000 --env-file .env croonqueue
```

Without a `.env`, the existing defaults work:

```powershell
docker run --rm -p 8000:8000 croonqueue
```

Local GitHub OAuth App callback URL: `http://localhost:8000/api/admin/auth/github/callback`. Never commit `.env`; `.env.example` is the tracked template.

### Split dev servers

Backend:

```powershell
cd api
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Frontend (Vite proxies `/api`, `/ws`, `/health` to port 8000):

```powershell
cd web
npm.cmd install
npm.cmd run dev
# open http://localhost:5173
```

On Windows, `npm.ps1` is blocked by execution policy — use `npm.cmd`/`npx.cmd`. If Python is not installed, run backend tests through Docker (see [`DEVELOPMENT.md`](DEVELOPMENT.md)).

### Run on your LAN (phone access)

Phones need the host machine’s LAN address, not `localhost`:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-lan.ps1
```

The script detects the active LAN IPv4 address, builds/starts the container with `PUBLIC_BASE_URL=http://<LAN-IP>:8000`, and prints the URL to open on the TV/laptop. Pass `-NoBuild` to reuse the current local image. Phones must be on the same Wi-Fi/LAN and Windows Firewall must allow port 8000.

Manual equivalent:

```powershell
docker run --rm -p 8000:8000 -e PUBLIC_BASE_URL="http://<LAN-IP>:8000" croonqueue
```

## Using a room

1. Open the URL on the TV/laptop and click **Start a karaoke room** (or resume an active TV session from the home page).
2. The TV shows the room code, QR, join link, host PIN, and host panel link.
3. Guests scan the QR or open `/join/<CODE>`, enter a name, then search, favorite, and add songs.
4. Open `/host/<CODE>` on the host device and enter the PIN shown on the TV.
5. Tap **Tap to enable sound** on the TV once — browsers require a user gesture before audio can play. Sound effects and countdown ticks use the same unlock.
6. The first queued song starts after the 10-second countdown (5 seconds when AI DJ countdown voice is active on an AI-DJ-capable TV); between songs the countdown is 5 seconds after the score card (3 seconds with AI DJ countdown voice). Playback controls appear on hover/tap and auto-hide; fullscreen is available from the waiting screen and playback controls.

### Good to know

- **Leaving the TV page** (back to home) pauses the current song and updates remotes to **Paused**. Use **Resume TV room** on home to return; Play is available when paused.
- **Ending a room** is available from the home active-session card or the host panel. Guests and the TV are disconnected and sent back to join/home.
- **Kicking a guest** from the host Guests tab removes their session and queued songs and disconnects their phone.
- **Stopping playback** clears the current song but keeps the queued songs. The TV waiting screen then shows a **Queue ready** card in place of the “Scan. Pick a song. Start singing.” headline, with scrolling song titles and a **Play queued songs** button (or Host panel’s Start now) to start the queue again.
- **Rooms are in-memory** — a server restart, deploy, or Render free-tier spin-down clears rooms. The UI handles this by showing room-unavailable / returning guests to join. Rooms with no connected TV, guest, or host clients are automatically removed after 2 hours by default (`ROOM_IDLE_TIMEOUT_SECONDS=7200`; set to `0` to disable).
- **AI DJ (Host/Admin controls)** - enable the room master switch, then choose provider (`Device Voice (Offline)`, `Fish Audio S3 Pro (Free)` default, `Gemini TTS`, `Cloudflare Aura-2`, `Edge TTS (Neural)`, or `Auto`), language (`Tagalog/Taglish` default / `English`), DJ style (`Random` default, or `Sarcastic` / `Hype` / `Chill` / `Roast`; `Random` resolves deterministically per room, phase, and song so prewarmed clips match playback), voice gender, and phases (`Both`, `Countdown only`, `Score only`). Android TV plays Device Voice with local Android TTS and server clips for online providers (Gemini/Cloudflare/Edge/Fish) via the TV-token `/dj/{id}.{wav|mp3}` endpoint; Fish Audio uses the Fish REST API (`FISH_API_KEY`, optional `AI_DJ_FISH_MODEL` default `s3-pro-free`, built-in public female `Lively Filipino` and male `Jogie` voices selected for Taglish, optional `AI_DJ_FISH_VOICE_ID` shared override or gender-specific `AI_DJ_FISH_VOICE_ID_FEMALE` / `AI_DJ_FISH_VOICE_ID_MALE` overrides; 128 kbps MP3; phase-aware natural-language `[style]` cue prefixes (separate countdown/score directions), `<emphasis>` tags around punch words like `talaga`/`grabe`/`solid`/`bongga`, and small prosody speed differences; Taglish templates include explicit `[[chuckle]]`/`[[laugh]]`/`[[sigh]]`/`[[gasp]]`/`[[short-pause]]`/`[[long-pause]]`/`[[emphasis:word]]` markers rendered only for Fish (`[chuckling]`/`[laughing]`/`[sighing]`/`[gasping]`/`[break]`/`[long-break]`/`<emphasis>`) and Gemini (`<chuckle>`/`<laugh>`/`<sigh>`/`<gasp>`/`<short pause>`/`<long pause>`/CAPS), while stored announcement text and Device/Edge/Cloudflare stay clean; Fish and Gemini also render Taglish `koro` → `chorus` and `talento` → `talent` (including emphasized marker arguments); pronunciation dictionary aliases `galing` praise uses to `GA-ling` without touching `galingan`; bounded transient retries and a 60s rate-limit cooldown that keeps the room's AI DJ enabled; `s3-pro-free` is fair-use testing/prototyping tier and was listed through Dec 31, 2026); Edge TTS uses Microsoft Edge's online neural voices through the unofficial `edge-tts` library (no key, enabled by default, `EDGE_TTS_ENABLED=0` disables; 24 kHz 96 kbps MP3; bounded retries for transient failures and a 60s rate-limit cooldown that keeps the room's AI DJ enabled; `fil-PH` Blessica/Angelo for Taglish, `en-US` Ava/Andrew Multilingual for English, style mapped to pace with a shared `-8Hz` pitch) and is a manual online provider with no automatic fallback; web TV plays server clips via a TV-token blob audio fetch and Device Voice through the browser Web Speech API when loaded voices exist (`web/src/lib/aiDj.ts`). On web TV, browser TTS depends on OS/browser voices (not guaranteed on smart TV browsers; `device_tts_taglish` requires a `fil-PH`/`fil`/`tl`/`en-PH` voice, otherwise Taglish Device Voice is skipped with standard timers rather than read in an English accent), and announcements wait for the **Tap to enable sound** gesture; when browser voices are unavailable, Device Voice announcements are skipped and standard countdown timers remain. Web TV score effects use 70% volume under AI DJ and show “DJ is judging…” while the score announcement plays, matching Android. Explicit Gemini quota exhaustion temporarily uses Cloudflare (English) and Cloudflare exhaustion temporarily uses Gemini without changing the selected provider; Device Voice is manual-only and never an automatic fallback. If all online providers for the room are exhausted/unavailable, AI DJ turns its master switch off automatically. On DJ phases the countdown is pre-held at full duration while the announcement generates/downloads and the DJ speaks first, then starts normally after `dj_state finished` (or skipped; generation wait max 35s plus a 10s TV-start grace once the announcement is ready, bounded hold max 25s, with late starts ignored). Fish has a 30s per-request synthesis timeout so slow live clips can finish; score/next clips prewarm during the last 60s of playback. All TV clients report `dj_state` started/finished, and announcement templates rotate by song sequence so consecutive songs don’t repeat. AI DJ score reactions are generic and omit the singer name, numeric score, points, and stars.
- **Playback** uses the official YouTube IFrame player first when **Prefer ad-free** is off (`IFRAME_FIRST=1`; ads/YouTube UI may appear; captions are best-effort suppressed because YouTube controls iframe captions). Hosts can optionally enable **Require join approval** so new guests wait on a lobby screen until the host or admin admits them. **Prefer ad-free** is on by default for new rooms, and hosts can turn it off in the host panel TV display settings; when enabled, the TV tries direct playback first for every song (falling back to YouTube if needed). The app pre-checks embeddability via YouTube oEmbed; confirmed embed-disabled videos skip the iframe and go straight to direct playback, and the next queued song is prefetched/pre-warmed when it is non-embeddable (or always when Prefer ad-free is enabled). For direct playback (non-embeddable videos, Prefer ad-free, or `IFRAME_FIRST=0`), the TV also resolves the countdown song and silently preloads/pre-buffers it in `DirectPlayer` during `INTRO`/`NEXT` (paused, muted, callbacks suppressed) so `PLAYBACK` resumes the prepared media immediately without resolving again; embeddable iframe-first videos keep the normal iframe flow. If YouTube reports embedding is blocked (errors 101/150), the TV retries direct playback: on local/LAN runs (`PLAYBACK_MODE=auto`, default) it first uses the local server's yt-dlp resolver (fast direct googlevideo streams from the host's IP), then the public Invidious/Piped resolver and server relay (1080p cap, same-quality source retry and one 720p error retry) as needed, instead of skipping. On Render (`PLAYBACK_MODE=iframe`) server extraction is off, so the browser-probed Invidious proxy URLs + relay are used. The relay only fetches resolver metadata; video/audio bytes still load directly in the TV browser (from googlevideo or a public Invidious proxy).

## Troubleshooting

- **Phone can’t reach the TV URL** — ensure both are on the same Wi-Fi/LAN, use the LAN URL printed by `run-lan.ps1`, and allow TCP port 8000 through Windows Firewall. Guest networks with AP/client isolation block phone-to-PC connections.
- **No sound on TV** — click **Tap to enable sound** once; browsers block autoplay audio before a user gesture.
- **Video won’t play** — if embedding is blocked (101/150), the TV automatically retries through the public resolver; if that also fails it is skipped with a notice.
- **Room disappeared** — the server restarted or the room was ended; start a new room.

## Deploying to Render

`render.yaml` defines a single Docker web service with health check `/health` and `PLAYBACK_MODE=iframe` (Render's datacenter IP is blocked for server-side yt-dlp extraction), `IFRAME_FIRST=1` (YouTube IFrame first when Prefer ad-free is off), and the public Invidious/Piped resolver + metadata relay enabled. Because **Prefer ad-free** defaults on, new rooms try the browser resolvers/relay first for every song and fall back to YouTube iframe; when Prefer ad-free is off, iframe is tried first and the resolvers/relay serve as the embed-blocked fallback. Keep the service single-instance and one worker; room state is process-local. Optional `PUBLIC_BASE_URL` overrides the origin used in QR/join links and the GitHub OAuth callback (`/api/admin/auth/github/callback`). `ROOM_IDLE_TIMEOUT_SECONDS` controls how long a room with no connected TV, guest, or host clients is kept before automatic removal (default `7200`, `0` disables). For the `/admin` panel, create a GitHub OAuth App with that callback URL and set `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET`, `SUPER_ADMIN_SESSION_SECRET` (long random string), and optionally `SUPER_ADMIN_GITHUB_LOGIN` (default `kmcalda`) / `SUPER_ADMIN_GITHUB_ID`. Manual environment variables in Render work without changing `render.yaml`; if syncing the Blueprint, declare secrets with `sync: false` and `generateValue: true` as appropriate.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for resolver details and deployment constraints.

## Development & documentation

- [`DEVELOPMENT.md`](DEVELOPMENT.md) — local setup, commands, tests, conventions, environment variables
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — runtime design, phases, snapshots, WebSocket/REST APIs, playback/search internals
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) — dependency and font license notices

## License

MIT © 2026 kmcalda — see [`LICENSE`](LICENSE).
#   f e r r o d e s k  
 