"""Engine logging and optional legacy decoder-runtime download."""
import hashlib
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

from . import paths

# Shard normally uses the WhiskyWine runtime installed by the app. This is only
# a fallback for running the engine from a checkout without Whisky installed.
RUNTIMES = {
    'wine-staging': {
        'url': 'https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.18/wine-staging-11.18-osx64.tar.xz',
        'sha256': 'b63704b91af269bc026a87f12bd297c4a50caaf570c322e600b6621ef918f127',
        'check': paths.DECODER_WINE / 'bin/wine',
    },
}
NATIVE_TOOLS = ['fa-filter', 'srep', 'clshost.exe', 'fg-arc-map']


def log(msg):
    print(f'[shard-engine] {msg}', file=sys.stderr, flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def ensure_runtime(name):
    if name not in RUNTIMES:
        raise SystemExit(f'unknown runtime {name}')
    spec = RUNTIMES[name]
    if spec['check'].exists():
        return
    dest = paths.RUNTIME / name
    dest.mkdir(parents=True, exist_ok=True)
    archive = paths.RUNTIME / Path(spec['url']).name
    if not archive.exists() or sha256(archive) != spec['sha256']:
        log(f'downloading {name} ({spec["url"]})')
        urllib.request.urlretrieve(spec['url'], archive)
    if sha256(archive) != spec['sha256']:
        raise SystemExit(f'{archive.name}: checksum mismatch, refusing to use it')
    log(f'unpacking {name}')
    with tarfile.open(archive) as t:
        try:
            t.extractall(dest, filter='tar')
        except TypeError:
            t.extractall(dest)
    if not spec['check'].exists():
        raise SystemExit(f'{name}: unexpected archive layout ({spec["check"]} missing)')
    subprocess.run(['xattr', '-dr', 'com.apple.quarantine', str(dest)], check=False)


def ensure_tools():
    if all((paths.TOOLS / t).exists() for t in NATIVE_TOOLS):
        return
    log('building native helpers (one-time)')
    subprocess.run([str(paths.REPO.parent / 'native/build.sh'), str(paths.TOOLS)], check=True)
