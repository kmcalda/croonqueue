# Android Build, Release, and Updater Verification

## Local build environment (Windows)

```powershell
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
$env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$env:Path = "$env:JAVA_HOME\bin;$env:Path"
cd android-tv
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug --console=plain
```

- Debug APK: `android-tv/app/build/outputs/apk/debug/app-debug.apk`.
- Toolchain: JDK 25, AGP 9.5.3 built-in Kotlin, compile/target SDK 37.2 / 37, min SDK 24.
- `BuildConfig` is enabled. Version defaults are `versionName=0.1.0`, `versionCode=1`; `-PappVersionName=...` and `-PappVersionCode=...` override them.
- In PowerShell quote Gradle properties containing versions: `'-PappVersionName=0.2.0'`; otherwise PowerShell can split `.2.0` as a task name.

## Release signing and secrets

- Setup helper (from repo root):
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\setup-android-release-keystore.ps1
  ```
  Default keystore: `C:\Users\kcalda\.croonqueue\android\croonqueue-release.jks`; base64 copy: same path + `.base64`; alias `croonqueue`. Never commit either file (`.gitignore` covers them).
- Required GitHub Actions secrets (`kmcalda/croonqueue`):
  - `ANDROID_KEYSTORE_BASE64` — base64 file contents
  - `ANDROID_KEYSTORE_PASSWORD`
  - `ANDROID_KEY_ALIAS`
  - `ANDROID_KEY_PASSWORD`
- `gh.exe` is installed at `C:\Program Files\GitHub CLI\gh.exe`; a fresh shell normally has it on PATH, but use the full path if `gh` is not recognized. Check secrets with:
  ```powershell
  & 'C:\Program Files\GitHub CLI\gh.exe' secret list --repo kmcalda/croonqueue
  ```
- Local signed release build:
  ```powershell
  $env:ANDROID_KEYSTORE_PATH = Join-Path $env:USERPROFILE '.croonqueue\android\croonqueue-release.jks'
  $env:ANDROID_KEYSTORE_PASSWORD = '<password>'
  $env:ANDROID_KEY_ALIAS = 'croonqueue'
  $env:ANDROID_KEY_PASSWORD = '<password>'
  .\gradlew.bat :app:assembleRelease '-PappVersionName=0.2.0' '-PappVersionCode=2000' --console=plain
  ```
  Output: `app/build/outputs/apk/release/app-release.apk`. Without signing env vars, the release variant is unsigned.

## Publishing a release

1. Ensure the desired Android changes are committed on `main`; the release workflow builds the tagged commit.
2. Create and push an annotated tag:
   ```powershell
   git tag -a android-v0.2.2 -m "CroonQueue TV v0.2.2"
   git push origin android-v0.2.2
   ```
3. `.github/workflows/android-release.yml` runs unit tests, decodes the keystore, builds the signed APK with `versionName=X.Y.Z` and `versionCode = major*1,000,000 + minor*1,000 + patch`, uploads `croonqueue-tv-vX.Y.Z.apk` + `.sha256`, and creates the GitHub Release.
4. Watch the run:
   ```powershell
   $gh = 'C:\Program Files\GitHub CLI\gh.exe'
   & $gh run list --repo kmcalda/croonqueue --workflow android-release.yml --limit 3
   & $gh run watch <run-id> --repo kmcalda/croonqueue --exit-status --interval 10
   ```
5. Verify the release and asset:
   ```powershell
   & $gh release view android-vX.Y.Z --repo kmcalda/croonqueue --json tagName,isDraft,isPrerelease,url,assets,body
   & $gh release download android-vX.Y.Z --repo kmcalda/croonqueue --pattern 'croonqueue-tv-vX.Y.Z*' --dir $dir --clobber
   ```
   Check SHA-256 against `.sha256`, `aapt2 dump badging` for `versionCode`/`versionName`, and `apksigner verify --print-certs` for the same certificate as prior releases.
6. The app displays the GitHub release **body** as update details. Edit it for useful release notes:
   ```powershell
   & $gh release edit android-vX.Y.Z --repo kmcalda/croonqueue --notes "<notes>"
   ```
   The workflow uses generated notes by default; editing afterward is expected.

## Updater implementation notes

- `update/UpdateChecker.kt` fetches `GET https://api.github.com/repos/kmcalda/croonqueue/releases?per_page=30` with a 12s call timeout, ignores draft/prerelease/non-`android-v` tags, requires an `.apk` asset, and picks the highest semver newer than current. Network/HTTP errors are swallowed and hide the indicator.
- Check is invoked once from `TvViewModel.init` (launch only); `TvUiState` holds `updateState`, `updateDialogVisible`, `updateDownloadState`.
- UI lives in `ui/UpdateUi.kt`; `CroonQueueApp.kt` renders `LandingUpdateOverlay` only when `ui.screen == TvScreen.Home`.
  - Checking: pulsing badge (non-focusable).
  - Available: `NEW UPDATE vX.Y.Z` pill (D-pad focusable; Up from landing actions typically reaches it).
  - Dialog: `TvDialog` with scrollable notes (`Key.DirectionUp/Down`, PageUp/PageDown when focused), initial focus Download and install, Cancel focus while downloading, focus restored to the pill on close.
