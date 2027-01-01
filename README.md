# Shard

Shard is a free, open-source macOS app that turns a local FitGirl repack folder into a finished, playable game in its own Mac bottle. It is built on Whisky, runs on Apple Silicon with macOS 15 or newer, and never runs the repack's setup.exe. [Website](https://shard.sherucon.me/) | [Releases](https://github.com/sherucon/Shard/releases) | [Homebrew tap](https://github.com/sherucon/homebrew-shard

It is a fork of [Whisky](https://github.com/frankea/Whisky) (tag `app-v3.10.5`, GPL-3.0), which is itself the community fork of the archived Whisky project. Shard keeps Whisky's bottle management, Wine/GPTK runtime handling, settings, and launcher, and adds a repack import flow on top.

## Installation

Shard releases are available on [GitHub Releases](https://github.com/sherucon/Shard/releases). Shard requires Apple Silicon and macOS 15 or newer.

### Terminal installer (recommended)

```sh
curl -fsSL https://raw.githubusercontent.com/sherucon/Shard/main/scripts/install.sh | bash
```

The installer downloads the latest release, checks its SHA-256, installs `/Applications/Shard.app`, and removes the browser quarantine flag.

### Homebrew

```sh
brew tap sherucon/shard
brew install --cask shard
```

Update with `brew upgrade --cask shard`.

### Direct DMG

Download `Shard-<version>-arm64.dmg` from Releases, drag `Shard.app` to Applications, then open **System Settings > Privacy & Security** and choose **Open Anyway** the first time.

Shard releases are signed with the project's self-signed certificate, not notarized by Apple. Browser downloads therefore need the one-time Open Anyway step; the terminal installer and Homebrew paths avoid it. See [Homebrew Tap for Shard](https://github.com/sherucon/homebrew-shard).

## License

Shard is free software under the GNU General Public License v3.0. See `LICENSE`. Original Whisky copyright and credits are preserved; see `NOTICE.md`.

## Current features

- Forked Whisky UI and WhiskyKit runtime with the app renamed to Shard (`com.shard.Shard`).
- Release builds bundle a pruned, relocatable CPython 3.13 runtime and `innoextract` with its dylibs, so importing works without Homebrew or Xcode tools.
- **Add FitGirl Repack** flow in the toolbar and the empty library screen:
  - Choose a local FitGirl repack folder (`setup.exe` plus `.bin` parts). No download or torrent client.
  - Uses `innoextract` to read the setup payload without running `setup.exe`.
  - Maps all FreeArc `.bin` archives, checks the `MD5/fitgirl-bins.md5` part list, and reports required and optional parts. Missing required parts block starting; present optional parts can be checked or unchecked per import, and unchecked optional parts are skipped by the engine. Missing optional selective-download parts are shown as not downloaded rather than treated as errors.
  - Shows archive methods, files, payload tools, and expected FitGirl build/mover scripts.
  - Destination picker with free-space check, game name, and per-game bottle creation at the chosen destination.
  - Extraction has two progress bars: overall installation progress across all selected `.bin` parts, and a current-part bar/file status, plus live engine log, elapsed time, last-update age, and Cancel Extraction.
  - Extraction runs in a new Shard bottle under `drive_c/Games/<GameName>`, using the existing Python extractor and the repack's own decoder tools under Wine in a temporary decoder prefix.
  - Post-extraction FitGirl `build*.bat` and `mover.bat` steps run under Wine in the same extraction folder, with the `fitgirl2-path` placeholder rewritten, network/sleep lines stripped, and destructive commands rejected. Missing optional files moved by `mover.bat` (for selective-download packs not provided) log a warning instead of failing the whole install.
  - Live extraction log, elapsed time and last-engine-update age in the progress screen, plus **Cancel Extraction**, which signals the engine, kills decoder processes, and removes the partial bottle and temporary work directory.
  - Raw extraction is checked against archive file sizes; FitGirl staging folders are removed after post-processing.
  - Optional **Delete repack parts after extracting them** setting (off by default) for disks that cannot hold the repack and the game together: Shard checks every part against `fitgirl-bins.md5`, then deletes each part once it has been extracted. The review screen shows the estimated maximum free space needed. A failed or cancelled import cannot be resumed once parts are deleted.
  - The lolly/lollypop CLS family uses its standalone `cls-*_x64.exe` codec in file mode; the x86 CLS wrapper DLLs deadlock under Wine.
  - Stale generic `arc.ini` entries that name a tool the payload does not ship fall back to the matching `cls-<method>.dll` or native decoder instead of failing mid-extraction.

## Layout

- `Whisky/` - SwiftUI app fork.
- `Whisky/Repack/` - Shard repack import UI, probe/extraction bridge, and model.
- `WhiskyKit/` - vendored WhiskyKit package.
- `engine/` - Python extraction engine sidecar (`shard_engine.py`, `porter/`) and bundled native tools (`engine/tools/`).
- `native/` - source for the native helpers (`freearc-map`, `fa-filter`, `clshost`, `srep` build script).
- `engine/tests/` - engine unit tests.

## Building

Requirements: Xcode 27+, Rust (only if rebuilding native helpers), Python 3, and `innoextract` on PATH for local development builds. Release builds fetch a pinned slim Python runtime with `scripts/prepare-bundled-tools.sh`.

```sh
SKIP_SWIFTLINT_BUILD_PHASE=YES \
xcodebuild -project Whisky.xcodeproj -scheme Whisky -configuration Debug \
  -derivedDataPath .build -destination 'platform=macOS,arch=arm64' \
  CODE_SIGNING_ALLOWED=NO build
```

The built app is `.build/Build/Products/Debug/Shard.app`. The `Copy Shard Engine` build phase copies `engine/` into `Contents/Resources/ShardEngine`.

The app expects its ShardWine runtime under `~/Library/Application Support/com.shard.Shard/Libraries/`. Shard downloads it from the upstream Whisky runtime feed during setup, so every download and update lands in Shard's own application-support folder. Do not symlink this folder to another app's runtime. A packaged release should install or bundle the runtime itself.

### Engine CLI

```sh
python3 engine/shard_engine.py probe "<repack-folder>" --work /tmp/shard-probe
python3 engine/shard_engine.py extract "<repack-folder>" "<output-folder>" --work /tmp/shard-work
```

Run engine tests with:

```sh
cd engine && PORTER_TOOLS="$PWD/tools" python3 -m unittest discover -s tests -q
```

### Making a release

Releases use the self-signed `Shard Release Signing` identity in the maintainer login keychain:

```sh
./scripts/release.sh 0.1.0
```

The script prepares the slim bundled tools, builds Release, signs inside-out with the self-signed identity, verifies the signature, and writes `build/release/Shard-<version>-arm64.dmg` plus its SHA-256 file. Publish with `gh release create app-v<version> ...` and update `sherucon/homebrew-shard` with the new version and checksum.

## Known limits / next steps

- Release builds bundle the slim Python runtime and `innoextract`; local Debug builds still fall back to Homebrew Python and `innoextract` when bundled tools have not been prepared.
- The in-app extraction path has passed engine unit tests and live FitGirl tests on Sleeping Dogs and Hollow Knight: Silksong. Minecraft repacks that depend on WinRT text services still fail inside Wine; extraction itself completes.
- FitGirl repacks only for now. DODI and other repackers can be added behind the probe/plan layer later.
- Runtime downloads and updates continue to use the upstream Whisky runtime feed and GitHub releases, shown as ShardWine in the UI. The Sparkle app-updater was removed; Shard builds are distributed through [GitHub Releases](https://github.com/sherucon/Shard/releases).
- Opt-in anonymous telemetry uses Shard's own PostHog project token in `Whisky/Info.plist`; no data is sent until consent is granted in setup or Settings.
- Legacy bottle migration from the archived original Whisky app was removed; Shard is fully standalone.
