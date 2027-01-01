# AGENTS.md - Shard

This file is the working context for agents in this repository.
Read it before making changes so a new session does not need to rediscover the project history, branding rules, GitHub setup, or extraction engine behavior.

## What Shard is

Shard is a standalone macOS app for importing FitGirl repacks and running the extracted Windows games through a ShardWine bottle.
It is a GPL-3.0 fork of `frankea/Whisky`, based on upstream tag `app-v3.10.5` at commit `db800ed2766d8852b122a3eb56b817e0870c70db`.
Shard keeps Whisky's bottle management, Wine and GPTK runtime integration, settings, diagnostics, and launcher, and adds a FitGirl repack import flow with its own Python extraction engine.
The public repository is `https://github.com/sherucon/Shard`.
The current Shard baseline commit is `cf4912ef143c4e9dec34e7e74aa6cdf4f9342af9` (`Rebrand as Shard and add FitGirl repack import`), on top of the upstream history.

## Non-negotiable project constraints

- Shard is a standalone app; never modify `/Applications/Whisky.app`, `~/Library/Application Support/com.franke.Whisky`, `~/Library/Containers/com.franke.Whisky`, or the upstream repository when working on Shard.
- `AppDelegate.expectedUrl` is intentionally `/Applications/Shard.app` so Shard's Move to Applications flow cannot replace Whisky.
- Shard's runtime lives under `~/Library/Application Support/com.shard.Shard/Libraries` and `~/Library/Application Support/com.shard.Shard/D3DMetal`.
- Keep those Shard runtime folders as real directories; do not point them at Whisky's runtime with symlinks, because runtime updates could otherwise write into the other app's installation.
- Preserve `LICENSE`, `NOTICE.md`, upstream copyright headers, and the GPL-3.0 attribution to Whisky and its contributors.
- Keep upstream runtime download URLs working; Shard currently uses the upstream Whisky runtime feed and GitHub releases while displaying the runtime as ShardWine.
- Do not run `setup.exe` during import or testing; FitGirl `setup.exe` is only inspected and extracted with `innoextract`.
- FitGirl is the only supported repacker for now; do not add DODI or generic installer support implicitly.
- Use one bottle per imported game, and extract into `drive_c/Games/<GameName>` inside that bottle.
- The owner requested no RDR2 testing.
- Do not commit or push changes unless the user explicitly asks for that batch.
- Never add an agent name as a commit co-author.

## GitHub repository and synchronization

### Remotes and branch layout

- `origin` is `https://github.com/sherucon/Shard.git`.
- `upstream` is `https://github.com/frankea/Whisky.git`.
- `main` is the active Shard branch and is pushed to `origin/main`.
- The `upstream` remote fetches all heads and tags:
  - `+refs/heads/*:refs/remotes/upstream/*`
  - `+refs/tags/*:refs/tags/*`
- `sherucon/Shard` is a standalone public repository with full upstream history, not a GitHub-created fork, so GitHub's "Sync fork" button is not the workflow.
- Issues are enabled on `sherucon/Shard`.

### Manual sync policy

The owner chose manual synchronization only; do not add an automatic upstream merge or push workflow without being asked.
As of 2026-12-23, upstream `main` is at `3f13a4b1` and is 8 commits ahead of Shard's base, including the `3.10.6` release and GPTK fixes; those commits have not been merged into Shard.
Upstream publishes a filtered RSS feed of stable app releases at `https://frankea.github.io/Whisky/appcast.xml`.
That appcast contains only stable Whisky app releases such as `Whisky 3.10.6`, not Wine runtime releases or betas.
`https://github.com/frankea/Whisky/releases.atom` includes runtime builds too, so the appcast is the preferred release notification feed.

When syncing manually:

1. Run `git fetch upstream` to refresh branches and tags.
2. Inspect `git log --oneline main..upstream/main` and `git diff --stat main..upstream/main`.
3. Prefer merging a stable upstream release tag such as `app-v3.10.6`, or merge `upstream/main` when the user wants post-release fixes too.
4. Resolve conflicts by taking upstream bug fixes and functionality while keeping Shard's standalone branding, removed features, and import flow.
5. Re-check every conflict in `Whisky/Localizable.xcstrings`, `Whisky/InfoPlist.xcstrings`, `Whisky.xcodeproj/project.pbxproj`, `Whisky/Info.plist`, and the diagnostics files because upstream changes frequently touch the same files Shard rebranded.
6. Ensure a future merge did not restore Whisky strings, Whisky URLs, Sparkle, legacy migration, or `/Applications/Whisky.app`.
7. Run all builds, tests, localization checks, and the leftover-branding audit listed below before committing or pushing.

### GitHub automation state

- The inherited upstream GitHub Actions workflows were removed from Shard.
- There is currently no CI, CodeQL, Crowdin, Homebrew release, or automated upstream sync workflow in `.github/workflows` because that directory was removed.
- `.github/FUNDING.yml` was removed because it pointed at upstream funding.
- `.github/dependabot.yml` remains for dependency update PRs.
- `.github/hooks/pre-commit` remains as an optional local SwiftFormat hook; it is not installed automatically.
- The repository has no required CI checks right now, so local verification is the source of truth.

### Issues and problem reporting

- Help menu GitHub and Issues items in `Whisky/Views/WhiskyApp.swift` point to `https://github.com/sherucon/Shard` and `https://github.com/sherucon/Shard/issues`.
- `WhiskyKit/Sources/WhiskyKit/Diagnostics/IssueURLBuilder.swift` defines `newIssueURL` as `https://github.com/sherucon/Shard/issues/new`.
- Report a Problem opens a prefilled issue form using `template=bug.yml` and fields `title`, `description`, `reproduce`, `shard-version`, `wine-version`, `diagnostics`, and `logs`.
- The hidden diagnostics marker is `<!-- shard-report v1 engine=<engine> pattern=<id> -->`.
- Keep `IssueURLBuilder.fieldIDs` synchronized with the field IDs in `.github/ISSUE_TEMPLATE/bug.yml`; the unit test `testEveryFieldTheLinkFillsExistsInTheForm` checks this.
- `ProblemReport` and diagnostics report names use Shard branding and no longer link to upstream Discussions; `discussionsURL` and its UI link were removed.
- `.github/ISSUE_TEMPLATE/config.yml` and the other issue templates point to Shard repo docs and use `shard-version` instead of `whisky-version`.
- `BetaFeedback.issuesURL` points to `https://github.com/sherucon/Shard/issues`.

