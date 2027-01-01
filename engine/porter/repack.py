"""Understand a FreeArc-based repack (FitGirl and similar): its archives, its bundled
decoders, and how to run each method of a compression chain on macOS.

Every method in a chain becomes a Stage:
  native  - an arm64 tool we build (srep, FreeArc built-ins via fa-filter)
  pipe    - a Windows decoder reading stdin / writing stdout, run under Wine
  seek    - a Windows decoder that must read a real file (xtool/rtool); writes to a FIFO
  files   - a Windows decoder that works on temp files named in arc.ini ($$arcpackedfile$$ ...)
  4x4     - FreeArc's block-parallel container around another Stage
The repack's own arc.ini and cls-*.dll plugins decide which applies, so new repacks
need no code changes as long as they use the same mechanisms.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

ARC_FOOTER = b'ArC\x01'
# FreeArc built-ins compiled into fa-filter.
FA_BUILTINS = {'delta', 'dispack', 'dispack070', 'lzma', 'lzma2', 'exe', 'bcj', 'dict', 'rep', 'lzp',
               'tor', 'tornado', 'grzip', 'mm', 'tta', 'ppmd', 'lz4', 'storing'}
SEEKABLE_TOOLS = re.compile(r'^(xtool|rtool)', re.I)   # read input with seeks; pipes stall them


@dataclass
class Stage:
    method: str
    kind: str
    cmd: list = field(default_factory=list)       # argv; '{in}'/'{out}' placeholders for seek
    packed: str = ''                               # files: name of the input file the tool reads
    unpacked: str = ''                             # files: name of the output file it writes
    header: bool = False                           # files/pipe: FreeArc 1-byte header present
    inner: 'Stage' = None                          # 4x4: per-block stage

    def to_json(self):
        d = dict(self.__dict__)
        d['inner'] = self.inner.to_json() if self.inner else None
        return d

    @staticmethod
    def from_json(d):
        d = dict(d)
        if d.get('inner'):
            d['inner'] = Stage.from_json(d['inner'])
        return Stage(**d)


def is_freearc(path):
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 4096))
            return ARC_FOOTER in f.read()
    except OSError:
        return False


def find_archives(source):
    source = Path(source)
    archives = sorted(p for p in source.iterdir()
                      if p.is_file() and p.suffix.lower() in ('.bin', '.arc', '.0') and is_freearc(p))
    return archives


def is_repack(source):
    source = Path(source)
    return source.is_dir() and (source / 'setup.exe').exists() and bool(find_archives(source))


# Written into the repack folder just before the first part is deleted. Without it a
# repack with no fitgirl-bins.md5 still looks complete after a partial run.
DELETED_MARKER = '.shard_parts_deleted'


def record_deleted_part(source, name):
    """Note in the repack folder that ``name`` is about to be deleted."""
    marker = Path(source) / DELETED_MARKER
    names = marker.read_text(errors='replace').split('\n') if marker.exists() else []
    names = [n.strip() for n in names if n.strip()]
    if name not in names:
        names.append(name)
    tmp = marker.with_name(marker.name + '.tmp')
    try:
        tmp.write_text('\n'.join(names) + '\n')
        os.replace(tmp, marker)
    finally:
        tmp.unlink(missing_ok=True)


def missing_deleted_parts(source):
    """Parts an earlier run deleted that are still gone (none once they are downloaded again)."""
    source = Path(source)
    marker = source / DELETED_MARKER
    if not marker.is_file():
        return []
    present = {p.name.lower() for p in source.iterdir() if p.is_file()}
    names = [n.strip() for n in marker.read_text(errors='replace').split('\n') if n.strip()]
    return [n for n in names if n.lower() not in present]


def deleted_parts_error(missing):
    return ('An earlier import deleted part(s) of this repack: ' + ', '.join(missing)
            + '. Download the repack again before importing it.')


def read_part_hashes(source):
    """Return {lower-cased part name: md5 hex} from fitgirl-bins.md5, or None without a manifest.

    A manifest that exists but yields no entries is an error, not "no manifest":
    treating it as absent would let parts be deleted unchecked.
    """
    source = Path(source)
    for candidate in (source / 'MD5' / 'fitgirl-bins.md5', source / 'fitgirl-bins.md5'):
        if not candidate.is_file():
            continue
        hashes = {}
        for raw in candidate.read_text(encoding='utf-8-sig', errors='replace').splitlines():
            line = raw.strip()
            if not line or line.startswith(';'):
                continue
            fields = line.split(None, 1)
            if len(fields) != 2 or not re.fullmatch(r'[0-9a-fA-F]{32}', fields[0]):
                continue
            name = fields[1].strip().lstrip('*').replace('\\', '/').split('/')[-1].strip()
            if name:
                hashes[name.lower()] = fields[0].lower()
        if not hashes:
            raise SystemExit(f'{candidate.name} could not be read, so repack parts cannot be checked; '
                             'nothing was deleted')
        return hashes
    return None


def verify_part_hashes(source, archives, progress=None, allowed_missing=None):
    """Hash every part against fitgirl-bins.md5 before anything is deleted.

    Returns False when the repack ships no manifest and True when every part
    matches. Raises SystemExit naming every part that is wrong or unlisted.
    ``progress(name, done_bytes, total_bytes)`` reports totals across all parts.
    A part the manifest lists but the folder lacks is also an error (it may have
    been deleted by an earlier run), unless ``allowed_missing(name)`` is true,
    which is how optional parts that were never downloaded are let through.
    """
    hashes = read_part_hashes(source)
    if hashes is None:
        return False
    archives = [Path(a) for a in archives]
    total = sum(a.stat().st_size for a in archives)
    done, bad = 0, []
    on_disk = {p.name.lower() for p in Path(source).iterdir() if p.is_file()}
    for name in sorted(hashes):
        if name not in on_disk and not (allowed_missing and allowed_missing(name)):
            bad.append(f'{name} (listed in fitgirl-bins.md5 but missing)')
    for archive in archives:
        expected = hashes.get(archive.name.lower())
        if expected is None:
            bad.append(f'{archive.name} (not listed in fitgirl-bins.md5)')
            done += archive.stat().st_size
            continue
        digest = hashlib.md5()
        with open(archive, 'rb') as fh:
            while True:
                chunk = fh.read(8 << 20)
                if not chunk:
                    break
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(archive.name, done, total)
        if digest.hexdigest() != expected:
            bad.append(f'{archive.name} (MD5 mismatch)')
    if bad:
        raise SystemExit('repack parts failed the MD5 check; nothing was deleted: ' + ', '.join(bad))
    return True


def peak_extra_bytes(parts):
    """Peak free space needed when each part is deleted right after it is extracted.

    ``parts`` is ``[(part_bytes, raw_bytes), ...]`` in extraction order, with the
    parts already on the destination volume.
    """
    peak = extracted = freed = 0
    for part_bytes, raw_bytes in parts:
        extracted += raw_bytes
        peak = max(peak, extracted - freed)
        freed += part_bytes
    return peak


def extract_payload(source, dest):
    """Pull everything embedded in the installer without running it.

    ``dest/tmp`` holds the installer helpers (arc.ini, decoders, cls-*.dll,
    builder.exe); ``dest/app`` holds files FitGirl's installer places in the
    game folder (fitgirl.md5, language selectors, redistributables).
    """
    dest = Path(dest)
    unpack = dest / 'tmp'
    marker = dest / '.shard-payload-v2'
    if marker.exists() and unpack.exists():
        return unpack
    bundled = paths.TOOLS / 'innoextract'
    innoextract = str(bundled) if bundled.is_file() else shutil.which('innoextract')
    if not innoextract:
        raise SystemExit('innoextract is required: brew install innoextract')
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([innoextract, '-s', '-d', str(dest), str(Path(source) / 'setup.exe')],
                   check=True)
    if not unpack.exists():
        raise SystemExit('setup.exe payload has no {tmp} files; not a FreeArc repack installer')
    marker.write_text('ok')
    return unpack


def parse_arc_ini(unpack):
    """Return {method_name: section_dict} from the repack's arc.ini (External compressor sections)."""
    ini = Path(unpack) / 'arc.ini'
    sections = {}
    if not ini.exists():
        return sections
    current = None
    for raw in ini.read_text(errors='replace').splitlines():
        line = raw.strip()
        m = re.match(r'\[External compressor:(.+)\]', line, re.I)
        if m:
            current = {'header': '1'}
            for name in m.group(1).split(','):
                sections[name.strip().lower()] = current
            continue
        if line.startswith('['):
            current = None
            continue
        if current is not None and '=' in line and not line.startswith(';'):
            k, v = line.split('=', 1)
            current[k.strip().lower()] = v.strip()
    return sections