- `update/UpdateDownloader.kt` streams into `filesDir/updates/croonqueue-tv-<version>.apk` (clears old files first), reports percent progress, validates via `ApkInstaller.validateUpdateApk` (package name and higher version code).
- `update/ApkInstaller.kt`: checks `canRequestPackageInstalls()` on API 26+, opens `ACTION_MANAGE_UNKNOWN_APP_SOURCES` (fallback `ACTION_SECURITY_SETTINGS`), then `FileProvider` URI + `ACTION_VIEW` with `application/vnd.android.package-archive`. Manifest declares `REQUEST_INSTALL_PACKAGES` and provider `${applicationId}.fileprovider`; `res/xml/update_file_paths.xml` exposes `files-path updates/`.
- Landing version label: `CroonQueue TV v${BuildConfig.VERSION_NAME}` in `LandingScreens.kt` (`LandingHero`).

## Emulator/device verification

- `adb`: `$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe`.
- This emulator is slow (first frame can take ~30s after install/clear; screenshots before landing appears show the splash). Wait for first frame before interacting; UI/keyevent taps can appear delayed.
- Capture screenshots without PowerShell binary redirection:
  ```powershell
  & $adb shell screencap -p /sdcard/shot.png
  & $adb pull /sdcard/shot.png "$env:TEMP\opencode\shot.png"
  & $adb shell rm /sdcard/shot.png
  ```
- D-pad navigation: `input keyevent 19` (UP), `input keyevent 66` (ENTER). `input tap x y` uses landscape logical coords on this emulator, but D-pad is more reliable for focus tests.
- Real update check:
  - A debug `0.1.0` build detects the latest live `android-v*` release (currently 0.2.x) without mocks. Downloading the release-signed APK and reaching Android package installer works; installing it over a debug build is rejected due to signing mismatch, which is expected.
  - Full install-over-existing flow requires release-signed → newer release-signed (validated with v0.2.0 → v0.2.1) or a mock release serving a debug-signed newer APK.
- For a mock update test: run a temporary local HTTP server serving the releases JSON (`tag_name: android-vX.Y.Z`, body notes, asset `browser_download_url` + size) and APK bytes; `adb reverse tcp:<port> tcp:<port>`; temporarily point `UpdateChecker` `apiBaseUrl` to `http://127.0.0.1:<port>` in `CroonQueueApplication.kt`; build/install debug; revert the temporary change and rebuild before committing. Real release notes/details can be verified without mocks by running debug 0.1.0 against live GitHub Release v0.2.0.
- First-time install on a TV with an older debug build requires uninstalling once because debug/release signatures differ. Future release-signed updates install normally.