## Repository structure

### Root

- `README.md` - Shard overview, features, layout, build commands, and known limits.
- `NOTICE.md` - Shard GPL fork notice and third-party acknowledgements.
- `SECURITY.md` - Shard security and telemetry policy, updated from upstream branding.
- `LICENSE` - GPL-3.0 license; keep intact.
- `Shard.icon/` - Icon Composer source bundle for the Shard app icon; `Assets/Shard.png` and `icon.json` are committed here.
- `images/Shard.png` - Shard artwork source image; keep it with the icon work.
- `Whisky.xcodeproj/` - Xcode project and schemes; target and scheme names remain upstream names in several places.
- `Whisky/` - Shard app target source, resources, assets, and localization catalogs.
- `WhiskyKit/` - Local Swift package with the reusable WhiskyKit framework and tests.
- `WhiskyCmd/` - CLI source target; its target name is still `WhiskyCmd`, but its product name is now `ShardCmd`.
- `WhiskyThumbnail/` - Quick Look thumbnail extension target; the bundle product path remains `WhiskyThumbnail.appex`, while its display name is `Shard Thumbnail` and its bundle identifier is `com.shard.Shard.Thumbnail`.
- `engine/` - Python repack engine sidecar and its unit tests.
- `native/` - Source and build script for native helper tools used by the engine.
- `scripts/` - Upstream utility scripts plus Shard-adjusted audio, localization, and Discord bridge scripts; many QA scripts still contain upstream assumptions and should be reviewed before use.
- `docs/` - Mostly inherited upstream documentation; do not assume every document describes Shard's current behavior.
- `CHANGELOG.md` - Inherited upstream changelog and auto-generated-style file; do not manually edit it during Shard work.
- `dist/` and `Libraries/` - Inherited upstream distribution data and committed Wine libraries; not the active Shard runtime folder.
- `.build/` - Local Xcode DerivedData; ignored by git.

### App target structure (`Whisky/`)

- `Whisky/AppDelegate.swift` - App lifecycle, Dock menu pins, session cleanup, and `/Applications/Shard.app` move target.
- `Whisky/Views/WhiskyApp.swift` - App entry point, menu commands, Help links, Settings scene, MenuBarExtra, and startup tasks.
- `Whisky/Views/ContentView.swift` - Main library/bottle split view, repack import sheet, toolbar actions, startup env hooks, and alerts.
- `Whisky/Views/ContentView+Sidebar.swift` - Sidebar rows and empty-state buttons, including the Add FitGirl Repack button.
- `Whisky/Views/Library/` and `Whisky/Views/Bottle/` - Library cards, bottle config, pins, and settings panels.
- `Whisky/Views/Setup/` - First-run and runtime setup flows; UI labels say ShardWine while internal types remain `WhiskyWine...`.
- `Whisky/Views/Diagnostics/` - Diagnostic export, problem report sheet, log viewer, and diagnosis history.
- `Whisky/Views/Settings/SettingsView.swift` - General, updates, Beta Engine, GPTK, and Privacy settings; the dead Sparkle app-update toggle was removed.
- `Whisky/Repack/` - Shard FitGirl repack import UI, model, and engine bridge.
- `Whisky/View Models/BottleVM.swift` - Bottle registry and creation, including `createBottleAt` for repacks and Shard bottle creation diagnostics.
- `Whisky/Utils/` - Commands, diagnostics, telemetry, QuickLaunch, Winetricks, and runtime helpers.
- `Whisky/Extensions/` - Bottle/app helper extensions, including Open in Terminal using `ShardCmd`.
- `Whisky/Info.plist` - Bundle URL scheme (`shard` only), permission descriptions, and public PostHog project token.
- `Whisky/InfoPlist.xcstrings` - Localized permission descriptions in 15 languages, rebranded to Shard.
- `Whisky/Localizable.xcstrings` - Main string catalog with roughly 1346 keys across 24 locales, rebranded to Shard and ShardWine.
- `Whisky/Assets.xcassets/AccentColor.colorset/Contents.json` - Purple accent color derived from the Shard icon; app surfaces also pass explicit `Color("AccentColor")` tints because macOS can otherwise apply the user's system accent color.
- `Whisky/Resources/ShardAudioTest.exe` - Renamed from WhiskyAudioTest.exe for the audio test probe.
- `Whisky/Assets.xcassets/` has no `AppIcon.appiconset`; the app icon is the root `Shard.icon` bundle compiled with `ASSETCATALOG_COMPILER_APPICON_NAME = Shard`.

### WhiskyKit package

- `WhiskyKit/Package.swift` defines the local `WhiskyKit` library, its tests, resources, and the copied `ShardDiscordBridge.exe` resource.
- `WhiskyKit/Sources/WhiskyKit/Whisky/` contains bottle, program, shortcut, launch, and URL parsing models.
- `WhiskyKit/Sources/WhiskyKit/WhiskyWine/` contains runtime download, staging, installation, update checking, GPTK import, and runtime version models.
- `WhiskyKit/Sources/WhiskyKit/Wine/` contains Wine environment, prefix, registry, DLL override, backend, audio, and process helpers.
- `WhiskyKit/Sources/WhiskyKit/Diagnostics/` contains crash classification, issue URL building, problem report generation, diagnostic export, and system info.
- `WhiskyKit/Sources/WhiskyKit/Audio/`, `Discord/`, `Extensions/`, `GameDatabase/`, `Library/`, `PE/`, `Steam/`, `Troubleshooting/`, `Utils/`, and `Whisky/` hold the rest of the app support code.
- `WhiskyKit/Tests/WhiskyKitTests/` contains the Swift Testing/XCTest suite; there are 928 tests passing as of the Shard baseline.
- Internal names such as `WhiskyKit`, `WhiskyWineInstaller`, `WhiskyWineVersion`, `WhiskyURL`, and `WhiskyAppVersion` are intentionally retained for now; do not bulk-rename them without a separate migration plan.