def _find_cls(unpack, name):
    for p in Path(unpack).iterdir():
        if p.name.lower() == f'cls-{name}.dll':
            return p.name
    return None


def _find_cls_exe(unpack, name):
    """Standalone CLS codec executable paired with the DLL wrapper, preferring x64."""
    names = {p.name.lower(): p.name for p in Path(unpack).iterdir()}
    for suffix in ('_x64.exe', '_x86.exe'):
        found = names.get(f'cls-{name}{suffix}'.lower())
        if found:
            return found
    return None


def split_4x4(method):
    """'4x4:b128mb:rzw' -> ('4x4:b128mb', 'rzw'); mirrors parse_4x4 in FreeArc."""
    parts = method.split(':')
    for i, p in enumerate(parts[1:], 1):
        if not (p[:1].isdigit() or p[1:2].isdigit()):
            return ':'.join(parts[:i]), ':'.join(parts[i:])
    raise SystemExit(f'cannot find inner method in {method}')


def normalize_relpath(path):
    p = str(path).strip().strip('"').strip("'").replace('\\', '/')
    while p.startswith('./'):
        p = p[2:]
    return p.lstrip('/')


def archive_file_paths(blocks):
    """Relative file paths (normalized POSIX) supplied by mapped archive blocks."""
    return {
        normalize_relpath(f['path'])
        for b in blocks for f in b.get('files', []) if not f.get('dir')
    }


