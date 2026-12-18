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
- Compose UI for waiting/QR, countdown, playback, score, setup/home, and
  room-end/exit confirmations.
- Supports HTTP servers on a local LAN (cleartext enabled for self-hosted use).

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

## Server URL behavior

First launch asks for a CroonQueue server URL. The default is
`https://croonqueue.onrender.com`; local/LAN URLs such as
`http://192.168.1.20:8000` are also supported.

Render's Free web service can take up to about a minute to wake from sleep.
The setup/room loading screens show a connecting/warming state and use a
generous read timeout.

## Playback notes

- Resolves streams through InnerTubeX on-device. Without a host-owned PO-token
  provider, most direct video clients and SABR streams aren't playable, so the
  default reliable path uses `IOS_PRODUCER` progressive muxed MP4 (typically
  360p with AAC audio) played directly by Media3.
- Keeps a direct split video+audio path for environments where token-free
  playable streams are available; SABR/HLS/WebM remain disabled in the initial
  Media3 progressive pipeline.
- On resolution/player failure it retries once at 720p, then reports
  `player_error` so the server skips with a notice.
- YouTube's InnerTube API is unofficial and can change without notice; pin
  exact InnerTubeX versions and test on device after upgrades.

## Licensing / third-party notice

InnerTubeX is licensed under **GPL-3.0**. Distributing this app with InnerTubeX
has GPL obligations; review licensing before publishing to a store or
distributing binaries outside this repository. InnerTubeX is not affiliated
with or endorsed by YouTube or Google.