### Engine structure (`engine/`)

- `engine/shard_engine.py` - App-facing sidecar entry point with `probe` and `extract` subcommands, JSON result protocol, status file writes, and cancellation handling.
- `engine/porter/repack.py` - FreeArc archive discovery, `setup.exe` payload extraction, `arc.ini` parser, decoder stage planning, and archive mapping.
- `engine/porter/extract.py` - Decoder prefix setup, streaming pipeline, nested `.fgpack` extraction, progress updates, and output size verification.
- `engine/porter/stagerun.py` - Helper runtime for FreeArc headers, file-mode decoders, pipe decoders, and parallel `4x4` block decoding.
- `engine/porter/fitgirl.py` - FitGirl app overlay, batch command sanitizing, run.exe command lists, wait-loop neutralization, Wwise `builder.exe` PCK rebuilds, mover/restore scripts, MD5 verification, layout repairs, and game executable detection.
- `engine/porter/paths.py` - Engine directory conventions and decoder Wine discovery.
- `engine/porter/runtime.py` - Logging and optional legacy runtime download for the engine CLI.
- `engine/porter/cli.py` - Older Porter CLI (`install`, `package`, `extract`, `setup`); the Shard app does not use this path for repacks.
- `engine/porter/game.py` and `engine/porter/package.py` - Legacy game detection and app/DMG packaging helpers inherited from Mac Game Porter.
- `engine/tools/` - Prebuilt `clshost.exe`, `fa-filter`, `fg-arc-map`, and `srep` binaries used by the app, plus `licenses/` for bundled release tools; `engine/tests/` contains the unit tests.
- `scripts/prepare-bundled-tools.sh` - Builds the release-only pruned Python 3.13.18 standalone runtime and the self-contained `innoextract` bundle under `engine/tools/`; these generated tools are gitignored.
- `scripts/install.sh` - Terminal installer that fetches the latest release DMG, verifies SHA-256, copies `Shard.app` to `/Applications`, and removes quarantine.
- `scripts/release.sh` - Shard release build, self-signed signing, verification, and DMG/checksum packaging script.

## Building, signing, and running

### Prerequisites on this development machine

- Xcode 27 or newer; the project targets macOS 15.0 and arm64.
- Swift Package Manager resolves PostHog, SemanticVersion, ArgumentParser, and documentation plugin dependencies from `Package.resolved`.
- Python 3 and `innoextract` are needed for the engine on a development Mac unless they are bundled inside the app.
- Rust and MinGW are only needed if rebuilding native helpers from `native/build.sh`; `engine/tools` already has prebuilt binaries.
- `swiftlint` is optional locally because the build phase can be skipped, and `swiftformat` is not required to build.

### Debug build and ad-hoc signing

```sh
cd /path/to/Shard
SKIP_SWIFTLINT_BUILD_PHASE=YES \
xcodebuild -project Whisky.xcodeproj -scheme Whisky -configuration Debug \
  -derivedDataPath "$PWD/.build" -destination 'platform=macOS,arch=arm64' \
  CODE_SIGNING_ALLOWED=NO build
codesign --force --deep --sign - \
  --entitlements "$PWD/Whisky/Whisky.entitlements" \
  "$PWD/.build/Build/Products/Debug/Shard.app"
open -na "$PWD/.build/Build/Products/Debug/Shard.app"
```

The product is `.build/Build/Products/Debug/Shard.app`, even though the Xcode target and scheme are still named `Whisky`.
The `Copy Shard Engine` build phase copies `engine/` to `Contents/Resources/ShardEngine` and removes `__pycache__`.
The `Embed WhiskyCmd` phase copies `ShardCmd`, `winetricks`, `verbs.txt`, and `cabextract` into the app resources.
The `Fill Missing Translations` phase fills missing compiled localization entries from English; its script is `scripts/fill-missing-translations.py`.
Use a clean app output or remove stale `.build/Build/Products/Debug/Shard.app` after asset renames so old resources such as `AppIcon.icns` do not remain in the bundle.

### Useful launch and test hooks

- `-ShardUITestMode` skips first-run setup and update checks for UI tests; `WhiskyUITests/UITestSupport.swift` passes it.
- `SHARD_OPEN_REPACK=/path/to/repack` opens the repack import sheet with that folder preselected on launch.
- `SHARD_DESTINATION=/path/to/parent` overrides the default repack destination.
- `SHARD_ENGINE_DIR=/path/to/engine` overrides the bundled engine directory for local testing.
- The default repack destination is `~/Games/Shard`, or the last saved `shardDestination` default, or the `SHARD_DESTINATION` override.

### Tests and checks

Run WhiskyKit tests:

```sh
cd WhiskyKit
swift test
```

Run engine tests:

```sh
cd engine
PORTER_TOOLS="$PWD/tools" python3 -m unittest discover -s tests -q
```

Run localization checks:

```sh
./scripts/british-english.py --check
./scripts/check-placeholder-translations.py
python3 scripts/fill-missing-translations.py --check .build/Build/Products/Debug/Shard.app/Contents/Resources
```

The baseline verification passed 928 WhiskyKit tests, 19 engine tests, the localization checks, a clean Debug build, ad-hoc codesign verification, app launch, and visual checks of Library, Settings, Setup, About, and the app icon.
Live extraction tests completed for Sleeping Dogs and Hollow Knight: Silksong.
Minecraft repacks that depend on WinRT text services still fail inside Wine, although extraction itself completed and verified 33,832 files; that failure is not an extraction bug.