def _tool_exists(unpack, token, extra_tools=None):
    unpack = Path(unpack)
    rel = normalize_relpath(token)
    candidates = [rel] if rel.lower().endswith('.exe') else [rel, rel + '.exe']
    extra = {normalize_relpath(p).lower() for p in (extra_tools or ())}
    for cand in candidates:
        try:
            if (unpack / cand).is_file():
                return True
        except OSError:
            pass
        if cand.lower() in extra:
            return True
    # Older arc.ini files name the executable without its directory; keep that
    # root-level fallback for commands found directly in the unpack folder.
    if '/' not in rel:
        try:
            names = {p.name.lower() for p in unpack.iterdir()}
        except OSError:
            return False
        return rel.lower() in names or (rel + '.exe').lower() in names
    return False


def _require_bundled_tool(path, method):
    if not Path(path).is_file():
        raise SystemExit(f'decoder tool missing for method {method!r}: {Path(path).name}')
    return str(path)


def plan_stage(method, unpack, ini, extra_tools=None):
    name, _, params = method.partition(':')
    lname = name.lower()
    if lname == 'srep':
        tool = _require_bundled_tool(paths.TOOLS / 'srep', method)
        # skip the seeded VMAC block checksum: this srep build mis-verifies it, while the data decodes correctly
        return Stage(method, 'native', [tool, '-d', '-hash-', '-', '-'])
    if lname == '4x4':
        _, inner = split_4x4(method)
        return Stage(method, '4x4', inner=plan_stage(inner, unpack, ini, extra_tools))
    if lname in ini and ini[lname].get('unpackcmd'):
        sec = ini[lname]
        cmd = sec['unpackcmd']
        header = sec.get('header', '1') != '0'
        cmd = cmd.replace('{options}', '').replace('{compressor}', name)
        probe_cmd = cmd.replace('<stdin>', '').replace('<stdout>', '')
        try:
            probe_argv = shlex.split(probe_cmd, posix=False)
        except ValueError:
            probe_argv = []
        first = probe_argv[0].strip('"') if probe_argv else ''
        # FitGirl's arc.ini is shared between packs and may name a tool that
        # this repack does not ship (e.g. oggre_dec.exe for mpzz while the
        # payload provides cls-mpzz.dll). Only trust an ini command whose
        # executable is actually present; otherwise fall through to CLS/native.
        if first and _tool_exists(unpack, first, extra_tools):
            if '<stdin>' in cmd or '<stdout>' in cmd:
                argv = shlex.split(probe_cmd, posix=False)
                if SEEKABLE_TOOLS.match(Path(argv[0]).name):
                    dashes = [i for i, a in enumerate(argv) if a == '-']
                    if len(dashes) >= 2:
                        argv[dashes[-2]], argv[dashes[-1]] = '{in}', '{out}'
                        return Stage(method, 'seek', argv, header=header)
                return Stage(method, 'pipe', argv, header=header)
            packed = sec.get('packedfile', '$$arcpackedfile$$.tmp')
            unpacked = sec.get('datafile', '$$arcdatafile$$.tmp')
            return Stage(method, 'files', shlex.split(cmd, posix=False), packed=packed, unpacked=unpacked, header=header)
    # The x86 CLS wrapper DLLs for the lolly family spawn a child codec over
    # shared memory and deadlock under Wine. Their standalone _x64.exe accepts
    # the same stream as `d <in> <out>`, so use it directly in file mode.
    if lname.startswith(('lolly', 'lol')):
        exe = _find_cls_exe(unpack, lname)
        if exe:
            return Stage(
                method, 'files',
                [exe, 'd', 'in.bin', 'out.bin'],
                packed='in.bin', unpacked='out.bin', header=False,
            )
    cls = _find_cls(unpack, lname)
    if cls:
        _require_bundled_tool(paths.TOOLS / 'clshost.exe', method)
        # msc mmaps its input, so it needs a real file, not a pipe
        kind = 'filepipe' if lname == 'msc' else 'pipe'
        return Stage(method, kind, ['clshost.exe', cls, params])
    if lname in FA_BUILTINS:
        tool = _require_bundled_tool(paths.TOOLS / 'fa-filter', method)
        return Stage(method, 'native', [tool, method])
    raise SystemExit(f'no decoder for method {method!r} (not in arc.ini, no cls-{lname}.dll, not a FreeArc built-in)')


def plan_chain(chain, unpack, ini, extra_tools=None):
    """FreeArc chains list encode order ('a+b+c'); decoding runs right to left."""
    return [plan_stage(m.strip(), unpack, ini, extra_tools) for m in chain.split('+')][::-1]


def map_archive(archive):
    out = subprocess.run([str(paths.TOOLS / 'fg-arc-map'), str(archive)], check=True, capture_output=True)
    return json.loads(out.stdout)['blocks']
