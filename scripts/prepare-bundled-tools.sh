#!/bin/bash
#
#  prepare-bundled-tools.sh
#  Shard
#
#  Prepares the self-contained Python runtime and innoextract bundle used in
#  Shard releases. The generated files live under engine/tools and are ignored
#  by git; they are copied into Shard.app by the Copy Shard Engine build phase.
#
#  Usage: scripts/prepare-bundled-tools.sh [--force]

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="$ROOT/engine/tools"
FORCE=0
[[ "${1:-}" == "--force" ]] && FORCE=1

PYTHON_VERSION="3.13.18"
PYTHON_RELEASE="20261215"
PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PYTHON_RELEASE}/cpython-${PYTHON_VERSION}+${PYTHON_RELEASE}-aarch64-apple-darwin-install_only_stripped.tar.gz"
PYTHON_SHA256="d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/shard-bundled-tools.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

prepare_python() {
    local dest="$TOOLS/python"
    local marker="$dest/.shard-python-version"
    if [[ "$FORCE" -eq 0 ]] && [[ -x "$dest/bin/python3" ]] && [[ -f "$marker" ]] && [[ "$(cat "$marker")" == "$PYTHON_VERSION" ]]; then
        echo "Python $PYTHON_VERSION already prepared at $dest"
        return
    fi

    local tar="$TMP/python.tar.gz"
    echo "Downloading Python $PYTHON_VERSION standalone runtime..."
    curl -fsSL "$PYTHON_URL" -o "$tar"
    printf '%s  %s\n' "$PYTHON_SHA256" "$tar" | shasum -a 256 -c -

    mkdir -p "$TMP/python-unpack"
    tar -xzf "$tar" -C "$TMP/python-unpack"
    local src="$TMP/python-unpack/python"
    local lib="$src/lib/python3.13"

    # Keep the runtime small: the engine only uses the standard library, no
    # pip, Tk, IDLE, tests, headers, or embedding libraries.
    rm -rf \
        "$src/include" \
        "$src/share" \
        "$src/lib/pkgconfig" \
        "$src/lib/libpython3.13.tbd.in" \
        "$src/lib/libpython3.13.dylib" \
        "$src/lib"/libtcl* "$src/lib"/libtk* \
        "$src/lib"/tcl* "$src/lib"/tk* "$src/lib"/itcl* "$src/lib"/thread* \
        "$lib/site-packages" \
        "$lib/ensurepip" \
        "$lib/idlelib" \
        "$lib/tkinter" \
        "$lib/turtledemo" \
        "$lib/pydoc_data" \
        "$lib/test" \
        "$lib/venv" \
        "$lib/wsgiref" \
        "$lib/xmlrpc" \
        "$lib/sqlite3" \
        "$lib/dbm" \
        "$lib/curses" \
        "$lib/ctypes" \
        "$lib/config-3.13-darwin" \
        "$lib/turtle.py"

    find "$src" -type d -name '__pycache__' -prune -exec rm -rf {} +
    rm -f "$src"/bin/idle* "$src"/bin/pip* "$src"/bin/pydoc* \
        "$src"/bin/python3.13-config "$src"/bin/python3-config
    rm -f "$lib"/lib-dynload/_sqlite3* "$lib"/lib-dynload/_tkinter* \
        "$lib"/lib-dynload/_curses* "$lib"/lib-dynload/_dbm* \
        "$lib"/lib-dynload/_gdbm* "$lib"/lib-dynload/readline*

    rm -rf "$dest"
    mkdir -p "$TOOLS"
    mv "$src" "$dest"
    printf '%s\n' "$PYTHON_VERSION" > "$marker"

    # Verify the pruned runtime imports every module the engine needs and runs
    # the engine unit tests in place.
    PYTHONDONTWRITEBYTECODE=1 "$dest/bin/python3" -B -c '
import sys, argparse, json, re, os, shutil, subprocess, pathlib, hashlib, tarfile, time, signal, threading
import struct, tempfile, collections, urllib.request, concurrent.futures, mmap, dataclasses, shlex, unittest
print("Python", sys.version.split()[0], "imports OK")
'
    (cd "$ROOT/engine" && PORTER_TOOLS="$TOOLS" PYTHONDONTWRITEBYTECODE=1 \
        "$dest/bin/python3" -B -m unittest discover -s tests -q)
    echo "Prepared Python $PYTHON_VERSION at $dest ($(du -sh "$dest" | awk '{print $1}'))"
}

