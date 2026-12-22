# Architecture

Runtime design and internals for CroonQueue. Developer setup and conventions are in [`DEVELOPMENT.md`](DEVELOPMENT.md); the user guide is in [`README.md`](README.md).

## Overview

```text
TV browser (/tv/[code])  ──WS/REST──┐
Guest phone (/room/[code]) ─WS/REST──┼── FastAPI (single Uvicorn worker)
Host phone (/host/[code])  ─WS/REST──┘        │
                                              ├── RoomService (in-memory rooms)
                                              ├── Hub (WebSocket connections/outbox)
                                              ├── SearchProvider (InnerTube WEB)
                                              └── PlaybackResolver (yt-dlp, optional)
Static SvelteKit SPA build served by FastAPI from web/build
```

- Frontend is a SvelteKit 3 / Svelte 5 static SPA (`adapter-static`, `200.html` fallback), built into `web/build` and served by FastAPI on the same origin as the API/WebSockets.
- State lives in process memory in `RoomService`; the server is deployed as a single instance/worker. A restart/deploy clears rooms.
- TV, guests, and host share one room snapshot stream; host/session-specific visibility is computed server-side.

## Room lifecycle and state

- `POST /api/rooms` creates a room with a 6-character code, random 6-digit host PIN, and TV token. The TV token is stored in browser `localStorage` (`croonqueue.tv.<CODE>` + `croonqueue.tv.last`).
- Guests join with a display name and receive a guest token (`croonqueue.guest.<CODE>` + `croonqueue.guest.last`). Host PIN is stored as `croonqueue.host.<CODE>` + `croonqueue.host.last`.
- Home validates saved TV/guest/host sessions and offers Resume plus End room / Leave room actions. Ending a room removes it from memory and closes connected clients; stale tokens are cleared on 404/401.
- Limits: 20 guests, 100 total queue items; configurable `guest_song_limit` 1-10 (default 10 active songs per guest, queued plus currently playing) and `songs_per_turn` 1–5 (default 2). `first_come_first_served` disables the per-guest quota and rotation grouping so the queue plays in add order (FIFO); host-added songs are mixed into FIFO too, while duplicate checks remain per owner.
- Duplicate active songs are rejected per owner (`owner_guest_id` / host group) with 409; different guests may queue the same video for their own turn. Queue snapshots expose `owned_by_viewer`, never `owner_guest_id`.
- Rotation groups songs by owner with up to 2 songs per turn; host-added songs form their own group. Rotation re-sequences on add/remove unless a one-time host shuffle set `rotation_locked`.
- Kicking a guest removes their session and queued songs; if they own `now_playing`, the next queued singer starts in `INTRO` or the room returns to `IDLE`. Clear guests removes all guest sessions. Stop clears `now_playing` but keeps upcoming songs.

## Phases and timers

`RoomService.tick()` runs every 250ms from the FastAPI lifespan ticker using a monotonic clock.

1. `IDLE` — waiting screen. First queued song auto-starts in `INTRO`.
2. `INTRO` (10s, or 5s when AI DJ countdown voice is active on an AI-DJ-capable TV) — first singer countdown; TV shows requester, audio/image, ticking, progress ring.
3. `PLAYBACK` — TV plays the song; progress comes from TV player reports.
4. `SCORE` (5s) — natural song end; random fun weighted 1–100 score, 3 stars ≥85, 2 ≥55, else 1. TV shows count-up, stars, badge, confetti, applause/chime.
5. `NEXT` (5s, or 3s when AI DJ countdown voice is active) — next-singer countdown, then `PLAYBACK`. Skip skips `SCORE` but still runs `INTRO`; Stop returns to `IDLE`.

