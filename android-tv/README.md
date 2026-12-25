# CroonQueue Android TV

Native Android TV player for CroonQueue rooms. It acts only as the TV role:
create/resume a TV room, show the join QR/host PIN, connect to the room
WebSocket, and play the queue directly with AndroidX Media3/ExoPlayer. Host and
guest controls remain on the web/mobile app.

## Features

- Configurable CroonQueue server URL (production Render, LAN, or self-hosted).
- Remembers the server, current room code, and TV token to resume after relaunch.
- TV WebSocket handling: snapshots, `sync`, `play`/`pause`/`stop`, `ended`,
  `player_state`, `player_error`, reconnect, and fatal close codes.
- On-device YouTube stream resolution with
  [InnerTubeX](https://github.com/MetrolistGroup/innertubex) and direct playback
  via Media3/ExoPlayer. Media bytes and signed URLs never pass through the
  CroonQueue backend.
- Web-parity Compose TV UI: waiting/queue-ready screen, circular countdown
  ring with countdown ticks (held over the video until playback actually starts,
  then for 2 seconds before fading out), animated score count-up/stars/badge/confetti with
  applause + chime sounds, and a web-style auto-hiding playback HUD (floating
  topbar, bottom Play/Pause/Skip/Stop pill, persistent room chip, corner
  mute/room-options buttons, final-15s up-next panel).
- Native vector icons and score sound assets copied from the web app
  (`res/drawable/ic_*.xml`, `res/raw/score_*.{mp3,wav}`).
- Branded 640×360 xhdpi Android TV launcher banner
  (`res/drawable-xhdpi/tv_banner.png`) with the full CroonQueue logo lockup
  over an ambient pink/purple/cyan gradient; `app_icon.png` remains the app
  icon.
- Web-style scrolling marquee titles (speed/always/center-when-fits behavior)
  in the queue-ready list, countdown, score, playback topbar, and up-next panel.
- Animated waiting-room ambient backdrop ported from the web: drifting aurora
  blobs, sweeping beams, floating orbs and note tiles, twinkling stars,
  bouncing EQ bars, and vignette.
- Polished ambient landing/setup/loading screens: two-column web-parity hero
  with the full CroonQueue logo lockup and breathing glow, feature chips,
  saved-session resume card, server info card, top-right settings icon (shows a
  “Change server” label on D-pad focus), blurred glass cards, D-pad auto-focused
  primary actions, a conditional “Reset to hosted server” action when the URL
  differs from the default, branded gradient loading spinner, and Back
  navigation when changing servers.
- Branded Plus Jakarta Sans typography (`res/font/plus_jakarta_sans_*.ttf`,
  SIL OFL license in `licenses/OFL-PlusJakartaSans.txt`) applied through the
  Compose theme, matching the web app, with a branded launch window.
- Glass room dialogs for **TV room options** and **End room** confirmation with
  D-pad auto-focused safe actions, focus trapping, and focus restoration back
  to the room corner button.
- Room-screen polish: glass queue-ready/QR/host-info cards, branded joining
  state, overflow-safe countdown/score headers, glowing countdown ring,
  branded glass buffering pill with “Loading stream…” / “Finding another
  stream…” states, Reconnecting/Offline indicator across countdown, score, and
  playback, animated up-next panel synced with the player resize, focus-scaled
  transport/corner controls, and remote Back opening TV room options while in a
  room.
- Supports HTTP servers on a local LAN (cleartext enabled for self-hosted use).
- Launch-time update check against GitHub Releases: a pulsing badge appears at
  the top-right of the landing page while checking, hides when no update exists,
  and becomes a **NEW UPDATE** pill when a newer Android release is available.
  Tapping it opens a D-pad-friendly dialog with release notes, **Download and
  install**, and **Cancel**; installation hands off to Android's package
  installer after downloading the signed APK into app-private storage.

## Requirements

- JDK 25 (for Gradle/AGP Java toolchain).
- Android SDK Platform 37.2 / Android Studio with AGP 9.5.3 support.
- Android TV emulator or device on API 24+.

## Build

From this directory:

```powershell
./gradlew :app:assembleDebug
```

Or open `android-tv/` directly in Android Studio and run the `app`
configuration on an Android TV emulator/device.

Unit tests:

```powershell
./gradlew :app:testDebugUnitTest
```

The app uses Android Gradle Plugin 9.5.3's built-in Kotlin support (do not add
`org.jetbrains.kotlin.android`) and uses the Java 25 toolchain with Java 21
bytecode compatibility, matching the current AGP/Metrolist setup.

## Releases and app updates

GitHub Releases are built from tags matching `android-vMAJOR.MINOR.PATCH`
(for example `android-v0.2.0`). The `.github/workflows/android-release.yml`
workflow runs unit tests, builds a signed release APK with the tag's
`versionName` and a monotonic `versionCode`
(`major * 1_000_000 + minor * 1_000 + patch`), and publishes the GitHub Release
with `croonqueue-tv-v<version>.apk` plus a `.sha256` checksum.

### One-time signing setup

