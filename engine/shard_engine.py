#!/usr/bin/env python3
"""Shard repack engine sidecar.

Used by the Shard macOS app through a small JSON/line protocol:

  python3 shard_engine.py probe   <repack-folder> --work <dir>
  python3 shard_engine.py extract <repack-folder> <output-folder> --work <dir>

Human-readable logs go to stderr. Structured JSON is printed to stdout, one
`SHARD_RESULT {json}` line at the end. `extract` also continuously writes
`<work>/status.json` for the app's progress UI.
"""
import argparse
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from porter import fitgirl, paths, repack, setup_plan  # noqa: E402
from porter.extract import Extractor  # noqa: E402
from porter.runtime import log  # noqa: E402


def emit_result(result):
    print('SHARD_RESULT ' + json.dumps(result), flush=True)


def clean_game_name(folder_name):
    name = folder_name
    for token in ('[FitGirl Repack]', '(FitGirl Repack)', 'FitGirl Repack'):
        name = name.replace(token, ' ')
    name = ' '.join(name.split()).strip(' -_')
    return name or folder_name


OPTIONAL_PART = re.compile(r'(?:^|[-_.])(optional|selective)(?:[-_.]|$)', re.IGNORECASE)


def is_optional_part(name):
    """FitGirl marks selective/optional downloads in the part filename."""
    return bool(OPTIONAL_PART.search(Path(name).name))


def read_part_manifest(source):
    """Parse MD5/fitgirl-bins.md5 or a top-level fitgirl-bins.md5 without hashing."""
    source = Path(source)
    candidates = [
        source / 'MD5' / 'fitgirl-bins.md5',
        source / 'fitgirl-bins.md5',
    ]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        parts = []
        for raw in candidate.read_text(errors='replace').splitlines():
            line = raw.strip()
            if not line or line.startswith(';'):
                continue
            if ' *' in line:
                _, name = line.split(' *', 1)
            elif '  ' in line:
                _, name = line.split(None, 1)
            else:
                name = line
            name = name.strip().strip('*').lstrip('*')
            if name and not name.startswith(';'):
                parts.append(name.replace('\\', '/').split('/')[-1])
        if parts:
            return candidate.name, parts
    return None, []