## Release, signing, and install paths

Shard currently targets Apple Silicon and macOS 15 or newer.
Releases are distributed through GitHub Releases at `https://github.com/sherucon/Shard/releases` with tags such as `app-v0.1.0`.
The first release is `Shard 0.1.0` build `1`.
Shard has no paid Apple Developer Program membership and no Developer ID Application certificate.
Release builds are signed with the local self-signed code-signing identity named `Shard Release Signing` in the maintainer's login keychain.
The certificate subject is `CN=Shard Release Signing, O=Shard, C=US`, uses the code-signing extended key usage, and is trusted locally for code signing.
The private key never belongs in git; future releases on this machine require that login-keychain identity.
A self-signed signature is not Apple notarization: `spctl` rejects the release and browser downloads still need the macOS 15 Privacy & Security Open Anyway step, while a stable signing identity keeps the app's designated requirement stable across updates so TCC permissions do not reset as they do with ad-hoc signing.
The public experience is intentionally split into three install paths:
- Terminal script: `curl -fsSL https://raw.githubusercontent.com/sherucon/Shard/main/scripts/install.sh | bash` downloads the latest release DMG, verifies its SHA-256, installs `/Applications/Shard.app`, and removes `com.apple.quarantine` so no Gatekeeper prompt appears.
- Homebrew tap: `sherucon/homebrew-shard` provides the `shard` cask; users run `brew tap sherucon/shard` and `brew install --cask shard`.
- Direct DMG: `Shard-<version>-arm64.dmg` shows only `Shard.app` on the left and the Applications shortcut on the right, with a custom Shard background, arrow, and caption; license and notice files live inside the app bundle, and the one-time System Settings Open Anyway instructions live in the release notes and README.
`scripts/prepare-bundled-tools.sh` fetches pinned `cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz` with its SHA-256, prunes it to about 27 MB uncompressed, verifies engine imports and all 19 engine tests with it, collects `innoextract` plus xz/Boost/zstd dylibs into `engine/tools/inno-deps` (about 2.5 MB), rewrites install names to `@loader_path`, and ad-hoc signs generated tools for local execution.
Release builds re-sign bundled code with the `Shard Release Signing` identity and copy `LICENSE` and `NOTICE.md` into the app Resources; `engine/tools/licenses/` is already inside the app engine resources.
The app sets `PYTHONDONTWRITEBYTECODE=1` and `PYTHONNOUSERSITE=1` for the engine so Python never writes `__pycache__` into the signed app bundle and never loads user site packages.
`scripts/release.sh <version>` checks the project version and signing identity, prepares bundled tools, performs a clean Release arm64 build with `CODE_SIGNING_ALLOWED=NO`, signs bundled Mach-O files, the Quick Look extension, and the app with entitlements, verifies with `codesign --verify --deep --strict`, and writes `build/release/Shard-<version>-arm64.dmg` and its `.sha256`.
Publishing a release requires committing and pushing `main`, tagging `app-v<version>`, creating a GitHub release with the DMG and checksum, and updating `sherucon/homebrew-shard`'s `Casks/shard.rb` version and SHA-256.
The terminal installer resolves the latest tag from `https://github.com/sherucon/Shard/releases/latest` and expects assets named `Shard-<version>-arm64.dmg` and `Shard-<version>-arm64.dmg.sha256`.
The Homebrew cask URL expects the tag `app-v<version>` and the same DMG filename.
No release artifacts or source-build install path are offered besides those three install methods.

## Branding and localization rules

The user-visible product is always Shard, and the Wine runtime is always ShardWine.
All localized values and permission prompts should use Shard/ShardWine instead of Whisky/WhiskyWine.
The app icon is `Shard.icon` and the Quick Look thumbnail asset is generated from the Shard icon at `WhiskyThumbnail/Icons.xcassets/Icon.imageset/512R512x1.png`.
The accent color is purple from the Shard icon; because the owner's system accent may be Blue, key SwiftUI controls explicitly use `Color("AccentColor")` and root scenes apply `.tint(Color("AccentColor"))`.
The app version is `0.1.0` build `1` (`MARKETING_VERSION = 0.1.0`, `CURRENT_PROJECT_VERSION = 1`).
Copyright text is `Copyright © Shard contributors. Based on Whisky (GPL-3.0).`
The main bundle identifier is `com.shard.Shard`, the CLI bundle identifier is `com.shard.Shard.Cmd`, and the thumbnail identifier is `com.shard.Shard.Thumbnail`.
The URL scheme is only `shard://`; legacy `whisky://` was removed from `Info.plist` and `WhiskyURL.scheme`.
The CLI executable is copied as `ShardCmd` and the app menu's Install Shard CLI action creates `/usr/local/bin/shard`.
The CLI type and help were renamed to Shard, and its command name is `shard`; the source directory/file `WhiskyCmd/Main.swift` remains upstream-named.
Do not restore legacy Whisky bottle migration code, menu items, sheets, tests, or strings.
Do not restore the Sparkle app updater, `SUFeedURL`, `SUPublicEDKey`, `SUEnableAutomaticChecks`, or dead app-update UI.
App updates are distributed manually through GitHub Releases until a new updater is deliberately chosen.
Runtime update checks and Beta Engine update checks still use the upstream runtime feed and remain functional.
`Info.plist` contains `PostHogProjectToken` for Shard's public PostHog project; telemetry remains strictly opt-in and unset until the user grants consent.
Do not print the PostHog token in user-facing output or commit other secrets.

### Brand strings that intentionally remain internal