Every release must use the same signing key, otherwise Android rejects updates
over an installed copy. From the repository root, generate a release keystore
outside the repository and add its values as GitHub Actions repository secrets:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-android-release-keystore.ps1
```

Or manually with JDK 25 `keytool`:

```powershell
keytool -genkeypair -v -keystore "$env:USERPROFILE\.croonqueue\android\croonqueue-release.jks" `
  -storetype PKCS12 -alias croonqueue -keyalg RSA -keysize 4096 -validity 10000
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:USERPROFILE\.croonqueue\android\croonqueue-release.jks")) |
  Set-Content "$env:USERPROFILE\.croonqueue\android\croonqueue-release.jks.base64" -Encoding ascii -NoNewline
```

Add these repository secrets under **Settings → Secrets and variables → Actions**:

- `ANDROID_KEYSTORE_BASE64` — contents of `croonqueue-release.jks.base64`
- `ANDROID_KEYSTORE_PASSWORD`
- `ANDROID_KEY_ALIAS` — `croonqueue` unless you chose another alias
- `ANDROID_KEY_PASSWORD` — usually the same as the keystore password

Keep the keystore and passwords backed up. Do not commit them; `.jks`,
`.keystore`, and base64 variants are gitignored.

> Existing debug builds are signed with a different key. Uninstall the old
> debug app once, install the first release-signed APK, and future in-app
> updates will install normally over it.

### Publishing a release

```powershell
git tag -a android-v0.2.0 -m "CroonQueue TV v0.2.0"
git push origin android-v0.2.0
```

The release body (which the app shows as update details) is generated from
GitHub release notes and can be edited on the release page afterward. The app
checks GitHub Releases once on launch; the pulsing indicator and update pill
appear only on the landing page. If no newer `android-v*` release with an APK
asset exists or the check fails, the indicator hides silently.

## Server URL behavior

First launch asks for a CroonQueue server URL. The default is
`https://croonqueue.onrender.com`; local/LAN URLs such as
`http://192.168.1.20:8000` are also supported.

Render's Free web service can take up to about a minute to wake from sleep.
The setup/room loading screens show a connecting/warming state and use a
generous read timeout.

## Playback notes

- **Validated playback baseline:** playback/resolution/preload/PlayerView behavior is intentionally kept at the `1cd114a` baseline because it was verified smooth on real Android TV and phone. Avoid reintroducing post-`1cd114a` resolver/720p-cap/rebuffer/shared-PlayerView experiments without real-device testing.
- **Emulator caveat:** the API 37 emulator often cannot use local NewPipe (YouTube bot check) and falls back to proxied public Invidious streams; it also runs software AVC decoding (`c2.android.avc.decoder`). Emulator `STATE_BUFFERING` behavior is therefore not representative of real TV playback; validate playback changes on real TV/phone.
- Resolution tries **NewPipeExtractor** first (progressive/HLS/split URLs that
  Media3 can play directly, matching BiritBox), then InnerTubeX's token-free
  `IOS_PRODUCER` muxed stream as a fallback.
- If local anonymous YouTube access is blocked (for example YouTube's
  "Sign in to confirm you're not a bot" check), the app falls back to
  CroonQueue's TV-authenticated `resolve-public` metadata relay, just like the
  web TV. Only metadata JSON is relayed by the server; media bytes load directly
  in the Android TV player.
- **Countdown preload, next-song prefetch, and cache:** during `INTRO`/`NEXT`,
  the app resolves the countdown song (racing local extraction with the relay
  after a short head start) and attaches it to ExoPlayer silently — volume 0,
  `playWhenReady = false` — so video/audio can pre-buffer behind the countdown
  overlay. At `PLAYBACK` it un-mutes and starts from the prepared player (or
  waits for an in-flight preload) instead of resolving from scratch. The next
  queued song is prefetched in parallel, and a bounded 6-entry, 5-minute
  resolution cache is shared across both paths.
- The ExoPlayer codec selector deprioritizes the emulator's broken
  `c2.goldfish.h264.decoder` so API 37 emulators use `c2.android.avc.decoder`;
  real TV hardware decoder ordering is unchanged.
- On playback failure it discards the cached stream and retries fresh at 720p:
  first direct Invidious metadata from the allowlisted public instances (probing
  both an initial open request and a tail Range request before accepting a
  stream), then a forced `resolve-public` refresh, then local extraction. If all
  fail it reports `player_error` so the server skips with a notice.
- YouTube's InnerTube API is unofficial and can change without notice; pin
  exact InnerTubeX versions and test on device after upgrades.

## Licensing / third-party notice

InnerTubeX and NewPipeExtractor are licensed under **GPL-3.0**. Distributing
this app with these dependencies has GPL obligations; review licensing before
publishing to a store or distributing binaries outside this repository. Plus
Jakarta Sans is bundled under the **SIL Open Font License 1.1** (see
`licenses/OFL-PlusJakartaSans.txt`). Neither InnerTubeX/NewPipeExtractor nor
this project is affiliated with or endorsed by YouTube or Google.