- On DJ phases (`INTRO`/`NEXT`/`SCORE` when enabled for the active TV) the phase starts with the countdown pre-held at its full value (`countdown_deadline=None`, snapshot `countdown_waiting_for_dj=true`) until the TV reports `dj_state finished` (or skipped/failed, the wait timeout expires, the TV disconnects, or AI DJ auto-disables on exhausted quota), then starts the full countdown. The wait timeout allows up to 12s for announcement generation while no announcement exists, then a fresh 6s TV-start grace measured from when the announcement becomes ready; late synthesis results and late `dj_state started` reports after the wait releases are ignored so the clip cannot fire mid-countdown or freeze a running timer, and a synthesis failure releases the wait immediately so the countdown starts without sitting silently paused. Angular/web TV displays server countdown values; Android's local countdown clock pauses and locks to the full server value while `countdown_waiting_for_dj` is true so it cannot tick ahead before DJ speech starts. While speaking, the hold is bounded by `DJ_HOLD_MAX_SECONDS=10s`. Online provider fallback: explicit Gemini uses Cloudflare when blocked and English is selected; explicit Cloudflare uses Gemini; the room's selected provider value is unchanged and resumes automatically after UTC-midnight quota reset. Edge (`edge-tts` unofficial Microsoft Edge neural voices; no key; 24 kHz 96 kbps MP3 stream; bounded transient-failure retries and a 60s rate-limit cooldown that does not disable the room's AI DJ; `EDGE_TTS_ENABLED=0` disables; Ava/Andrew Multilingual English and Blessica/Angelo Taglish to match Edge browser picks) is explicit/manual with no automatic fallback; Device Voice is never an automatic fallback; when no online provider remains, AI DJ auto-disables. Announcement templates are chosen deterministically by `build_announcement_text(..., sequence=song.added_order)`, rotating by style/language(score tier) offset plus the song's `added_order` so consecutive songs don't repeat and prewarmed online clips keep matching their text. Shortened timers require the active TV to report AI DJ capability over its WebSocket (`ai_dj=1` for server clips; `device_tts=1` for English Device Voice local/browser TTS; `device_tts_taglish=1` for Taglish, which web TV only reports when a `fil`/`tl`/`en-PH` voice exists). Web TV reports capabilities over WS once browser speech voices load; without a matching voice, that language uses standard timers and skips the announcement.

Countdown state includes `countdown_seconds` and `countdown_total`; pausing stores remaining time and clears the deadline, resuming sets a new deadline. Leaving the TV page calls `POST /api/rooms/{code}/tv/pause`, which sets `PLAYBACK` to `PAUSED` and broadcasts so remotes do not stay frozen on “Playing”.

## Snapshots

`RoomSnapshot` (Pydantic) includes:

- `code`, `now_playing`, `queue`, `rotation_turns` (contiguous same-singer runs with public `singer`/`count`/`song_ids`, never owner IDs), `muted`, `settings` (`qr_visible`, `joins_locked`, `ad_free`, `guest_song_limit`, `songs_per_turn`, `first_come_first_served`), plus host-only `history` (newest first, max 50: completed/skipped/stopped/failed with score when scored)
- `guest_count`, `max_guests`, `tv_connected`
- `guests` — **host only** (`id`, `name`, `queued`, `singing`); `null` for guest/TV snapshots
- `can_skip`, `playback`, `playback_position_ms`, `playback_duration_ms`
- `guest_is_singing`, `guest_songs_ahead`, `guest_name` (viewer's own name for guest snapshots)
- `phase`, `countdown_seconds`, `countdown_total`, `countdown_paused`, `countdown_waiting_for_dj`
- `score`, `score_stars`, `playback_error`, `notice`

`Hub.send_client` enriches every WebSocket snapshot with live `tv_connected` computed from active TV connections. When a TV socket disconnects, the hub broadcasts a snapshot so host/guest UIs update immediately.

## Authentication and close codes

- Host: `X-Host-Pin` header (or `?pin=`).
- Guest: `X-Guest-Token` header or `Authorization: Bearer <token>`.
- TV: `X-TV-Token` header.
- Super admin: GitHub OAuth Authorization Code flow (`/api/admin/auth/github/start` → `/api/admin/auth/github/callback`) verifies the GitHub account against `SUPER_ADMIN_GITHUB_LOGIN` (default `kmcalda`) and optional `SUPER_ADMIN_GITHUB_ID`, then sets an HMAC-signed HttpOnly `croonqueue_admin` cookie (`SUPER_ADMIN_SESSION_SECRET`, default 12h TTL). OAuth state is checked via short-lived `croonqueue_admin_state` cookie. Missing OAuth env vars disable admin endpoints (`503`) and report `enabled: false` from `/api/admin/me`.
- Room close (`DELETE /api/rooms/{code}`) accepts either a valid TV token or valid host PIN. `Hub.close_room` removes and pops room connections immediately and closes sockets concurrently in a background task, so `DELETE` returns `204` without waiting on WebSocket close-handshake timeouts. Before closing (`4404`), it sends each client `{"type": "room_closed", "reason": "Room ended"}`; `RoomSocket` treats that as fatal `4404` so clients disconnect reliably even when the proxy delays close frames.
- Host panel: only one host WebSocket is active per room; a second host connection is rejected (error message, close `4409`) without disconnecting the current host. TV/host snapshots include `host_pin` (guest snapshots have `host_pin: null`); while a host connection is active TV hides the PIN and shows “Host panel active” instead. When the host disconnects, the hub broadcasts a snapshot so TV shows the PIN again. Admin `DELETE /api/admin/rooms/{code}/host` disconnects the host socket (`4401`) and rotates the host PIN.
- WebSocket close codes: `4404` room gone, `4401` expired/invalid token, kicked guest, or host session revoked, `4409` host panel already active, `4400` bad request/unknown role. Guest fatal `4404` redirects to join missing; kicked guest (`4401`) is sent back to join and their token is cleared.

## REST API

Room/session:

- `POST /api/rooms` — create room (`code`, `tv_token`, `host_pin`, snapshot)
- `GET /api/rooms/{code}` — snapshot (optional guest token personalizes it)
- `DELETE /api/rooms/{code}` — close room (TV token or host PIN)
- `POST /api/rooms/{code}/join` — join as guest (or `{status:"pending", request_id, name}` when `settings.strict_join` is on)
- `GET /api/rooms/{code}/join-requests/{request_id}` — poll pending request (`pending`/`approved`/`denied`/`expired`)
- `DELETE /api/rooms/{code}/join-requests/{request_id}` — cancel a pending request
- `DELETE /api/rooms/{code}/guest` — leave as guest
- `GET /api/rooms/{code}/qr.svg` — join QR SVG

Guest:

- `GET /api/rooms/{code}/search?q=&cursor=` — search (10/min)
- `GET /api/rooms/{code}/suggest?q=` — suggestions (60/min)
- `POST /api/rooms/{code}/queue` — queue video
- `DELETE /api/rooms/{code}/queue/{item_id}` — remove own song
- `POST /api/rooms/{code}/skip` — skip own song

Host:

- `GET /api/rooms/{code}/host/state` — `HostState` (snapshot, host PIN, join URL, TV connected, playback mode flags)
- `GET /api/rooms/{code}/host/search` — host search (60/min)
- `GET /api/rooms/{code}/host/suggest` — host suggestions (120/min)
- `POST /api/rooms/{code}/host/queue` — host queue song
- `POST /api/rooms/{code}/host/command` — play/pause/continue/skip/stop/remove/clear_queue/shuffle/set_qr/set_lock/set_strict_join/set_ad_free/set_song_limit/set_songs_per_turn/set_first_come_first_served/set_muted/clear_guests/pause_countdown
- `DELETE /api/rooms/{code}/host/guests/{guest_id}` — kick guest
- `POST /api/rooms/{code}/join-requests/{request_id}/approve` — admit pending guest (creates guest, emits guest_joined)
- `POST /api/rooms/{code}/join-requests/{request_id}/deny` — deny pending guest

TV:

- `GET /api/rooms/{code}/tv/state` — `HostState` for TV
- `POST /api/rooms/{code}/tv/pause` — pause room when TV leaves playback (idempotent)
- `GET /api/rooms/{code}/resolve/{video_id}` — direct stream resolution (TV token, local resolver)

Super admin (signed admin cookie required; `503` when OAuth env is missing):

- `GET /api/admin/me` — enabled/authenticated state, login and GitHub ID
- `GET /api/admin/auth/github/start` / `GET /api/admin/auth/github/callback` / `POST /api/admin/auth/logout`
- `GET /api/admin/overview` — totals + active room summaries with host/TV/guest WebSocket connection counts
- `GET /api/admin/rooms/{code}` — room detail (host snapshot + history, host PIN, join URL, guests with connected status, connection counts)
- `POST /api/admin/rooms/{code}/command` — host commands without host PIN (play/pause/skip/stop/set_muted/clear_queue/etc.)
- `DELETE /api/admin/rooms/{code}/guests/{guest_id}` — kick guest
- `POST /api/admin/rooms/{code}/join-requests/{request_id}/approve|deny` — admit/deny pending join request
- `DELETE /api/admin/rooms/{code}/host` — kick host panel, disconnect it (`4401`), rotate host PIN, return updated detail
- `DELETE /api/admin/rooms/{code}` — end room and disconnect all clients

## WebSocket protocol

Endpoint: `/ws/rooms/{code}?role=guest|host|tv&token=...`

Server → client:

- `snapshot` — personalized room snapshot
- `activity` — ephemeral notification event for TV/host sockets (`id`, `kind`: `guest_joined` | `song_added`, `message`, `actor`, optional `title`); sent on successful joins and queue adds, never replayed
- `room_closed` — sent to all connected clients just before a room is deleted (`reason`), handled as fatal `4404` so guests immediately leave the room
- `sync` — sent to a reconnecting TV mid-song (`phase`, `playback`, `video_id`, `position_ms`)
- `command` — TV playback commands (`play`, `pause`, `stop`, etc.; drained from `room.outbox`)

Client → server (TV only):

- `player_state` — `state`, `video_id`, `position_ms`, `duration_ms`
- `ended` — current video ended
- `player_error` — playback error (skips with notice)
- `ping`/`pong`

## Playback resolver chain

The TV tries sources in order:

1. **Local server resolver** — `GET /api/rooms/{code}/resolve/{video_id}` (TV-token auth). `api/app/playback.py` uses `yt-dlp` from the host's residential IP, caches URLs for 10 min, excludes HLS/m3u8/fragmented formats, and selects direct-http H.264 MP4 ≤1080p video-only + M4A audio-only. Enabled by `PLAYBACK_MODE=auto`; disabled by `PLAYBACK_MODE=iframe`. After 2 consecutive server-direct failures it is disabled for that TV session.
2. **Public browser resolvers** — `web/src/lib/publicResolver.ts` races Invidious (`web/src/lib/invidious.ts`) and Piped (`web/src/lib/piped.ts`) concurrently with per-instance timeouts (5s), per-provider raw metadata caches (5 min), and per-instance 30s cooldowns:
   - Invidious: known instances (`yt.chocolatemoo53.com` / `eu.yt.chocolatemoo53.com`) are tried immediately while `api.invidious.io/instances.json` discovery merges in the background; fetches `?local=true` metadata, probes the selected `/videoplayback` proxy URLs from the browser with a tiny Range request before returning them (Range-capable, full-length streaming with CORS; companion SABR can stop serving after ~60s, and direct googlevideo URLs may be blocked by ORB/403), and parses `adaptiveFormats` (string `qualityLabel`) into H.264 MP4 ≤1080p (default cap; `maxHeight` lowers it for retries) + M4A.
   - Piped: curated public instances (`api.piped.private.coffee`, `pipedapi.ducks.party`) parsed from `videoStreams`/`audioStreams`; prefers adaptive MP4 ≤1080p + M4A, supports muxed MP4 streams (e.g. 360p itag 18) as a fallback when no adaptive pair is available. Rejects HLS/LBRY placeholder streams.
   - All instances within a provider are attempted concurrently; provider results are compared by quality (adaptive > muxed, then resolution). After a lower-quality result arrives, `publicResolver` waits up to 1.2s for the other provider; a top 1080p adaptive result settles immediately. The browser resolver is **not** disabled for the whole TV session on failure — failed instances cool down and the next song tries again.
   - Controlled by `BROWSER_RESOLVER` (default on; `0` forces IFrame-only). Runs on Render as well.
3. **Server-relayed public resolver metadata** — when `PUBLIC_RELAY` is enabled (default) and `browser_resolver` is on, the TV races a same-origin TV-token request `GET /api/rooms/{code}/resolve-public/{video_id}?maxHeight=&force=` alongside the browser providers. `api/app/public_resolve.py`'s `PublicResolver` fetches metadata JSON from allowlisted public Invidious/Piped instances server-side (`httpx`, 5s timeout, per-instance 30s cooldowns, raw metadata cache 5m cleared by `force`), applies the same format/quality/muxed selection rules, prefers Invidious `?local=true` `/videoplayback` proxy metadata, falls back to direct googlevideo metadata and then companion `/companion/sabr-segment` rewriting when earlier sources are unreachable, and preflights selected media URLs with a tiny `Range: bytes=0-1023` request; those media URLs still load directly in the TV browser. Returns normalized streams + `provider`/`instance`/`height`/`muxed`/`proxied`. Embed-blocked fallback resolves through the browser resolver first (Invidious proxy URLs probed from the browser, relay fallback); after a direct media error, the TV retries at the same quality through the other resolution path, then retries once at 720p via the relay and once via the browser resolver before falling back to IFrame or reporting an error (there is no 480/360 ladder or proactive low-buffer downgrade; a 720p retry is per-video and does not permanently lower the session quality). TV state exposes `public_relay` and `iframe_first`; `PUBLIC_RELAY=0` disables only the relay.
4. **Official YouTube IFrame API** — loaded lazily; primary player when `IFRAME_FIRST=1` (default on this branch); ads/YouTube UI remain. `api/app/embeddable.py` caches YouTube oEmbed results (6h; 200 embeddable, 401/403/404/410 not embeddable, transient errors unknown) behind TV-token `GET /api/rooms/{code}/embeddable/{video_id}`, stored as `embeddable` on snapshot `QueueItem`s. TV probes `now_playing` during countdown/queueing and skips the iframe straight to direct playback when confirmed non-embeddable; unknown/embeddable stays iframe-first with the 101/150 fallback safety net. Hosts can toggle `settings.ad_free` (`set_ad_free` command, “Prefer ad-free” in TV display settings) to make the TV try direct playback first for every song and fall back to iframe on direct failure. While a song is playing or counting down, the TV prefetches the next queued song (`POST /api/rooms/{code}/prefetch/{video_id}`, fire-and-forget, 750ms debounce, 3 min dedupe), and when the countdown song will use the direct engine (known non-embeddable or ad-free enabled; also when `IFRAME_FIRST=0`) it resolves that song early via the same server/browser/relay resolver chain and silently preloads it into `DirectPlayer` (paused, muted, suppressed callbacks) so `PLAYBACK` resumes the pre-buffered media without re-resolving; embeddable iframe-first videos do not preload direct media and stay on the iframe flow. The server coalesces in-flight room/video prefetches, checks embeddability, and only warms the local yt-dlp resolver or public relay resolver if non-embeddable and still current/next in the room; on Render (server direct off), TV also warms its browser public resolver for non-embeddable next songs. If the IFrame reports embed-blocked errors (`101`/`150`), the TV clears resolver caches and retries direct playback: the local server resolver first when `PLAYBACK_MODE=auto` (local/LAN), otherwise the browser public resolver (probed Invidious proxy URLs) with relay fallback, at 1080p (then 720p on a direct error) before skipping with a notice. When `IFRAME_FIRST=0`, the old direct-first flow applies.

Both direct resolvers feed `web/src/lib/directPlayer.ts`: video-only muted in `<video>` + audio in `<audio>` (clocks synced), or a single unmuted `<video>` for muxed streams. Sync is stall-aware: a ~1.5s startup buffer grace avoids pausing audio on a brief initial hiccup, then when either stream stalls the other element pauses after ~800ms and reports `LOADING` (brief hiccups below that don't flash the buffering overlay), small drift is corrected smoothly via muted video `playbackRate` adjustments (audio stays the master clock; only large >1.5s drift seeks video, throttled every 3s), resuming aligns audio to the video clock, and a sustained ~30s buffering stall (after a 3s startup grace) triggers the existing error/fallback handler; only the stream that still has data is paused while the buffering element keeps loading, and waiting flags clear on playback progress/buffered data so transient `waiting`/`stalled` events at readyState 2 do not cause false fallbacks. End handling finishes when either split stream ends while the other is within ~0.75s of its end (never restarting an ended video), and the TV progress loop also sends `ended` once position is within 350ms of duration. Media bytes are never proxied through the server. Browser direct `fetch` to YouTube InnerTube is blocked by CORS/Origin checks; do not add browser InnerTube extraction.

## Search

- Raw InnerTube WEB `httpx` client in `api/app/search.py`, behind `SearchProvider` for tests/replacement; requests are localized to the Philippines (`gl=PH`, `hl=en`), including suggestions (`gl=ph`).
- Search modes (`?mode=karaoke|lyrics|music_video`, default `karaoke`) flow through `/api/rooms/{code}/search` and `/api/rooms/{code}/host/search`. `build_search_query(query, mode)` appends `karaoke`, `lyrics`, or `official music video` when missing.
- Filters: karaoke requires karaoke/instrumental/minus-one/backing-track terms; lyrics requires a lyric(s) term; music_video rejects karaoke/reaction/tutorial/concert and lyric-video terms while keeping clean candidates in YouTube relevance order (no strict official-keyword narrowing, so artist-channel official uploads without “official”/VEVO in the title/channel aren’t dropped). Reaction/tutorial/concert terms are rejected across modes. Invalid modes return 400.
- A video must have appeared in search in that room (`room.known_videos`, kept for the room lifetime) before it can be queued, so persisted sessionStorage search results remain addable after long idle periods.
- Search cursors are guest/host-bound, mode-scoped, and expire after 10 minutes (mode mismatch returns 410). Search cache keys include mode. Initial results live under `contents.twoColumnSearchResultsRenderer…`; continuations under `onResponseReceivedCommands[].appendContinuationItemsAction.continuationItems`.
- Suggestions use `suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=en&gl=ph&q=...` via `InnerTubeSearchProvider.suggest`; cached 60s server-side.
- `SearchPanel.svelte` adds search-mode pills (`Karaoke` / `Lyrics` / `Official MV`) that re-run the current search, client-side genre pills (no “All” pill; hidden while typing; active pill toggles off), recent searches excluding genre labels, 220ms debounced suggestions with keyboard nav, skeleton loading, infinite scroll, and session persistence (including mode).

## Frontend architecture

- Routes: `/` landing + active session cards (the “OR USE A ROOM CODE / Join a room” card hides while checking sessions or while any TV/host/guest active card is shown), `/tv/[code]` TV player, `/join/[code]`, `/room/[code]` guest remote, `/host/[code]` host panel.
- `+layout.svelte` mounts `AmbientBackground` globally. Mobile guest/host views hide the animated ambient layer and use static gradients; home keeps animation.
- TV player:
  - Waiting screen with QR/join/PIN and ambient background; when the room is stopped/idle with a non-empty queue, the “Scan. Pick a song. Start singing.” hero slot shows a **Queue ready** card with always-scrolling marquee song titles and a **Play queued songs** button that sends the `play` host command to start the queue. Fullscreen toggle lives in the persistent TV corner actions across waiting/countdown/playback/score, switching between `fullscreen` and `fullscreen-exit`; full-screen APIs include standard + `webkit` fallbacks.
  - Intro/NEXT countdown card with requester mic image (`requester-mic.svg`), requester name, SVG progress ring driven by `countdown_seconds / countdown_total`, per-second number pop, tick sound, and a subtle pulsing `starting` label during stream load. When the countdown song uses the direct engine, `DirectPlayer` silently preloads the resolved video/audio during countdown (paused, muted, callbacks suppressed); at `PLAYBACK` it un-mutes and resumes the prepared media without resolving again (late/queued preloads hand off when they finish, and failures fall back to normal resolution). On the INTRO/NEXT → PLAYBACK transition the TV holds the countdown overlay (`0` + `starting`) until the active player reports `PLAYING` and keeps it visible for a 2-second playback grace period; then the overlay fades out with a slight card scale-up (~430ms) while the playback layer appears underneath (`prefers-reduced-motion` skips the fade/scale/pulse). The hold clears on pause/stop/phase changes so it cannot stick.
  - Playback HUD auto-hides on start/idle and reveals on pointer/key; top-right room code chip; controls Play/Pause, Skip, Stop; end panel shows Up next or QR when queue empty and shrinks the video area instead of covering it.
  - AI DJ: on TV snapshots containing `dj_announcement`, the TV plays Device Voice with Web Speech API (`web/src/lib/aiDj.ts`, awaiting `voiceschanged`; Taglish requires a `fil`/`tl`/`en-PH` voice and otherwise skips instead of using an English fallback, English prefers `en-US`) or Gemini/Cloudflare/Edge clips via TV-token blob audio, and reports `dj_state` started/finished so the server holds the countdown while speech plays. Playback respects the sound-unlock gesture and room mute; web TV capability reporting (`ai_dj` server clips, `device_tts` English, `device_tts_taglish` Taglish) gates shortened countdowns and pre-held countdowns, and unavailable voices skip cleanly with a finished report.
  - Score page mirrors high-energy score card: count-up (500ms delay, 1.5s eased), sequential faceted star reveal, badge reveal at 2.2s, canvas confetti at 2.3s for 2.5s, applause/chime via `scoreSounds.ts` (scaled to 70% when AI DJ is enabled) and a “DJ is judging…” status while the score announcement speaks. Reduced motion skips animations.
  - Leaving TV sends keepalive pause request; resumed paused room shows controls with Play.
- Host panel: authenticated header (copy code, Live, TV connected/offline, playback mode, Leave), 3-tab bottom nav (`Home`, `Search`, `Guests`), grouped transport/utility controls (including Mute TV synced via `set_muted`/snapshot `muted`), Now playing with requester/score icons, Guests list with Kick and clear sessions, invite QR/link/PIN, Queue rules card (First come first served + songs-per-guest/turn selects), TV display toggles (QR, lock joins, Prefer ad-free), grouped Up next turns, Recently played history with host Re-queue (`hostAddSong` using room-known video IDs), and End room. Uses native confirm `<dialog>` and no `window.confirm`.
- Guest remote: header shows `Joined as <name>`; Home/Search/Favorites tabs; favorites stored in `localStorage` under `croonqueue.favorites`; search result and favorite buttons show Playing/Queued with fixed action column; active sessions resumable from home. Guest page revalidates room state on `visibilitychange`/`focus`/`online` so mobile doesn’t stay stuck on stale playback after the room ends.
- Activity notifications: shared `ActivityToasts.svelte` renders stacked, auto-dismissing join/add toasts on TV and host panel (last 3 kept, ~4s each, `pointer-events: none`, reduced-motion friendly). Server emits `activity` events to `tv`/`host` sockets only (host add notifies TV only; guest remotes stay quiet).
- Shared UI: `ConfirmDialog.svelte` (`showModal`, `closedby="any"` with fallback, safe action focused), `Icon.svelte` inline SVGs, `Marquee.svelte` (ResizeObserver, overflow-only, pauses on hover, reduced motion), `ConfettiBurst.svelte` canvas.
- Typography: self-hosted Plus Jakarta Sans variable WOFF2 (OFL) preloaded; FastAPI serves `/fonts/*.woff2` with immutable cache. Browser baseline 2024; `modern-web-guidance` legacy scan is clean.
- Sounds: `scoreSounds.ts` Web Audio loads `score-applause.mp3`, `score-chime.wav`, `score-tick.wav` lazily on the sound-unlock gesture; volume 0.62/0.32/0.45; applause fades over ~400ms when leaving score; skipped when sound is locked.

## Deployment constraints

- `render.yaml` defines one Docker web service with health check `/health`; `PLAYBACK_MODE=iframe` disables server yt-dlp on Render (datacenter IP blocked), `IFRAME_FIRST=1` plays in YouTube IFrame first, and browser Invidious/Piped resolution + the server-side public metadata relay (`PUBLIC_RELAY=1`) are kept for embed-blocked fallback. Set `BROWSER_RESOLVER=0` or `PUBLIC_RELAY=0` to disable those fallbacks. Media bytes still load directly in the TV browser from googlevideo or a public Invidious proxy, never through CroonQueue.
- Keep one worker/instance; rooms are process-local and reset on restart/spin-down. Clients handle `4404` (room gone) and `4401` (invalid/expired/kicked session).
- QR/join URLs use `PUBLIC_BASE_URL` if set, else `X-Forwarded-Proto`/`X-Forwarded-Host`.

## Testing

Backend tests live in `api/tests/` with `FakeSearchProvider` and a fake resolver. See [`DEVELOPMENT.md`](DEVELOPMENT.md) for commands and the opt-in live yt-dlp smoke test.