- Directory and module names: `Whisky/`, `WhiskyKit/`, `WhiskyCmd/`, `WhiskyThumbnail/`, `Whisky.xcodeproj`.
- Swift types and symbols: `WhiskyApp`, `WhiskyKit`, `WhiskyURL`, `WhiskyAppVersion`, `WhiskyWineInstaller`, `WhiskyWineVersion`, `WhiskyWineSetupDiagnostics`, `WhiskyMenuBarView`, and similar upstream symbols.
- Runtime and resource identifiers: `WhiskyWineVersion.plist`, `WhiskyWineVersion` user defaults keys, `WhiskyKit_WhiskyKit.bundle`, and the target/product name `WhiskyThumbnail.appex`.
- Internal source files and comments retain upstream copyright headers and license text.
- This split is deliberate: rebrand what users see and interact with, keep internal names stable until a separate migration can update code, tests, data, and upstream merge conflicts together.

### Branding audit

Before finishing a branding-sensitive change, search for leftover visible Whisky text:

```sh
rg -n -i 'whisky' Whisky WhiskyKit/Sources WhiskyCmd --glob '!*.xcstrings' --glob '!*.json'
```

For the string catalogs, verify that no localized value contains `Whisky` or `WhiskyWine` and that removed keys are not still referenced.
`scripts/british-english.py --check` must pass after adding or changing English keys.
Do not replace the French phrase `whisky` in `configDpi.previewText`; it is the ordinary French word in a typography preview.
Upstream URLs in `DistributionConfig.swift`, `BetaEngine.swift`, and runtime tests are intentional because Shard still consumes the upstream runtime feed.

## Changes made over the upstream Whisky base

The full committed diff is available with `git diff db800ed..HEAD`; the summary below groups the changes an agent needs to understand.

### Repack import UI and app integration

- Added `Whisky/Repack/RepackImportView.swift`, `RepackImportModel.swift`, and `ShardEngine.swift`.
- Added an Add FitGirl Repack button to the main toolbar (`toolbar.addRepack`) and the empty-library state (`empty.addRepack`), plus the `SHARD_OPEN_REPACK` launch hook.
- Added a staged import sheet with folder selection, probe review, required and optional part listing, selectable optional parts, destination choice, free-space check, game name, and progress/log display.
- Added overall extraction progress and current-part progress, elapsed time, seconds since last update, live engine stderr log, and Cancel Extraction.
- Added `BottleVM.createBottleAt` to create and initialize a bottle at an explicit destination directory before extraction.
- Added bottle scanning of `drive_c/Games` in `Bottle.swift` so games extracted by repacks appear in the bottle.
- Added automatic game executable pinning after extraction: `fitgirl.find_game_executable` reports `game_executable`, `RepackImportModel.pinGameExecutable` pins it in bottle settings, and the existing Sleeping Dogs test bottle was pinned to `DE/sdhdship.exe`.
- Added cancellation cleanup that terminates the engine process, kills the temporary bottle's Wine processes, removes the partial bottle and registry entry, and deletes the work directory.
- Added `ShardEngine` environment setup for engine path, work path, decoder runtime path, Python path, and result parsing.
- Added `ShardProbeReport`, `ShardExtractResult`, `ShardStatus`, and the snake_case JSON decoding used by the Swift bridge.

### Extraction engine and native helpers

- Added the full `engine/shard_engine.py` and `engine/porter/` package.
- Added archive mapping with `fg-arc-map`, FreeArc native decoding with `fa-filter`, SREP decoding with `srep`, CLS plugin hosting through `clshost.exe` under Wine, and nested `.fgpack` extraction.
- Added FitGirl post-processing for setup `app/` overlays, `build*.bat` sanitizing and execution, `run.exe` command-list rewriting, wait-loop neutralization, Wwise PCK rebuilding, mover/restore scripts, final MD5 verification, duplicate/edition layout repair, and staging cleanup.
- Added native source/build files under `native/` (Rust `freearc-map`, `fa-filter.cpp`, `clshost.c`, `patch_srep.py`, and `build.sh`) and committed prebuilt binaries under `engine/tools/`.
- Added engine tests under `engine/tests/`.
- Added the `Copy Shard Engine` build phase to copy `engine/` into `Contents/Resources/ShardEngine`.

### Bottle and runtime behavior

- Added `BottleVM.createBottleAt` and the `BottleCreationError.destinationExists` case.
- Changed `Bottle` program scanning to include `drive_c/Games`.
- Kept upstream runtime download and Beta Engine flows intact, but all display names and diagnostics use ShardWine.
- Updated `ShardEngine.decoderWineRoot` to use only Shard's own `com.shard.Shard/Libraries/Wine`; it does not fall back to Whisky in the app path.
- The standalone engine CLI in `engine/porter/paths.py` still has a developer fallback to `~/Library/Application Support/com.franke.Whisky/Libraries/Wine` if `PORTER_DECODER_WINE` is not set; the app sets `PORTER_DECODER_WINE` explicitly, and the fallback should not be treated as permission to touch Whisky.

### Removed upstream features

- Removed `Whisky/Views/MigrateBottlesSheet.swift`, `WhiskyKit/Sources/WhiskyKit/Whisky/LegacyBottleImport.swift`, `LegacyBottleImportTests.swift`, the automatic first-run migration offer, the File menu migration command, and all migration localization keys.
- Removed `Whisky/Views/SparkleView.swift`, `Whisky/Utils/SparkleUpdaterDelegate.swift`, the Sparkle package dependency and resolved pin, `SUFeedURL` and `SUPublicEDKey` in `Info.plist`, the app-update menu item, and the dead "check for Whisky updates" settings toggle.
- Removed the upstream Discussions link and `discussionsURL`; Report a Problem still prepares a local ZIP, copies the report, and opens the Shard issue URL.
- Removed inherited GitHub Actions workflows and `.github/FUNDING.yml` as part of making Shard standalone; see the automation state above.

### Branding and identity changes

