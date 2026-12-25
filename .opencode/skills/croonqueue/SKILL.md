---
name: CroonQueue
description: Develop, verify, and release the CroonQueue karaoke app (SvelteKit 3 web, FastAPI backend, Android TV Compose client), including compact mobile TV UI, local Docker preview, signed GitHub Android releases, and the in-app updater.
---

# CroonQueue

Read `AGENTS.md` before changing behavior or architecture. It is the source of
truth for project layout, playback/room behavior, gotchas, and deployment
constraints; keep it updated when behavior changes.

## Project map

- `web/` — SvelteKit 3 / Svelte 5 static SPA (Vite 8, adapter-static, `200.html` fallback). `#lib/...` imports are mapped in `web/package.json` `imports` and `web/tsconfig.json` `paths`; there is no `$lib` or `svelte.config.js`.
- `api/app/` — FastAPI REST + WebSocket server and static `web/build` host. `RoomService` is the in-memory source of truth.
- `android-tv/` — self-contained Kotlin/Compose for TV client (`com.croonqueue.tv`, Media3/ExoPlayer + NewPipeExtractor + InnerTubeX).
- `.github/workflows/android-tv.yml` — Android unit-test + debug build CI.
- `.github/workflows/android-release.yml` — signed Android release workflow triggered by `android-vX.Y.Z` tags.
- `scripts/setup-android-release-keystore.ps1` — one-time release keystore/secrets setup helper.
- `README.md`, `ARCHITECTURE.md`, `DEVELOPMENT.md`, `android-tv/README.md` — operational details.

## Non-negotiable constraints

- Rooms are in process memory; run Uvicorn with **one worker**.
- Never proxy or extract YouTube media bytes through the CroonQueue server. Media streams load client-side from googlevideo or public Invidious proxy URLs; the relay only fetches metadata.
- Keep the Android playback/preload/PlayerView baseline intact unless a change is validated on a real Android TV/phone. Emulator software decoding/`STATE_BUFFERING` is not authoritative.
- Browser baseline is 2024. Load the `modern-web-guidance` skill for HTML/CSS/client-JS work and preserve smart-TV `chrome61`/legacy-polyfill compatibility.
- Phone compact layouts matter: landscape `(max-width: 950px) and (max-height: 520px)` and portrait `(max-width: 640px)`. Do not regress desktop/laptop/tablet behavior unless explicitly requested.
- Never commit keystores, `.base64` copies, `.env`, or signing passwords. The Android release keystore lives outside the repo at `%USERPROFILE%\.croonqueue\android\croonqueue-release.jks`.
- On this Windows machine use `npm.cmd` (PowerShell blocks `npm.ps1`).
- Update `AGENTS.md` for new behavior, architecture, or gotchas.

## Typical workflows

1. **Web or API change:** follow `references/web-api-verification.md`.
2. **Android app or release change:** follow `references/android-release.md`.
3. **Before finishing:** run the relevant checks (svelte-check/build, backend pytest in Docker, Gradle unit tests + assembleDebug), verify rendered UI when visible behavior changed, report exact verification results, and commit/push only as requested.

## Android update-flow invariants

- Update check runs **once on app launch** in `TvViewModel.init`; checking UI appears only on `TvScreen.Home` (`LandingUpdateOverlay`).
- State flow: pulsing checking badge → hidden (`Idle`) if no newer release/error → clickable `NEW UPDATE vX.Y.Z` pill → dialog with scrollable release notes, **Download and install**, and **Cancel**.
- `UpdateChecker` lists public GitHub releases, filters non-draft/non-prerelease tags matching `android-vX.Y.Z`, picks the highest semver newer than `BuildConfig.VERSION_NAME`, and requires an `.apk` asset. It is not wired to the CroonQueue server.
- Download saves to app-private `filesDir/updates/`, validates package name and a higher `versionCode`, requests “Install unknown apps” when needed, and hands off via `FileProvider` (`${applicationId}.fileprovider`) to Android’s package installer.
- The landing page prints `CroonQueue TV v${BuildConfig.VERSION_NAME}`.
- Release tags are `android-vMAJOR.MINOR.PATCH`; `versionName` comes from the tag and `versionCode = major*1,000,000 + minor*1,000 + patch`. Every release must use the same signing key; debug builds cannot install over release-signed builds.
