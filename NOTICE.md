# Shard notices

Shard is a fork of **Whisky** (`Whisky-App/Whisky` and the active community fork `frankea/Whisky`, tag `app-v3.10.5`).

Whisky is Copyright © Whisky contributors and is licensed under the GNU General Public License v3.0. Shard is distributed under the same license; see `LICENSE`. The original copyright headers in source files remain in place.

The `engine/` directory includes code adapted from the Mac Game Porter project's unpacker engine and the `freearc-map` Rust crate (MIT licensed; see `native/freearc-map/LICENSE`). It invokes decoder tools extracted at runtime from the user's own repack `setup.exe`; those tools are not bundled by Shard.

The native helpers in `native/` are built from open-source components (FreeArc, SREP, and the Shard/Mac Game Porter `freearc-map`, `fa-filter`, and `clshost` sources). See `native/build.sh` and upstream project licenses before redistributing binaries.

Release builds bundle a pruned CPython 3.13 standalone runtime (Python Software Foundation License 2.0), `innoextract` (zlib-style license), Boost libraries (Boost Software License 1.0), liblzma/xz (public domain), and zstd (BSD-style license). Their license texts are included in `engine/tools/licenses/` and copied into the app bundle and DMG; see `scripts/prepare-bundled-tools.sh` for the pinned runtime source and checksum.

Apple's Game Porting Toolkit / D3DMetal and the WhiskyWine runtime are not covered by Shard's GPL license. They are used through Whisky's runtime integration and remain subject to their own terms; Shard does not bundle Apple's binaries.