- Replaced the app icon with `Shard.icon` and rebuilt the Quick Look thumbnail icon from the Shard icon.
- Changed the accent color asset to purple derived from the Shard icon and added explicit accent tints on key UI surfaces.
- Set app version to `0.1.0 (1)` and updated copyright/build identifiers.
- Changed app display name and product name to Shard where user-facing.
- Renamed the copied CLI executable to `ShardCmd` and its installed command to `shard`.
- Changed URL scheme handling to `shard` only.
- Rebranded localization catalogs (main catalog and permission catalog), including removing stale `(frankea/Whisky#41)` and `(frankea/Whisky#42)` parenthetical references.
- Rebranded diagnostics, report titles, archive names, crash log prefixes, log headers, truncation markers, and report markers.
- Rebranded Discord presence text and assets (`shard` / `Shard`) and the Discord environment override to `SHARD_DISCORD_CLIENT_ID`.
- Renamed `WhiskyDiscordBridge.exe` to `ShardDiscordBridge.exe` and `WhiskyAudioTest.exe` to `ShardAudioTest.exe`, updating package resources, tests, and scripts.
- Rebranded GameDB provenance text from "Whisky knowledge base" to "Shard knowledge base" and author/notes references to Shard Community/Shard where they are displayed, while retaining upstream reference URLs as citations.
- Changed logger subsystems, notification names, and error domains from `com.franke.Whisky` and other upstream variants to `com.shard.Shard`-based identifiers, and renamed temp-file prefixes to `shard-*`, where they affect app behavior or visible logs.
- Updated `WhiskyThumbnail` bundle ID to `com.shard.Shard.Thumbnail`.
- Updated `AppDelegate` move target to `/Applications/Shard.app`.
- Updated the CLI help type and text from Whisky to Shard.

### Telemetry and updater state

- Added the PostHog project token under `PostHogProjectToken` in `Whisky/Info.plist`.
- Kept the existing opt-in telemetry architecture in `Whisky/Utils/Telemetry.swift`; no telemetry is sent unless consent is granted.
- The Telemetry file logs only a short token prefix, never the full token; preserve that behavior.
- The README and SECURITY.md were updated to describe Shard telemetry and the removed Sparkle updater.

### Repository and issue metadata

- Updated `.github/ISSUE_TEMPLATE/bug.yml`, `config.yml`, `feature-request.yml`, `game-compatibility.yml`, and `game-config-submission.yml` for `sherucon/Shard`.
- Renamed `whisky-version` issue form field IDs to `shard-version` and updated `IssueURLBuilder`, tests, and the UI report marker.
- Updated README, NOTICE, SECURITY, issue links, and `.gitignore` audio-test output path.
- Added `Whisky/Repack/` and `engine/` to the repository.
- Added `Shard.icon/` and `images/Shard.png`.
- Pushed the initial Shard commit to public `sherucon/Shard/main` with Issues enabled.

## Engine architecture in detail

### Engine contract

