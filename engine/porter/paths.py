"""Filesystem layout shared by every Shard engine command.

Shard passes ``PORTER_TOOLS``, ``PORTER_HOME`` and ``PORTER_DECODER_WINE`` from the
Swift app. The defaults keep the engine runnable from a checkout (tests, CLI).
"""
import os
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('PORTER_HOME', REPO / 'build'))
TOOLS = Path(os.environ.get('PORTER_TOOLS', REPO / 'tools'))
RUNTIME = DATA / 'runtime'
WORK = DATA / 'work'


def _decoder_wine():
    """Wine used only for the repack's Windows decoder tools.

    Order: explicit override, Shard's bundled WhiskyWine runtime, the installed
    Whisky fork on this machine (development fallback), a Wine prefix layout on
    PATH, then the legacy downloaded staging runtime.
    """
    override = os.environ.get('PORTER_DECODER_WINE')
    if override:
        return Path(override)
    home = Path.home()
    candidates = [
        home / 'Library/Application Support/com.shard.Shard/Libraries/Wine',
        home / 'Library/Application Support/com.franke.Whisky/Libraries/Wine',
    ]
    for candidate in candidates:
        if (candidate / 'bin/wine').is_file() and (candidate / 'bin/wineserver').is_file():
            return candidate
    found = shutil.which('wine')
    if found:
        root = Path(os.path.realpath(found)).parent.parent
        if (root / 'bin/wineserver').is_file():
            return root
    return RUNTIME / 'wine-staging/Wine Staging.app/Contents/Resources/wine'


# Wine used only for the repack's Windows decoders.
DECODER_WINE = _decoder_wine()


def slug(name):
    return ''.join(c if c.isalnum() else '-' for c in name).strip('-').lower() or 'game'