prepare_innoextract() {
    local binary="$TOOLS/innoextract"
    local deps="$TOOLS/inno-deps"
    local marker="$TOOLS/.shard-innoextract-version"
    local brew_bin
    brew_bin="$(command -v innoextract || true)"
    if [[ -z "$brew_bin" ]]; then
        echo "error: innoextract not found on PATH; install it with: brew install innoextract" >&2
        exit 1
    fi
    local version
    version="$("$brew_bin" --version | head -1)"
    if [[ "$FORCE" -eq 0 ]] && [[ -x "$binary" ]] && [[ -d "$deps" ]] && [[ -f "$marker" ]] && [[ "$(cat "$marker")" == "$version" ]]; then
        echo "$version already prepared at $binary"
        return
    fi

    python3 - "$brew_bin" "$TOOLS" <<'PY'
import os
import shutil
import subprocess
import sys
from pathlib import Path

src = Path(sys.argv[1]).resolve()
tools = Path(sys.argv[2])
binary = tools / "innoextract"
deps = tools / "inno-deps"

def otool_deps(path):
    out = subprocess.check_output(["otool", "-L", str(path)], text=True)
    return [line.strip().split(" ", 1)[0] for line in out.splitlines()[1:] if line.strip()]

def is_local(path):
    return path.startswith("/opt/homebrew/") or path.startswith("/usr/local/")

if deps.exists():
    shutil.rmtree(deps)
deps.mkdir(parents=True)
shutil.copy2(src, binary)
binary.chmod(0o755)

copied = {}

def copy_dependency(path, base_dir=None):
    # Resolve @loader_path references against the library that references them.
    if path.startswith("@loader_path/"):
        if base_dir is None:
            return
        path = str(Path(base_dir) / path[len("@loader_path/"):])
    if not is_local(path):
        return
    name = Path(path).name
    if name in copied:
        return
    real = Path(os.path.realpath(path))
    if not real.is_file():
        raise SystemExit(f"missing dependency: {path}")
    dest = deps / name
    shutil.copy2(real, dest)
    dest.chmod(0o755)
    copied[name] = real
    for dep in otool_deps(real):
        if is_local(dep):
            copy_dependency(dep)
        elif dep.startswith("@loader_path/"):
            copy_dependency(dep, real.parent)

binary_deps = otool_deps(binary)
for dep in binary_deps:
    copy_dependency(dep)

# Rewrite the binary to look beside itself in inno-deps.
for dep in binary_deps:
    if is_local(dep):
        subprocess.run(["install_name_tool", "-change", dep,
                        f"@loader_path/inno-deps/{Path(dep).name}", str(binary)], check=True)
    elif dep.startswith("@loader_path/"):
        subprocess.run(["install_name_tool", "-change", dep,
                        f"@loader_path/inno-deps/{Path(dep).name}", str(binary)], check=True)

for name, real in sorted(copied.items()):
    dest = deps / name
    subprocess.run(["install_name_tool", "-id", f"@loader_path/{name}", str(dest)], check=True)
    for dep in otool_deps(real):
        if is_local(dep):
            new = f"@loader_path/{Path(dep).name}"
        elif dep.startswith("@loader_path/"):
            new = dep
        else:
            continue
        subprocess.run(["install_name_tool", "-change", dep, new, str(dest)], check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", str(dest)], check=True)

subprocess.run(["codesign", "--force", "--sign", "-", str(binary)], check=True)

# Ensure no Homebrew path leaked into the copied binaries.
for path in [binary, *sorted(deps.iterdir())]:
    bad = [d for d in otool_deps(path) if is_local(d)]
    if bad:
        raise SystemExit(f"{path} still references Homebrew: {bad}")
PY

    local out
    out="$("$binary" --version | head -1)"
    echo "Prepared innoextract at $binary ($out)"
    du -sh "$binary" "$deps"
    rm -f "$marker"
    printf '%s\n' "$out" > "$marker"
}

prepare_python
prepare_innoextract