`ShardEngine` launches `python3 engine/shard_engine.py probe <repack> --work <work>` or `extract <repack> <output> --work <work> --jobs 4 [--skip part1,part2] [--delete-archives]`.
The app looks for the bundled engine at `Contents/Resources/ShardEngine` or `SHARD_ENGINE_DIR`.
Python is resolved from `engine/tools/python/bin/python3` first, then `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, and `/usr/bin/python3`.
Human-readable logs go to stderr with a `[shard-engine]` prefix.
The final result line is printed to stdout as `SHARD_RESULT <json>`.
The app decodes that JSON with `JSONDecoder.keyDecodingStrategy = .convertFromSnakeCase` into `ShardProbeReport` or `ShardExtractResult`.
Progress is written atomically to `<work>/status.json` with fields such as `phase`, `archive`, `archive_index`, `archive_count`, `file`, `written`, `total`, `read`, `compsize`, `overall_done`, `overall_total`, `seconds`, `updated`, and `error`.
The app polls `status.json` about every 450 ms and reads the stderr log file for the live log view.
The engine runs its own decoder Wine prefix under the work directory and never runs `setup.exe`.
`innoextract` is taken from `PORTER_TOOLS/innoextract` if bundled, otherwise from PATH; extracted payload goes into `<work>/payload/{tmp,app}` with `tmp` containing `arc.ini`, decoder DLLs/EXEs, and `builder.exe`, and `app` containing files FitGirl's installer places in the game folder.

### Probe behavior

- Requires a directory containing `setup.exe` and at least one FreeArc archive (`.bin`, `.arc`, or `.0` recognized by the FreeArc footer).
- Suggests a game name from the folder name by stripping FitGirl Repack tokens.
- Maps every archive with `fg-arc-map` into blocks, file entries, methods, raw sizes, and counts.
- Finds `MD5/fitgirl-bins.md5` or top-level `fitgirl-bins.md5` without hashing parts.
- Marks parts whose filename contains an optional/selective token as optional.
- Reports missing required and missing optional parts separately; missing required parts block starting.
- Extracts and reads `setup.exe` with `innoextract -s -d` into the probe work directory during probing to inspect payload tools and `arc.ini`.
- Reports expected `build*.bat`, `mover.bat`, `fitgirl*.txt`, and `restore*.bat` scripts and payload app files.
- Preflights every selected archive's method chain against the payload's actual decoders using `repack.plan_chain`; unsupported methods become probe errors instead of mid-extraction failures.
- Reports `peak_bytes_deleting_parts` (`repack.peak_extra_bytes`): the peak free space the extracted files need when each part is deleted right after it is extracted, taking parts in listed order.
- Writes a JSON report with `ok`, `suggested_name`, `archives`, sizes, methods, `payload`, `scripts_expected`, `md5_manifests`, `part_manifest`, `parts`, `missing_required`, `missing_optional`, `warnings`, and `errors`.

### Extraction pipeline

- `shard_engine.py` installs cancellation handlers at startup, puts itself in its own process group, and on SIGTERM/SIGINT sends SIGTERM to the process group before exiting as cancelled.
- `Extractor.prepare()` creates a temporary decoder Wine prefix under `<work>/decoder-prefix`, initializes it with `wineboot -i` only when missing, copies the setup payload's `tmp` directory to `<prefix>/drive_c/unpack`, copies `clshost.exe` there, parses `arc.ini`, and starts a persistent `wineserver -p`.
- `Extractor.run()` maps all non-skipped archives, computes overall raw bytes, tracks completed archives in `<work>/extracted.json`, and extracts each block unless its archive is already complete.
- A block is mapped into a decoder chain by `plan_chain` in reverse encode order, then streams from the archive offset and compressed size through the stage pipeline into output paths.
- Each stage writes its stderr to `<work>/logs/<label>.seg<segment>.<stage>.<method>.log`.
- The extractor writes each file while checking the exact expected size and errors if a stream ends early or produces extra bytes.
- `Extractor.run()` keeps every archive's block list in `Extractor.archive_blocks`; `Extractor.verify()` and `fitgirl._required_tops()` (through `postprocess(archive_files=...)`) use those lists instead of re-reading the parts, because the parts may already be deleted.
- With `--delete-archives` (the opt-in `shardDeleteArchivesAfterExtract` setting), the engine first hashes every selected part against `fitgirl-bins.md5` (`repack.verify_part_hashes`, status phase `checking repack parts`) and stops before deleting anything if a part is wrong or unlisted, if the manifest exists but cannot be read, or if the manifest lists a non-optional part that is missing from the folder (for example one deleted by an earlier run); only a truly absent manifest logs a warning and continues. After a cancelled or failed import with the setting on, the app's Back to Repack re-probes the folder so missing parts block Start. Each part is then deleted once all the files it lists are on disk at the expected size (`Extractor._delete_archive`); a part that cannot be deleted is logged and left. Skipped optional parts, `setup.exe`, and the `MD5` folder are never touched. Deleted names are returned as `deleted_archives`.
- After extraction, `Extractor.verify()` checks that every non-directory archive entry exists with the expected size before declaring verification complete.
- `Extractor.unpack_embedded_archives()` finds FreeArc `.fgpack` files inside the extracted tree, unpacks them in place, verifies every listed output's size, and removes the wrapper; it repeats up to five passes for nested wrappers.
- `fitgirl.postprocess()` runs after raw extraction and nested archive unpacking; its final status phases are surfaced in the app as post-processing, verifying, and cleaning steps.
- Work dirs live under `~/Library/Application Support/com.shard.Shard/RepackWork` as `probe-<folder>` or `extract-<slug>` and are reset before a new run.

### Decoder planning and native helpers

- FreeArc chains are split on `+` and planned from right to left.
- Native methods handled by `fa-filter` include `delta`, `dispack`, `dispack070`, `lzma`, `lzma2`, `exe`, `bcj`, `dict`, `rep`, `lzp`, `tor`, `tornado`, `grzip`, `mm`, `tta`, `ppmd`, `lz4`, and `storing`.
- `srep` is handled by the native `srep` binary with hash verification disabled (`-hash-`) because this build mis-verifies the seeded VMAC block checksum while decoding correctly.
- `4x4` chains are split into the `4x4:<params>` wrapper and inner method; `stagerun.py` decodes blocks in a bounded thread pool and preserves output order, handling each block's stored/uncompressed short form.
- External `arc.ini` entries whose command executable exists in the payload become `pipe`, `seek`, or `files` stages depending on stdin/stdout placeholders and temp-file naming.
- If an `arc.ini` entry names a tool the payload does not ship, planning falls through to a matching `cls-<method>.dll` or native FreeArc implementation instead of failing on stale shared config.
- `xtool`/`rtool`-style seekable tools use a real input file or FIFO rather than a pipe because they seek on their input.
- `files` stages work on the temp file names declared in `arc.ini` (`packedfile`/`datafile`).
- Generic CLS decoder DLLs are hosted by `clshost.exe` under Wine; `msc` needs a real input file (`filepipe`).
- The `lolly`/`lol` CLS family prefers the standalone `cls-<method>_x64.exe` (then `_x86.exe`) in file mode with `d in.bin out.bin` because the x86 CLS wrapper spawns a child that deadlocks under Wine.
- `stagerun.py` handles FreeArc's 1-byte header convention, file-based decoder retries, pipe pumping, and Wine executable path substitution (`C:\unpack\<exe>`).

### FitGirl post-processing

- `overlay_app()` copies every file from the extracted setup `app/` directory into the game output, matching what FitGirl's installer normally places there.
- `find_postprocess_scripts()` looks for sorted `build*.bat` files first in `work/work` and then `work`, and finds `mover.bat` in mover/work locations.
- `find_restore_scripts()` looks for `restore*.bat` in `restore`, output root, `work`, or `work/work`.
- `prepare_build_script()` rewrites the literal `fitgirl2-path` to the real tool parent directory in Windows path form.
- It drops `countdown.exe`/sleep lines, HTTP/bit.ly URL lines, and unsupported `run.exe` lines; it rejects dangerous commands through the `FORBIDDEN` regex such as format, diskpart, shutdown, PowerShell, reg add/delete, taskkill, and recursive forced delete.
- For `run.exe <url> <file.txt> <workers>` lines it reads the referenced command list, sanitizes each line, infers the correct working directory by voting over files referenced by bare name or relative path, writes a staged command list under `<work>/scripts/cmdlists`, and replaces the `run.exe` call with a run of the staged script; worker counts are raised to a bounded target when appropriate.
- It neutralizes FitGirl polling loops of the form `if not exist X goto label`: if the file exists it is skipped, if an earlier step in the script produces it the loop stays, and if nothing produces it the loop is replaced with a jump past the label so missing optional inputs cannot hang.
- `_run_batch()` runs each staged batch file with `wine cmd /c <windows path>` in the chosen working directory and writes combined output to the postprocess log; strict build scripts fail on nonzero exit, while mover and restore scripts log warnings and continue.
- `run_builders()` finds every `*.pck.map` outside staging folders, parses the count-prefixed map entries, verifies matching `.pck.sml` and `.fga` inputs, runs the payload's `builder.exe` under Wine in the map directory, expects size `sml size + sum(fga sizes)`, and logs build progress.
- `mover.bat` and `restore*.bat` run after builders with non-strict handling because optional selective-download parts may be intentionally absent.
- `verify_fitgirl_files()` reads `fitgirl.md5` and `*.addon` manifests, skips entries under top-level names not supplied by selected archives, verifies existing files by MD5, and fails with a `fitgirl-md5-failures.log` if any required file is missing or mismatched.
- For missing or mismatched manifest files, verification searches other copies with the same basename and expected hash; it moves top-level staging duplicates into the edition folder and links/copies shared files from another edition folder, matching FitGirl's shared-file behavior.
- If all verified files live inside exactly one edition subfolder (for example `DE/`), leftover loose root files such as a crack `.ini` are moved into that edition folder and empty staging directories are pruned.
- `postprocess()` removes `work/`, `mover/`, and `done.rpf` after verification and returns whether any installer-specific step ran.

### Executable detection and auto-pin

`fitgirl.find_game_executable()` walks the output tree, excludes helper folders such as `_Redist`, `redist`, `__installer`, `support`, `directx`, `dotnet`, `vcredist`, `commonredist`, `work`, `mover`, `restore`, and `temp`, excludes helper executable names such as uninstallers, setup, redist, crash handlers, DX setup, language selectors, dotnet, and vcredist, and selects the largest remaining `.exe`.
It returns a POSIX path relative to the game output folder in `ShardExtractResult.gameExecutable`.
`RepackImportModel.pinGameExecutable` checks `bottle.programs`, marks the matching program pinned, or appends a `PinnedProgram` into `bottle.settings.pins` so the bottle opens on the game rather than requiring manual discovery.
The existing Sleeping Dogs test bottle was pinned to `DE/sdhdship.exe` because root `sdhdship.exe` is the wrong launch layout for that repack.

### Cancellation and cleanup

The app terminates the engine process and waits briefly before sending SIGKILL if needed.
The engine's SIGTERM handler kills its process group so Wine decoder children stop.
On cancellation, `RepackImportModel.cleanupCancelledImport()` kills the current bottle's Wine processes, removes the bottle from `BottleOperations` with file deletion, deletes the temporary work directory, and clears the partial result.
Always verify cleanup does not leave a partial bottle registered in `~/Library/Containers/com.shard.Shard/BottleVM.plist`.

### Known engine gaps and risks

- Release builds bundle a pruned Python 3.13.18 runtime and `innoextract` plus dylibs; local Debug builds fall back to Homebrew Python and `innoextract` when `scripts/prepare-bundled-tools.sh` has not populated `engine/tools/`.
- The engine does not execute `_Redist` redistributables or replicate FitGirl installer registry entries and Start Menu/Desktop shortcuts.
- An import that fails or is cancelled after parts were deleted cannot be resumed: the parts are gone and cancel still removes the partial bottle. The Settings warning says so; there is no resume path.
- The app's free-space check needs the estimate plus 10 GB (`RepackImportModel.freeSpaceMarginBytes`) because the engine stops when under 8 GB is free (`MIN_FREE_GB`). The lower peak estimate is used only when the setting is on and the repack is on the destination's volume.
- Just before a part is deleted the engine appends its name to a hidden `.shard_parts_deleted` file in the repack folder. `probe` and `extract` both refuse a repack while any part listed there is missing (`deleted_parts_missing` in the probe result), so a partial run on a repack without `fitgirl-bins.md5` cannot look complete. Parts that are downloaded again clear the refusal. The app reads the same file to word its cancel and failure screens, and Back to Repack always probes the folder again.
- The free-space estimates count only extracted files. The native `srep` decoder can also write a scratch file (`srep-virtual-memory.tmp` in the decoder prefix's `drive_c/unpack`) while a part is being decoded; it removes the file when it exits. On a 224 GB repack this reached about 17 GB and 21 GB on two parts, which can push free space under `MIN_FREE_GB` even when the estimate passed. Its size is not known from the archive map, so it is not in the estimate yet.
- Optional selective-download parts are skipped via `--skip`, and missing optional mover files log warnings, but live optional LE installs have not been fully tested.
- FitGirl is supported only; DODI and other repackers need new probe/planning work.
- Some GameDB entries were inherited from upstream and may carry upstream-specific assumptions or references.
- The inherited `engine/porter/cli.py`, `runtime.py`, `game.py`, and `package.py` are older Mac Game Porter paths; do not confuse them with the app's `shard_engine.py` sidecar.
- The `upstream` merge is intentionally manual and currently pending 8 upstream commits as of 2026-12-23.

## Local development notes

The owner's active development volume is `/Volumes/Disk`, and the Shard checkout is `/Volumes/Disk/Shard` on this machine.
The built Debug app in this environment is `/Volumes/Disk/Shard/.build/Build/Products/Debug/Shard.app`; Release builds are written under `/Volumes/Disk/Shard/build/release/`.
Shard's runtime normally lives under `~/Library/Application Support/com.shard.Shard/Libraries` and `D3DMetal`; do not recreate the earlier dev symlinks to `~/Library/Application Support/com.franke.Whisky`, because those would let runtime updates write into the other app.
The Shard container at `~/Library/Containers/com.shard.Shard/BottleVM.plist` holds the Shard bottle registry, and the Sleeping Dogs test bottle is under the owner's external bottle folder pinned to `DE/sdhdship.exe`; the external bottle files are preserved when Shard's app-support state is cleared for fresh-install testing.
After release testing, Shard's app-support state, container, preferences, caches, logs, and any `/Applications/Shard.app` test install are cleared so the owner can install a fresh GitHub release and test first-run runtime download from a clean slate.
Treat `/Applications/Whisky.app` and `com.franke.Whisky` as read-only external state even when debugging an isolation issue.
If you need to inspect a running app, verify the process path ends in `.build/Build/Products/Debug/Shard.app` before sending signals; do not kill Whisky processes.