def probe(source, work):
    source = Path(source).expanduser().resolve()
    work = Path(work).expanduser().resolve()
    result = {
        'ok': False,
        'source': str(source),
        'suggested_name': clean_game_name(source.name),
        'archives': [],
        'archive_count': 0,
        'total_archive_bytes': 0,
        'total_uncompressed_bytes': 0,
        'file_count': 0,
        'methods': [],
        'payload': {},
        'setup_plan': {},
        'scripts_expected': [],
        'md5_manifests': [],
        'part_manifest': None,
        'parts': [],
        'parts_missing': [],
        'missing_required': [],
        'missing_optional': [],
        'warnings': [],
        'errors': [],
        'deleted_parts_missing': [],
    }
    if not source.is_dir():
        result['errors'].append('Choose the repack folder that contains setup.exe and the .bin files.')
        return result
    setup = source / 'setup.exe'
    if not setup.is_file():
        result['errors'].append('No setup.exe found in the selected folder. Shard currently supports FitGirl repacks only.')
        return result
    gone = repack.missing_deleted_parts(source)
    if gone:
        result['deleted_parts_missing'] = gone
        result['errors'].append(repack.deleted_parts_error(gone))
        return result
    archives = repack.find_archives(source)
    if not archives:
        result['errors'].append('No FreeArc .bin parts found in the selected folder.')
        return result

    result['archive_count'] = len(archives)
    methods = set()
    manifests = set()
    archive_blocks = {}
    archive_files = set()
    for archive in archives:
        info = {
            'name': archive.name,
            'bytes': archive.stat().st_size,
            'blocks': 0,
            'files': 0,
            'raw_bytes': 0,
            'methods': [],
        }
        try:
            blocks = repack.map_archive(archive)
        except Exception as exc:  # malformed or unsupported part
            result['warnings'].append(f'{archive.name}: could not map archive ({exc})')
            result['archives'].append(info)
            continue
        archive_blocks[archive] = blocks
        archive_files |= repack.archive_file_paths(blocks)
        block_methods = set()
        for block in blocks:
            info['blocks'] += 1
            if block.get('method'):
                block_methods.add(block['method'])
                methods.add(block['method'])
            for entry in block.get('files', []):
                if entry.get('dir'):
                    continue
                info['files'] += 1
                info['raw_bytes'] += entry.get('size', 0)
                path = entry.get('path', '')
                base = path.replace('\\', '/').split('/')[-1].lower()
                if base == 'fitgirl.md5' or base == 'fitgirl-bins.md5':
                    manifests.add(path)
                if base in ('mover.bat',) or (base.startswith('build') and base.endswith('.bat')):
                    result['scripts_expected'].append(base)
                if base.startswith('fitgirl') and base.endswith('.txt'):
                    result['scripts_expected'].append(base)
                if base.startswith('restore') and base.endswith('.bat'):
                    result['scripts_expected'].append(base)
        info['methods'] = sorted(block_methods)
        result['total_archive_bytes'] += info['bytes']
        result['total_uncompressed_bytes'] += info['raw_bytes']
        result['file_count'] += info['files']
        result['archives'].append(info)

    result['methods'] = sorted(methods)
    result['md5_manifests'] = sorted(manifests)
    result['peak_bytes_deleting_parts'] = repack.peak_extra_bytes(
        [(a['bytes'], a['raw_bytes']) for a in result['archives']])
    result['scripts_expected'] = sorted(set(result['scripts_expected']))

    manifest_name, expected_parts = read_part_manifest(source)
    if manifest_name:
        result['part_manifest'] = manifest_name
        present = {p.name for p in source.iterdir() if p.is_file()}
        parts = []
        for part in expected_parts:
            optional = is_optional_part(part)
            exists = part in present
            parts.append({'name': part, 'optional': optional, 'present': exists})
            if not exists:
                if optional:
                    result['missing_optional'].append(part)
                else:
                    result['missing_required'].append(part)
        result['parts'] = parts
        result['parts_missing'] = [p['name'] for p in parts if not p['present']]
        if result['missing_required']:
            result['errors'].append(
                'Required repack file(s) not downloaded: ' + ', '.join(result['missing_required'])
            )

    # Extract the installer payload (never execute setup.exe) so we can list
    # the bundled decoder tools and check that it is a FitGirl/FreeArc setup.
    payload_tmp = None
    try:
        payload_work = work / 'payload'
        payload_tmp = repack.extract_payload(source, payload_work)
        names = sorted(p.name for p in payload_tmp.iterdir())
        app_root = payload_tmp.parent / 'app'
        app_files = []
        if app_root.is_dir():
            app_files = sorted(str(p.relative_to(app_root)) for p in app_root.rglob('*') if p.is_file())
        result['payload'] = {
            'extracted': True,
            'tools': [n for n in names if n.lower().endswith(('.exe', '.dll'))],
            'cls_plugins': [n for n in names if n.lower().startswith('cls-')],
            'has_arc_ini': (payload_tmp / 'arc.ini').is_file(),
            'has_unarc': (payload_tmp / 'unarc.dll').is_file(),
            'app_files': app_files,
        }
        if not (payload_tmp / 'arc.ini').is_file():
            result['warnings'].append('setup.exe payload has no arc.ini; the archive layout may be non-standard.')
    except Exception as exc:
        result['warnings'].append(f'Could not extract setup.exe payload: {exc}')

    if not result['methods']:
        result['errors'].append('No FreeArc blocks could be mapped from the .bin parts.')
        return result

    # Read the compiled install script so review can show the real order of
    # build scripts, helpers and nested archive steps. Failure falls back to
    # the legacy post-processing path.
    plan = setup_plan.parse_setup(setup)
    if plan.actions or plan.warnings or plan.errors:
        result['setup_plan'] = plan.summary()
    result['warnings'].extend(plan.warnings)
    result['warnings'].extend(plan.errors)

    # Preflight every selected archive's method chain against the payload's
    # actual decoders, so unsupported codecs fail during review, not midway.
    if payload_tmp is not None:
        try:
            ini = repack.parse_arc_ini(payload_tmp)
        except Exception as exc:
            ini = {}
            result['warnings'].append(f'Could not read arc.ini: {exc}')
        for archive, blocks in archive_blocks.items():
            for i, block in enumerate(blocks):
                if not block.get('method'):
                    continue
                try:
                    repack.plan_chain(block['method'], payload_tmp, ini,
                                      extra_tools=archive_files)
                except (Exception, SystemExit) as exc:
                    result['errors'].append(
                        f'{archive.name} block {i}: cannot decode {block["method"]}: {exc}'
                    )

    result['ok'] = not result['errors']
    return result


def write_status(path, **fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        current = json.loads(path.read_text()) if path.exists() else {}
    except Exception:
        current = {}
    current.update(fields)
    current['updated'] = time.time()
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(current))
    os.replace(tmp, path)


