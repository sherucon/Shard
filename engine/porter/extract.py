"""Stream every solid block of a repack through its decoder chain into the game folder.

Stages are connected with pipes, so nothing touches the disk except where a decoder
requires a seekable input file (xtool/rtool); there the chain is cut into segments and
the intermediate is written once, then read back by the seeking decoder.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import paths, repack
from .runtime import log
from .stagerun import argv_for

CHUNK = 4 << 20
MIN_FREE_GB = 8


def windows_path(p):
    return 'Z:' + str(p).replace('/', '\\')


def _safe_join(root, rel):
    p = Path(str(rel).replace('\\', '/'))
    if p.is_absolute() or '..' in p.parts:
        raise SystemExit(f'unsafe path in archive: {rel}')
    return Path(root) / p


class Extractor:
    def __init__(self, source, workdir, outdir, status_path=None, delete_archives=False):
        self.source = Path(source)
        self.work = Path(workdir)
        self.out = Path(outdir)
        self.tmp = self.work / 'tmp'
        self.logs = self.work / 'logs'
        self.prefix = self.work / 'decoder-prefix'
        self.status_path = Path(status_path) if status_path else self.work / 'status.json'
        self.status = {}
        self.status_lock = threading.Lock()
        # archive name -> block list, filled by run() so later checks never re-read a part
        self.archive_blocks = {}
        # opt-in: delete each repack part once its files are on disk
        self.delete_archives = delete_archives
        self.deleted = []
        # predicate(name) for manifest-listed parts that may be absent (optional downloads)
        self.allowed_missing = None
        for d in (self.tmp, self.logs, self.out):
            d.mkdir(parents=True, exist_ok=True)

    # ---------- environment ----------
    def prepare(self):
        payload = repack.extract_payload(self.source, self.work / 'payload')
        self.payload_root = payload.parent
        self.unpack = self.prefix / 'drive_c/unpack'
        wine = paths.DECODER_WINE / 'bin'
        self.env = dict(os.environ, WINEPREFIX=str(self.prefix), PORTER_WINE=str(wine),
                        PORTER_UNPACK=str(self.unpack), TMPDIR=str(self.tmp), WINEDEBUG='-all',
                        WINEDLLOVERRIDES='winemenubuilder.exe=d',
                        PYTHONPATH=str(paths.REPO) + os.pathsep + os.environ.get('PYTHONPATH', ''))
        os.environ.update({k: self.env[k] for k in ('PORTER_WINE', 'PORTER_UNPACK', 'WINEPREFIX')})
        if not (self.prefix / 'system.reg').exists():
            log('creating decoder Wine prefix')
            subprocess.run([str(wine / 'wine'), 'wineboot', '-i'], env=self.env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            subprocess.run([str(wine / 'wineserver'), '-w'], env=self.env, check=False)
        if self.unpack.exists():
            shutil.rmtree(self.unpack)
        shutil.copytree(payload, self.unpack)
        shutil.copy2(paths.TOOLS / 'clshost.exe', self.unpack / 'clshost.exe')
        self.ini = repack.parse_arc_ini(self.unpack)
        # A persistent server avoids start-up races when several Wine decoders launch at once.
        subprocess.run([str(wine / 'wineserver'), '-p'], env=self.env, check=False)

    def shutdown(self):
        if not hasattr(self, 'env'):
            return
        subprocess.run([str(paths.DECODER_WINE / 'bin/wineserver'), '-k'], env=self.env, check=False,
                       stderr=subprocess.DEVNULL)

    def update(self, **kw):
        with self.status_lock:
            self.status.update(kw, updated=time.time())
            tmp = self.status_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.status))
            os.replace(tmp, self.status_path)
        free = shutil.disk_usage(self.out).free / 1e9
        if free < MIN_FREE_GB:
            raise SystemExit(f'stopping: only {free:.0f} GB free on disk')

    # ---------- stage processes ----------
    def stage_argv(self, stage, infile=None, outfile=None):
        nice = ['/usr/bin/nice', '-n', '10']
        if stage.kind in ('files', '4x4') or (stage.kind == 'pipe' and stage.header):
            return nice + [sys.executable, '-m', 'porter.stagerun', json.dumps(stage.to_json())]
        if stage.kind == 'seek':
            return nice + argv_for(stage, {'{in}': windows_path(infile), '{out}': windows_path(outfile)})
        return nice + argv_for(stage)

    def start_segment(self, segment, source, label, index):
        procs, prev_out, feeder, progress = [], None, None, {'read': 0}
        for i, stage in enumerate(segment):
            name = stage.method.split(':')[0]
            log_f = open(self.logs / f'{label}.seg{index}.{i}.{name}.log', 'wb')
            if i == 0 and stage.kind == 'seek':
                fifo = self.tmp / f'{label}.seg{index}.fifo'
                fifo.unlink(missing_ok=True)
                os.mkfifo(fifo)
                p = subprocess.Popen(self.stage_argv(stage, source[1], fifo), env=self.env,
                                     cwd=self.unpack, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=log_f)
                procs.append(p)
                prev_out = open(fifo, 'rb')          # blocks until the decoder opens it
                continue
            if i == 0 and source[0] == 'file':
                stdin = open(source[1], 'rb')
            elif i == 0:
                stdin = subprocess.PIPE
            else:
                stdin = prev_out
            p = subprocess.Popen(self.stage_argv(stage), stdin=stdin, stdout=subprocess.PIPE,
                                 stderr=log_f, env=self.env, cwd=self.unpack)
            if i == 0 and source[0] == 'archive':
                feeder = threading.Thread(target=self.feed, args=(source, p.stdin, progress), daemon=True)
                feeder.start()
            if prev_out is not None:
                prev_out.close()
            procs.append(p)
            prev_out = p.stdout
            time.sleep(0.5)                           # stagger Wine start-ups
        return procs, prev_out, feeder, progress

    @staticmethod
    def feed(source, sink, progress):
        _, archive, offset, size = source
        try:
            with open(archive, 'rb', buffering=0) as src:
                src.seek(offset)
                left = size
                while left:
                    buf = src.read(min(CHUNK, left))
                    if not buf:
                        raise IOError('archive ended early')
                    sink.write(buf)
                    left -= len(buf)
                    progress['read'] = size - left
        except BrokenPipeError:
            progress['error'] = 'a decoder closed its input early'
        finally:
            try:
                sink.close()
            except BrokenPipeError:
                pass

    @staticmethod
    def finish(procs, feeder, progress, label):
        if feeder:
            feeder.join()
        codes = [p.wait() for p in procs]
        if progress.get('error'):
            raise SystemExit(f'{label}: {progress["error"]}')
        return codes

    # ---------- blocks ----------
    def extract_block(self, archive, block, label, overall_base=0, overall_total=0,
                      outdir=None, phase_name=None):
        stages = repack.plan_chain(block['method'], self.unpack, self.ini)
        segments = [[]]
        for st in stages:
            if st.kind in ('seek', 'filepipe') and segments[-1]:
                segments.append([])
            segments[-1].append(st)
        files = block['files']
        total = sum(f['size'] for f in files if not f['dir'])
        source = ('archive', archive, block['offset'], block['compsize'])
        started, temps = time.time(), []
        target_root = Path(outdir) if outdir is not None else self.out
        shown = phase_name or label
        self.update(phase=f'{shown}: decoding', archive=Path(archive).name, file='',
                    written=0, read=0, total=total, compsize=block['compsize'], seconds=0,
                    overall_done=overall_base, overall_total=overall_total)
        log(f'{label}: {block["method"]} -> ' + ' | '.join(f'{s.method}[{s.kind}]' for s in stages))

        for si, segment in enumerate(segments[:-1]):
            inter = self.tmp / f'{label}.seg{si}.bin'
            procs, out, feeder, progress = self.start_segment(segment, source, label, si)
            done, last = 0, 0
            with open(inter, 'wb') as o:
                while buf := out.read(CHUNK):
                    o.write(buf)
                    done += len(buf)
                    if time.time() - last > 2:
                        last = time.time()
                        self.update(phase=f'{shown}: unpacking (step {si + 1}/{len(segments)})',
                                    read=progress['read'], compsize=block['compsize'], intermediate=done,
                                    written=0, total=total, seconds=int(last - started),
                                    overall_done=overall_base, overall_total=overall_total)
            self.finish(procs, feeder, progress, label)
            if source[0] == 'file':
                os.unlink(source[1])
            source = ('file', inter)
            temps.append(inter)

        procs, out, feeder, progress = self.start_segment(segments[-1], source, label, len(segments) - 1)
        written, last = 0, 0
        for f in files:
            dest = _safe_join(target_root, f['path'])
            if f['dir']:
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            left = f['size']
            with open(dest, 'wb') as o:
                while left:
                    buf = out.read(min(CHUNK, left))
                    if not buf:
                        raise SystemExit(f'{label}: stream ended {left} bytes early in {f["path"]}; '
                                         f'decoder logs: {self.logs}')
                    o.write(buf)
                    left -= len(buf)
                    written += len(buf)
                    if time.time() - last > 2:
                        last = time.time()
                        self.update(phase=f'{shown}: writing (step {len(segments)}/{len(segments)})',
                                    file=f['path'], written=written, total=total,
                                    read=progress['read'] if source[0] == 'archive' else block['compsize'],
                                    compsize=block['compsize'], seconds=int(last - started),
                                    overall_done=overall_base + min(written, total),
                                    overall_total=overall_total)
        extra = out.read(1)
        out.close()
        self.finish(procs, feeder, progress, label)
        if extra:
            raise SystemExit(f'{label}: decoders produced more data than the archive lists')
        for t in temps:
            t.unlink(missing_ok=True)
        for fifo in self.tmp.glob(f'{label}.seg*.fifo'):
            fifo.unlink()
        log(f'{label}: {written / 1e9:.2f} GB in {time.time() - started:.0f}s')

    # ---------- bootstrap decoder tools stored inside an archive ----------
    @staticmethod
    def _walk_stages(stages):
        for stage in stages:
            yield stage
            if stage.inner is not None:
                yield from Extractor._walk_stages([stage.inner])

    def _needed_tools(self, blocks, extra_tools):
        needed = set()
        for block in blocks:
            method = block.get('method')
            if not method or block.get('compsize') == 0:
                continue
            stages = repack.plan_chain(method, self.unpack, self.ini, extra_tools=extra_tools)
            for stage in self._walk_stages(stages):
                if stage.kind == 'native' or not stage.cmd:
                    continue
                if not repack._tool_exists(self.unpack, stage.cmd[0]):
                    needed.add(repack.normalize_relpath(stage.cmd[0]))
        return needed

    def _install_unpack_tools(self, blocks, needed):
        files = [f for b in blocks for f in b.get('files', []) if not f.get('dir')]
        if not files:
            return
        needed_lower = {repack.normalize_relpath(x).lower() for x in needed}
        total = sum(f.get('size', 0) for f in files)
        if total <= (256 << 20):
            chosen = files
        else:
            tool_dirs = {
                Path(repack.normalize_relpath(f['path'])).parent.as_posix().lower()
                for f in files
                if repack.normalize_relpath(f['path']).lower() in needed_lower
            }
            chosen = []
            for f in files:
                rel = repack.normalize_relpath(f['path'])
                parent = Path(rel).parent.as_posix().lower()
                if rel.lower() in needed_lower or (parent != '.' and parent in tool_dirs):
                    chosen.append(f)
        for f in chosen:
            rel = repack.normalize_relpath(f['path'])
            src = self.out / rel
            if not src.is_file():
                continue
            dst = self.unpack / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def _bootstrap_order(self, planned):
        all_files = set()
        for _archive, blocks, _raw in planned:
            all_files |= repack.archive_file_paths(blocks)
        needed_by_archive = {}
        for archive, blocks, _raw in planned:
            needed = self._needed_tools(blocks, all_files)
            if needed:
                needed_by_archive[archive.name] = needed
        if not needed_by_archive:
            return planned, {}
        file_sets = {
            archive.name: {p.lower() for p in repack.archive_file_paths(blocks)}
            for archive, blocks, _raw in planned
        }
        provider_needed = {}
        for tools in needed_by_archive.values():
            for tool in tools:
                key = tool.lower()
                providers = [
                    item for item in planned
                    if key in file_sets[item[0].name]
                ]
                if not providers:
                    continue
                provider = min(providers, key=lambda item: item[2])
                provider_needed.setdefault(provider[0].name, set()).add(tool)
        if not provider_needed:
            return planned, {}
        remaining = {item[0].name: item for item in planned if item[0].name in provider_needed}
        selected = []
        projected = set()
        while remaining:
            picked = None
            for name in sorted(remaining):
                item = remaining[name]
                try:
                    for block in item[1]:
                        if block.get('method') and block.get('compsize') != 0:
                            repack.plan_chain(block['method'], self.unpack, self.ini,
                                              extra_tools=projected)
                except (Exception, SystemExit):
                    continue
                picked = item
                break
            if picked is None:
                raise SystemExit('cannot bootstrap decoder tools from archives: '
                                 + ', '.join(sorted(remaining)))
            archive, blocks, _raw = picked
            selected.append(picked)
            remaining.pop(archive.name)
            projected |= {p.lower() for p in repack.archive_file_paths(blocks)}
        ordered = selected + [item for item in planned if item[0].name not in provider_needed]
        return ordered, provider_needed

    # ---------- nested FitGirl .fgpack archives ----------
    def extract_nested_archive(self, archive, target_root, overall_total=0, sequence=0):
        """Unpack one FreeArc archive into target_root and remove the wrapper."""
        archive = Path(archive)
        target_root = Path(target_root)
        try:
            rel = archive.relative_to(self.out)
        except ValueError:
            rel = Path(archive.name)
        blocks = list(repack.map_archive(archive))
        self.update(phase=f'post-processing: unpacking {rel.name}', file=str(rel),
                    overall_done=overall_total, overall_total=overall_total)
        log(f'nested archive {rel}: unpacking')
        written_files = 0
        for i, block in enumerate(blocks):
            if block['compsize'] == 0:
                for f in block['files']:
                    if f['dir']:
                        _safe_join(target_root, f['path']).mkdir(parents=True, exist_ok=True)
                continue
            label = f'nested-{sequence:02d}#{i}'
            self.extract_block(archive, block, label, overall_base=overall_total,
                               overall_total=overall_total, outdir=target_root,
                               phase_name=f'post-processing: unpacking {rel.name}')
            written_files += sum(1 for f in block['files'] if not f['dir'])
        for block in blocks:
            for f in block['files']:
                if f['dir']:
                    continue
                dest = _safe_join(target_root, f['path'])
                if not dest.is_file() or dest.stat().st_size != f['size']:
                    raise SystemExit(f'nested archive {rel}: missing or wrong-sized output {f["path"]}')
        archive.unlink(missing_ok=True)
        log(f'[nested] {rel}: unpacked {written_files} file(s)')
        return written_files

    def unpack_embedded_archives(self, overall_total=0):
        """Unpack FreeArc archives stored as *.fgpack inside the extracted game tree.

        FitGirl's installer unwraps files such as DE/Animation.big.fgpack in place
        (the archive contains Animation.big) and removes the .fgpack wrapper.
        """
        seen = []
        for _ in range(5):
            found = []
            for root, dirs, files in os.walk(self.out):
                dirs[:] = [d for d in dirs if d.lower() not in ('work', 'mover', 'restore')]
                for name in files:
                    if not name.lower().endswith('.fgpack'):
                        continue
                    p = Path(root) / name
                    if p not in seen and repack.is_freearc(p):
                        found.append(p)
            if not found:
                break
            for archive in sorted(found):
                seen.append(archive)
                self.extract_nested_archive(archive, archive.parent,
                                            overall_total=overall_total,
                                            sequence=len(seen))
        return len(seen)

    def run(self, after_extract=None, skip=None, unpack_embedded=True):
        state_file = self.work / 'extracted.json'
        done = json.loads(state_file.read_text()) if state_file.exists() else []
        skip = {name.lower() for name in (skip or [])}
        gone = repack.missing_deleted_parts(self.source)
        if gone:
            raise SystemExit(repack.deleted_parts_error(gone))
        try:
            self.prepare()
            archives = [
                a for a in repack.find_archives(self.source)
                if a.name.lower() not in skip
            ]
            planned = []
            for archive in archives:
                blocks = list(repack.map_archive(archive))
                raw = sum(
                    f['size'] for b in blocks for f in b['files'] if not f['dir']
                )
                planned.append((archive, blocks, raw))
            planned, provider_needed = self._bootstrap_order(planned)
            self.archive_blocks = {archive.name: blocks for archive, blocks, _raw in planned}
            if self.delete_archives:
                self._check_parts([archive for archive, _blocks, _raw in planned])
            overall_total = sum(raw for _, _, raw in planned)
            overall_done = 0
            for archive, blocks, _raw in planned:
                if archive.name in done and archive.name in provider_needed:
                    self._install_unpack_tools(blocks, provider_needed[archive.name])
            for n, (archive, blocks, archive_raw) in enumerate(planned, 1):
                self.update(archive=archive.name, archive_index=n, archive_count=len(planned),
                            overall_done=overall_done, overall_total=overall_total)
                if archive.name in done:
                    log(f'{archive.name}: already extracted')
                    overall_done += archive_raw
                    continue
                for i, block in enumerate(blocks):
                    if block['compsize'] == 0:
                        for f in block['files']:
                            if f['dir']:
                                _safe_join(self.out, f['path']).mkdir(parents=True, exist_ok=True)
                        continue
                    label = f'{archive.stem}#{i}'
                    block_raw = sum(f['size'] for f in block['files'] if not f['dir'])
                    block_started, stop_hb = time.time(), threading.Event()

                    def heartbeat(block_started=block_started, stop_hb=stop_hb):
                        while not stop_hb.wait(2):
                            try:
                                self.update(seconds=int(time.time() - block_started))
                            except Exception:
                                break

                    hb = threading.Thread(target=heartbeat, daemon=True)
                    hb.start()
                    try:
                        self.extract_block(archive, block, label, overall_done, overall_total)
                    finally:
                        stop_hb.set()
                    overall_done += block_raw
                    self.update(overall_done=overall_done, overall_total=overall_total,
                                archive=archive.name, archive_index=n, archive_count=len(planned))
                done.append(archive.name)
                state_file.write_text(json.dumps(done))
                if archive.name in provider_needed:
                    self._install_unpack_tools(blocks, provider_needed[archive.name])
                    log(f'{archive.name}: installed decoder tools for remaining archives')
                if self.delete_archives:
                    self._delete_archive(archive, blocks)
            self.update(phase='verifying extracted files', file='',
                        overall_done=overall_total, overall_total=overall_total,
                        archive=archives[-1].name if archives else '',
                        archive_index=len(archives), archive_count=len(planned))
            self.verify(archives, self.archive_blocks)
            if unpack_embedded:
                self.unpack_embedded_archives(overall_total=overall_total)
            if after_extract is not None:
                after_extract(self)
        finally:
            self.shutdown()

    # ---------- deleting parts as they are extracted ----------
    def _check_parts(self, archives):
        """Hash every part against fitgirl-bins.md5 before any part is deleted."""
        def progress(name, done, total):
            self.update(phase='checking repack parts', archive=name, file='',
                        written=done, total=total)

        log('checking repack parts against fitgirl-bins.md5 before deleting any')
        if repack.verify_part_hashes(self.source, archives, progress=progress,
                                     allowed_missing=self.allowed_missing):
            log(f'checked {len(archives)} repack part(s)')
        else:
            log('warning: no fitgirl-bins.md5 found; parts will be deleted without an MD5 check')

    def _delete_archive(self, archive, blocks):
        """Delete one extracted part, but only when every file it lists is on disk in full."""
        for block in blocks:
            for f in block['files']:
                if f['dir']:
                    continue
                p = _safe_join(self.out, f['path'])
                if not p.is_file() or p.stat().st_size != f['size']:
                    raise SystemExit(
                        f'{archive.name}: {f["path"]} is missing or the wrong size; part not deleted')
        try:
            repack.record_deleted_part(self.source, archive.name)
            archive.unlink()
        except OSError as exc:
            log(f'{archive.name}: could not delete after extraction ({exc}); leaving it in place')
            return
        self.deleted.append(archive.name)
        log(f'{archive.name}: deleted after extraction')

    def verify(self, archives=None, blocks_by_name=None):
        bad, count, total = [], 0, 0
        if archives is None:
            archives = repack.find_archives(self.source)
        blocks_by_name = blocks_by_name or {}
        for archive in archives:
            blocks = blocks_by_name.get(Path(archive).name)
            if blocks is None:
                blocks = repack.map_archive(archive)
            for block in blocks:
                for f in block['files']:
                    if f['dir']:
                        continue
                    p = _safe_join(self.out, f['path'])
                    count += 1
                    total += f['size']
                    if not p.is_file() or p.stat().st_size != f['size']:
                        bad.append(f['path'])
        if bad:
            raise SystemExit(f'{len(bad)} files missing or wrong size, e.g. {bad[:3]}')
        log(f'verified {count} files, {total / 1e9:.2f} GB')