def extract(source, outdir, work, jobs, skip=None, delete_archives=False):
    source = Path(source).expanduser().resolve()
    outdir = Path(outdir).expanduser().resolve()
    work = Path(work).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    status_path = work / 'status.json'
    os.environ['PORTER_JOBS'] = str(jobs)
    skip = {name.strip() for name in (skip or []) if name.strip()}

    result = {
        'ok': False,
        'source': str(source),
        'output': str(outdir),
        'work': str(work),
        'postprocessed': False,
        'skipped': sorted(skip),
        'deleted_archives': [],
        'seconds': 0,
    }
    started = time.time()
    write_status(status_path, phase='preparing', source=str(source), output=str(outdir))
    log(f'Shard engine: extracting {source.name} -> {outdir}')

    plan = setup_plan.parse_setup(source / 'setup.exe') if (source / 'setup.exe').is_file() else None
    use_plan = bool(plan and plan.usable)
    if use_plan:
        log(f'setup plan: {len(plan.actions)} ordered install step(s)')
        for warning in plan.warnings:
            log(f'setup plan warning: {warning}')
    elif plan and (plan.warnings or plan.errors):
        log('setup plan unavailable; using legacy FitGirl post-processing: '
            + '; '.join((plan.errors or plan.warnings)[:2]))
    plan_unpacks = use_plan and any(a.kind == 'unpack_archive' for a in plan.actions)
    result['setup_plan_used'] = use_plan
    extractor = Extractor(source, work, outdir, status_path=status_path,
                          delete_archives=delete_archives)
    extractor.allowed_missing = is_optional_part
    try:
        extractor.update(phase='preparing decoder payload')

        def after_extract(ex):
            def status_fn(**kw):
                kw.setdefault('seconds', int(time.time() - started))
                ex.update(**kw)
            # File lists gathered before extraction; the parts themselves may be gone by now.
            archive_files = {
                f['path'] for blocks in ex.archive_blocks.values()
                for b in blocks for f in b.get('files', []) if f.get('path')
            }
            result['postprocessed'] = fitgirl.postprocess(
                ex.out, ex.env, ex.work, log, status_fn=status_fn,
                source=ex.source, skip=skip, payload_root=getattr(ex, 'payload_root', None),
                archive_files=archive_files,
                plan=plan if use_plan else None, extractor=ex
            )

        extractor.run(after_extract=after_extract, skip=skip,
                      unpack_embedded=not plan_unpacks)
        result['ok'] = True
        result['game_executable'] = fitgirl.find_game_executable(outdir)
        result['seconds'] = int(time.time() - started)
        write_status(status_path, phase='done', seconds=result['seconds'])
        log(f'Shard engine: finished in {result["seconds"]}s')
    except BaseException as exc:
        result['error'] = str(exc)
        result['seconds'] = int(time.time() - started)
        write_status(status_path, phase='error', error=str(exc), seconds=result['seconds'])
        log(f'Shard engine error: {exc}')
    result['deleted_archives'] = list(extractor.deleted)
    return result


def install_cancel_handlers():
    """Put the engine in its own process group and make SIGTERM cancel cleanly."""
    try:
        os.setpgrp()
    except OSError:
        pass

    def cancel(_signum, _frame):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            os.killpg(os.getpgrp(), signal.SIGTERM)
        except OSError:
            pass
        raise SystemExit('cancelled')

    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)


def main():
    ap = argparse.ArgumentParser(prog='shard_engine')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('probe')
    p.add_argument('source')
    p.add_argument('--work', required=True)
    e = sub.add_parser('extract')
    e.add_argument('source')
    e.add_argument('output')
    e.add_argument('--work', required=True)
    e.add_argument('--jobs', type=int, default=4)
    e.add_argument('--skip', default='', help='comma-separated archive names to skip (deselected optional parts)')
    e.add_argument('--delete-archives', action='store_true',
                   help='check every part against fitgirl-bins.md5, then delete each part once it is extracted')
    a = ap.parse_args()

    if a.cmd == 'probe':
        res = probe(a.source, a.work)
        emit_result(res)
        sys.exit(0 if res['ok'] else 2)
    if a.cmd == 'extract':
        install_cancel_handlers()
        skip = [name for name in a.skip.split(',') if name.strip()]
        res = extract(a.source, a.output, a.work, a.jobs, skip=skip,
                      delete_archives=a.delete_archives)
        emit_result(res)
        sys.exit(0 if res['ok'] else 1)


if __name__ == '__main__':
    main()
