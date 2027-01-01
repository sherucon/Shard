"""FitGirl post-extraction install steps.

A FitGirl repack is more than a FreeArc extraction. Depending on the game the
installer also:
  * places files embedded in setup.exe (``app/``) into the game folder;
  * runs ``work/work/build*.bat`` scripts that reassemble or transform files
    using the repack's own tools, sometimes handing a command list to
    ``run.exe`` (which executes one command per line of ``fitgirl*.txt``);
  * invokes the Wwise PCK ``builder.exe`` for every ``*.pck.map`` to splice
    generated ``.fga`` chunks into ``*.pck.sml`` and produce a final ``.pck``;
  * runs ``mover/mover.bat`` to move finished files into place and remove temp;
  * runs ``restore/restore*.bat`` (for example to fill optional LE duplicates);
  * ships a final MD5 manifest (``_Redist/fitgirl.md5`` and ``*.addon``) of
    what the installed game must contain.

This module performs all of those steps under the same temporary Wine prefix
used for decoding, then verifies the finished tree against those manifests.
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import time
from collections import Counter
from pathlib import Path

from . import repack

# Commands that have no business in a repack post-processing script. Rejecting
# them keeps a tampered repack from turning the Wine prefix into host access.
FORBIDDEN = re.compile(
    r'(?i)(?:^|[&|\s])(?:format|diskpart|vssadmin|bcdedit|shutdown|takeown|icacls|'
    r'powershell|pwsh|bitsadmin|certutil|reg\s+(?:add|delete)|net\s+user|schtasks|'
    r'taskkill|del\s+/s|rd\s+/s|rmdir\s+/s)\b'
)
URL = re.compile(r'(?i)https?://|bit\.ly')
COUNTDOWN = re.compile(r'(?i)(?:^|["\s&|])[^"\s&|]*countdown\.exe(?:["\s&|]|$)')
RUN_EXE = re.compile(r'(?i)run\.exe')
SAFE_CLEANUP = re.compile(
    r'(?i)^\s*(?:rd|rmdir)\s+(?:/[a-z]\s+)*(?:temp|work|mover|restore)\\?\s*$'
)


def _check_forbidden(line):
    if FORBIDDEN.search(line) and not SAFE_CLEANUP.match(line):
        raise RuntimeError(f'refusing suspicious post-processing command: {line}')


IF_NOT_EXIST_GOTO = re.compile(
    r'(?i)^\s*if\s+not\s+exist\s+(?:"([^"]+)"|(\S+))\s+goto\s+:?(\w+)\s*$'
)
LABEL = re.compile(r'^\s*:(\w+)\s*$')
MD5_LINE = re.compile(r'^([0-9a-fA-F]{32})\s+\*?(.+?)\s*$')
TOKEN = re.compile(r'"(?:[^"]*)"|\S+')


def windows_path(path):
    return 'Z:' + str(Path(path).resolve()).replace('/', '\\')


def _win_to_host(path, outdir):
    path = path.strip('"').strip("'")
    if len(path) >= 2 and path[1] == ':' and path[0].upper() == 'Z':
        return Path('/' + path[2:].replace('\\', '/'))
    if re.match(r'^[A-Za-z]:', path) or path.startswith('\\\\'):
        return None
    return Path(outdir) / path.replace('\\', '/')


def _unquote(token):
    return token[1:-1] if len(token) >= 2 and token[0] == token[-1] == '"' else token


def find_postprocess_scripts(outdir):
    """Return (build_scripts, mover_scripts) in the order FitGirl runs them."""
    out = Path(outdir)
    builds = []
    for folder in (out / 'work' / 'work', out / 'work'):
        if folder.is_dir():
            found = sorted(p for p in folder.glob('build*.bat') if p.is_file())
            if found:
                builds = found
                break
    movers = []
    for candidate in (out / 'mover' / 'mover.bat', out / 'mover.bat',
                      out / 'work' / 'mover.bat', out / 'work' / 'work' / 'mover.bat'):
        if candidate.is_file():
            movers.append(candidate)
            break
    return builds, movers


def find_restore_scripts(outdir):
    out = Path(outdir)
    scripts = []
    for folder in (out / 'restore', out, out / 'work', out / 'work' / 'work'):
        if folder.is_dir():
            scripts = sorted(p for p in folder.glob('restore*.bat') if p.is_file())
            if scripts:
                break
    return scripts


def _tool_work_dir(outdir, script):
    """Directory containing the repack's Windows helper tools (work/work)."""
    out = Path(outdir)
    for candidate in (out / 'work' / 'work', out / 'work'):
        if (candidate / 'countdown.exe').exists() or (candidate / 'fgpack.exe').exists():
            return candidate
    return script.parent


# ---------- app overlay ----------
def overlay_app(payload_root, outdir, log):
    """Copy files FitGirl's installer would place from setup.exe's app/ folder."""
    if not payload_root:
        return 0
    app = Path(payload_root) / 'app'
    if not app.is_dir():
        return 0
    out = Path(outdir)
    copied = 0
    for src in sorted(app.rglob('*')):
        if not src.is_file():
            continue
        rel = src.relative_to(app)
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        copied += 1
    if copied:
        log(f'installed {copied} setup-embedded file(s) from app/')
    return copied


# ---------- file index / cwd inference ----------
def build_file_index(outdir):
    index = {}
    for root, _dirs, files in os.walk(outdir):
        root_path = Path(root)
        for name in files:
            index.setdefault(name.lower(), []).append(root_path)
    return index


def infer_command_cwd(lines, outdir, index, base_cwd=None):
    """Choose the directory relative file references in a command list live in.

    FitGirl's installer runs build scripts with a per-script working directory
    (game root for most games, a temp/NN folder for chunk lists, Data/ for
    some games). The command lists reference their inputs by bare file name
    or by relative path under that working directory. Returns
    (cwd, found_any_input).
    """
    out = Path(outdir)
    base = Path(base_cwd) if base_cwd is not None else None
    roots = []
    for root in (base, out):
        if root is not None and root not in roots:
            roots.append(root)
    votes = Counter()
    for line in lines:
        for raw in TOKEN.findall(line):
            tok = _unquote(raw).strip("'")
            if not tok or tok.startswith('-'):
                continue
            if re.match(r'^[A-Za-z]:', tok) or tok.startswith('\\\\') or tok.startswith('/'):
                continue
            rel = tok.replace('\\', '/')
            name = rel.rsplit('/', 1)[-1].lower()
            if not name or '.' not in name:
                continue
            # tokens can have batch operators glued on (file.fga&&del)
            name = re.split(r'[&|<>]', name)[0]
            if not name:
                continue
            if '/' in rel:
                matched = False
                for root in roots:
                    candidate = root / rel
                    if candidate.exists():
                        votes[root] += 1
                        matched = True
                if matched:
                    continue
                # The script may run in a subfolder (for example Data/) while
                # the command list omits that prefix (m\01.fgpack). Match the
                # token's path suffix against files anywhere in the game tree.
                rel_parts = [p.lower() for p in rel.replace('\\', '/').split('/') if p]
                for folder in index.get(name, []):
                    try:
                        file_rel = (folder / name).relative_to(out)
                    except ValueError:
                        continue
                    file_parts = [p.lower() for p in file_rel.parts]
                    if rel_parts and file_parts[-len(rel_parts):] == rel_parts:
                        cwd_candidate = folder
                        for _ in rel_parts[:-1]:
                            cwd_candidate = cwd_candidate.parent
                        try:
                            cwd_candidate.relative_to(out)
                        except ValueError:
                            continue
                        votes[cwd_candidate] += 1
            else:
                if base is not None and (base / name).exists():
                    votes[base] += 1
                elif name in index:
                    for folder in index[name]:
                        votes[folder] += 1
    if not votes:
        return base if base is not None else out, False
    return votes.most_common(1)[0][0], True


# ---------- script preparation ----------
def _sanitize_command_list(text, tools_parent):
    lines, dropped = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(('#', ';')):
            continue
        if COUNTDOWN.search(line) or URL.search(line) or RUN_EXE.search(line):
            dropped.append(line)
            continue
        _check_forbidden(line)
        lines.append(line.replace('fitgirl2-path', windows_path(tools_parent)))
    return lines, dropped


def _neutralize_wait_loops(lines, outdir, cwd, dropped):
    """Make FitGirl's 'if not exist X goto label' polling loops safe.

    Build scripts poll for files with countdown.exe loops while other build
    scripts or the installer extraction produce them. Shard runs extraction
    to completion first, so an input that is already on disk passes at once;
    a file that is genuinely absent (for example from an optional part that
    was not downloaded) must not spin forever. Those blocks are skipped.
    """
    out = Path(outdir)
    work_cwd = Path(cwd)
    labels = {m.group(1).lower(): i for i, line in enumerate(lines) if (m := LABEL.match(line))}
    positions = sorted((i, m.group(1)) for i, line in enumerate(lines) if (m := LABEL.match(line)))
    result = list(lines)

    def exists(filename):
        if re.match(r'^[A-Za-z]:', filename):
            host = _win_to_host(filename, out)
            return bool(host and host.exists())
        rel = filename.replace('\\', '/')
        return (work_cwd / rel).exists() or (out / rel).exists()

    for i, line in enumerate(lines):
        m = IF_NOT_EXIST_GOTO.match(line)
        if not m:
            continue
        filename = m.group(1) or m.group(2)
        target = m.group(3).lower()
        if target not in labels:
            continue
        label_i = labels[target]
        if label_i >= i:
            continue
        between = [l.strip() for l in lines[label_i + 1:i]]
        if any(l and not l.lower().startswith(('rem ', '@rem ', '::')) for l in between):
            continue
        if exists(filename):
            result[i] = f'rem [shard] input present: {filename}'
        else:
            # If an earlier step in this same script can produce the file, keep
            # the original loop: it will pass as soon as that step ran. A file
            # nobody produced (missing optional input) must not spin forever.
            base = filename.replace('\\', '/').rsplit('/', 1)[-1].lower()
            produced_earlier = False
            for prev in lines[:label_i]:
                pl = prev.strip()
                if not pl or pl.lower().startswith(('del ', 'if not exist', 'rem ', '@rem ', '::')):
                    continue
                for raw in TOKEN.findall(pl):
                    tok = _unquote(raw).replace('\\', '/').rstrip('&|').lower()
                    if tok.rsplit('/', 1)[-1] == base and ('.' in tok or '/' in tok):
                        produced_earlier = True
                        break
                if produced_earlier:
                    break
            if produced_earlier:
                continue
            nxt = [(pos, name) for pos, name in positions if pos > i]
            result[i] = f'goto :{nxt[0][1]}' if nxt else 'exit /b 0'
            dropped.append(f'wait loop skipped (missing {filename})')
    return result


def _target_workers(nlines):
    if nlines < 64:
        return 1
    return max(1, min(8, os.cpu_count() or 4))


def prepare_build_script(text, outdir, script, work=None, base_cwd=None):
    """Patch a FitGirl batch script and return (patched_text, dropped, cwd).

    - rewrites ``fitgirl2-path`` to the real tool directory;
    - drops ad/sleep commands (countdown.exe, http URLs);
    - turns ``run.exe <url> <fitgirlNN.txt> <workers>`` lines into safe runs of
      the sanitized command list (or skips them when their inputs are absent);
    - neutralizes polling loops so missing optional inputs cannot hang.
    """
    out = Path(outdir)
    tools_dir = _tool_work_dir(out, script)
    tools_parent = tools_dir.parent
    index = build_file_index(out)
    base_cwd_path = Path(base_cwd) if base_cwd is not None else None
    if base_cwd_path is not None:
        try:
            base_cwd_path.resolve().relative_to(out.resolve())
        except ValueError:
            base_cwd_path = None
    stage_dir = (Path(work) if work else out / 'work' / 'shard') / 'scripts' / 'cmdlists'
    patched = text.replace('fitgirl2-path', windows_path(tools_parent))

    lines, dropped, cmd_cwds = [], [], []
    for raw in patched.splitlines():
        line = raw.strip()
        if not line:
            lines.append(raw)
            continue
        if COUNTDOWN.search(line):
            dropped.append(line)
            continue
        if RUN_EXE.search(line):
            tokens = TOKEN.findall(line)
            txt_idx, host_txt = None, None
            for ti, tok in enumerate(tokens):
                candidate = _unquote(tok)
                if candidate.lower().endswith('.txt'):
                    host = _win_to_host(candidate, out)
                    if host and host.is_file():
                        txt_idx, host_txt = ti, host
                        break
            if txt_idx is None:
                dropped.append(line)
                continue
            raw_txt = host_txt.read_text(encoding='cp1252', errors='replace')
            cmd_lines, cmd_dropped = _sanitize_command_list(raw_txt, tools_parent)
            dropped.extend(cmd_dropped)
            cmd_cwd, found = infer_command_cwd(cmd_lines, out, index, base_cwd=base_cwd_path)
            if not found:
                dropped.append(f'{host_txt.name}: input files were not extracted '
                               '(missing optional part?)')
                lines.append(
                    f'rem [shard] skipped {host_txt.name}: its input files were not extracted '
                    '(missing optional part?)'
                )
                continue
            cmd_cwds.append(cmd_cwd)
            stage_dir.mkdir(parents=True, exist_ok=True)
            staged = stage_dir / f'{script.parent.name}_{script.stem}_{host_txt.name}'
            staged.write_text('\n'.join(cmd_lines) + ('\n' if cmd_lines else ''),
                              encoding='cp1252', errors='replace')
            new_tokens = list(tokens)
            new_tokens[txt_idx] = f'"{windows_path(staged)}"'
            workers_idx = txt_idx + 1
            if workers_idx < len(new_tokens) and new_tokens[workers_idx].isdigit():
                target = _target_workers(len(cmd_lines))
                if int(new_tokens[workers_idx]) < target:
                    new_tokens[workers_idx] = str(target)
            lines.append(' '.join(new_tokens))
            continue
        if URL.search(line):
            dropped.append(line)
            continue
        _check_forbidden(line)
        lines.append(line)

    if cmd_cwds:
        cwd = Counter(cmd_cwds).most_common(1)[0][0]
    else:
        inferred, found = infer_command_cwd(lines, out, index, base_cwd=base_cwd_path)
        cwd = inferred if found else (base_cwd_path if base_cwd_path is not None else out)
    lines = _neutralize_wait_loops(lines, out, cwd, dropped)
    return '@echo off\r\n' + '\n'.join(lines) + '\n', dropped, cwd


def prepare_script(text, outdir, script, work=None):
    """Backward-compatible helper returning (patched_text, dropped_lines)."""
    patched, dropped, _cwd = prepare_build_script(text, outdir, script, work=work)
    return patched, dropped


def _log_tail(path, offset, max_bytes=4000):
    try:
        with open(path, 'rb') as f:
            f.seek(offset)
            data = f.read()[-max_bytes:]
        text = data.decode('cp1252', errors='replace')
        lines = [l for l in text.splitlines() if l.strip()]
        return '\n'.join(lines[-10:])
    except OSError:
        return ''


def _run_batch(script, outdir, env, work, log_handle, status_fn=None, strict=True,
               cwd=None, log=None, base_cwd=None):
    out = Path(outdir)
    text = script.read_text(encoding='cp1252', errors='replace')
    patched, dropped, inferred_cwd = prepare_build_script(
        text, out, script, work=work, base_cwd=base_cwd if base_cwd is not None else cwd
    )
    run_cwd = Path(cwd) if cwd is not None else inferred_cwd
    if dropped:
        for item in dropped:
            log_handle.write(f'[shard] {script.name}: skipped {item}\n'.encode(
                'cp1252', errors='replace'))
        log_handle.write(f'[shard] skipped {len(dropped)} line(s) in {script.name}\n'.encode())
        log_handle.flush()
        if log:
            sample = '; '.join(dropped[:3]) + (f' (+{len(dropped) - 3} more)' if len(dropped) > 3 else '')
            log(f'{script.name}: skipped {len(dropped)} unsupported/missing line(s): {sample}')
    if log:
        log(f'post-processing: running {script.name} in {run_cwd}')
    stage_dir = Path(work) / 'scripts'
    stage_dir.mkdir(parents=True, exist_ok=True)
    target = stage_dir / f'{script.parent.name}_{script.name}'
    target.write_text(patched, encoding='cp1252', errors='replace')
    if status_fn:
        status_fn(phase=f'post-processing: {script.name}', script=script.name)

    wine = os.path.join(env['PORTER_WINE'], 'wine')
    cmd = [wine, 'cmd', '/c', windows_path(target)]
    started = time.time()
    log_handle.flush()
    start_offset = log_handle.tell()
    proc = subprocess.Popen(cmd, cwd=str(run_cwd), env=env,
                            stdin=subprocess.DEVNULL, stdout=log_handle,
                            stderr=subprocess.STDOUT)
    while proc.poll() is None:
        if status_fn:
            status_fn(phase=f'post-processing: {script.name}',
                      seconds=int(time.time() - started))
        time.sleep(1)
    log_handle.flush()
    if proc.returncode != 0:
        tail = _log_tail(log_handle.name, start_offset)
        message = (f'{script.name}: post-processing exit {proc.returncode} '
                   f'(see {Path(work) / "logs"})')
        if strict:
            raise RuntimeError(message + (f'\n{tail}' if tail else ''))
        log_handle.write(f'[shard] warning: {message}; continuing\n'.encode())
        log_handle.write((tail + '\n').encode('cp1252', errors='replace'))
        log_handle.flush()
    else:
        log_handle.write(f'[shard] {script.name}: finished in {time.time() - started:.0f}s\n'.encode())
        log_handle.flush()
        if log:
            log(f'{script.name}: finished in {time.time() - started:.0f}s')
    return proc.returncode


# ---------- Wwise PCK builder ----------
def parse_pck_map(map_path):
    data = Path(map_path).read_bytes()
    if len(data) < 4:
        raise RuntimeError(f'{Path(map_path).name}: empty PCK map')
    count = struct.unpack_from('<I', data, 0)[0]
    off, entries = 4, []
    for _ in range(count):
        end = data.find(b'\0', off)
        if end < 0 or end + 9 > len(data):
            raise RuntimeError(f'{Path(map_path).name}: malformed PCK map')
        name = data[off:end].decode('latin1', errors='replace').replace('\\', '/')
        off = end + 1
        offset = struct.unpack_from('<Q', data, off)[0]
        off += 8
        entries.append((name, offset))
    return entries


def find_builder_exe(payload_root):
    if not payload_root:
        return None
    root = Path(payload_root)
    direct = [root / 'tmp' / '_Redist' / 'builder.exe', root / 'app' / '_Redist' / 'builder.exe']
    for candidate in direct:
        if candidate.is_file():
            return candidate
    for candidate in sorted(root.rglob('builder.exe')):
        if candidate.is_file():
            return candidate
    return None


def run_builder_map(map_path, env, work, payload_root, log, status_fn=None):
    """Rebuild one Wwise *.pck from its *.pck.map/*.pck.sml and *.fga chunks."""
    map_path = Path(map_path)
    base_name = map_path.name[:-len('.map')]           # 01.pck
    sml_path = map_path.with_name(base_name + '.sml')  # 01.pck.sml
    entries = parse_pck_map(map_path)
    map_dir = map_path.parent
    fgas = []
    missing = []
    for name, _offset in entries:
        path = map_dir / name
        if path.is_file():
            fgas.append(path)
        else:
            missing.append(name)
    if not entries:
        return False
    if not fgas and missing:
        log(f'builder: skipping {base_name}; none of its {len(missing)} resource(s) were generated')
        return False
    if missing:
        sample = ', '.join(missing[:3])
        raise RuntimeError(
            f'{base_name}: {len(missing)} generated resource(s) missing before PCK build '
            f'(e.g. {sample}); a build script step failed or an input part is missing'
        )
    if not sml_path.is_file():
        raise RuntimeError(f'{base_name}: missing {sml_path.name} for PCK build')
    builder = find_builder_exe(payload_root)
    if not builder:
        raise RuntimeError(f'{base_name}: setup payload does not contain builder.exe')
    logs = Path(work) / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    output = map_dir / base_name
    output.unlink(missing_ok=True)
    expected_size = sml_path.stat().st_size + sum(p.stat().st_size for p in fgas)
    log_path = logs / f'builder-{base_name}.log'
    if status_fn:
        status_fn(phase=f'post-processing: building {base_name}')
    wine = os.path.join(env['PORTER_WINE'], 'wine')
    started = time.time()
    with open(log_path, 'wb') as log_handle:
        proc = subprocess.Popen([wine, windows_path(builder), base_name], cwd=str(map_dir),
                                env=env, stdin=subprocess.DEVNULL, stdout=log_handle,
                                stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if status_fn:
                status_fn(phase=f'post-processing: building {base_name}',
                          seconds=int(time.time() - started))
            time.sleep(1)
    text = log_path.read_text('cp1252', errors='replace')
    if proc.returncode != 0 or 'Fatal error' in text or not output.is_file():
        detail = '; '.join(l for l in text.splitlines() if l.strip())[-500:]
        raise RuntimeError(f'{base_name}: builder failed ({detail or "no output"})')
    if output.stat().st_size != expected_size:
        raise RuntimeError(
            f'{base_name}: builder produced {output.stat().st_size} bytes, expected {expected_size}'
        )
    log(f'builder: {base_name} written ({output.stat().st_size / 1e9:.2f} GB from '
        f'{len(fgas)} chunk(s) + {sml_path.stat().st_size / 1e9:.2f} GB base)')
    return True


def run_builders(outdir, env, work, payload_root, log, status_fn=None):
    """Rebuild every Wwise *.pck from its *.pck.map/*.pck.sml and *.fga chunks."""
    out = Path(outdir)
    maps = []
    for map_path in sorted(out.rglob('*.pck.map')):
        rel = map_path.relative_to(out)
        if any(part.lower() in ('work', 'mover', 'restore') for part in rel.parts[:-1]):
            continue
        maps.append(map_path)
    built = 0
    for map_path in maps:
        built += run_builder_map(map_path, env, work, payload_root, log, status_fn)
    return built


# ---------- final MD5 verification ----------
def _required_tops(source, skip, archive_files=None):
    """Top-level names present because required repack parts were extracted.

    ``archive_files`` is the list of relative paths the extracted parts
    supplied. When given it is used instead of re-reading the parts, which may
    already have been deleted.
    """
    if archive_files is not None:
        tops = set()
        for raw in archive_files:
            path = str(raw).replace('\\', '/').lstrip('/')
            if path:
                tops.add(path.split('/')[0].lower())
        return tops
    if source is None:
        return None
    tops = set()
    skip_l = {s.lower() for s in (skip or [])}
    for archive in repack.find_archives(source):
        if archive.name.lower() in skip_l:
            continue
        try:
            blocks = repack.map_archive(archive)
        except Exception:
            continue
        for block in blocks:
            for entry in block.get('files', []):
                path = entry.get('path', '').replace('\\', '/').lstrip('/')
                if path:
                    tops.add(path.split('/')[0].lower())
    return tops


def find_md5_manifests(outdir):
    out = Path(outdir)
    manifests = []
    for root, dirs, files in os.walk(out):
        dirs[:] = [d for d in dirs if d.lower() not in ('work', 'mover', 'restore', 'temp')]
        for name in files:
            low = name.lower()
            if low == 'fitgirl.md5' or low.endswith('.addon'):
                manifests.append(Path(root) / name)
    return sorted(manifests)


def _md5_file(path):
    digest = hashlib.md5()
    with open(path, 'rb') as f:
        while chunk := f.read(4 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_ci(base, rel):
    """Resolve a Windows-style relative path case-insensitively under base."""
    cur = Path(base)
    for part in str(rel).replace('\\', '/').split('/'):
        if part in ('', '.'):
            continue
        if part == '..':
            cur = cur.parent
            continue
        nxt = cur / part
        if not nxt.exists():
            if not cur.is_dir():
                return None
            match = None
            try:
                for child in cur.iterdir():
                    if child.name.lower() == part.lower():
                        match = child
                        break
            except OSError:
                return None
            if match is None:
                return None
            nxt = match
        cur = nxt
    return cur


def _duplicate_index(outdir):
    """Index existing game files by basename, excluding FitGirl staging folders."""
    index = {}
    for root, dirs, files in os.walk(outdir):
        dirs[:] = [d for d in dirs if d.lower() not in ('work', 'mover', 'restore', 'temp')]
        root_path = Path(root)
        for name in files:
            index.setdefault(name.lower(), []).append(root_path / name)
    return index


def _prune_empty_dirs(path, stop):
    cur = Path(path)
    stop = Path(stop)
    while cur != stop:
        try:
            cur.relative_to(stop)
        except ValueError:
            break
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def verify_fitgirl_files(outdir, source, skip, payload_root, work, log, status_fn=None,
                         archive_files=None):
    out = Path(outdir).resolve()
    manifests = find_md5_manifests(out)
    if not manifests:
        log('no FitGirl MD5 manifest found; skipping final hash verification')
        return 0
    # Some repacks extract archive members at the install root while the
    # manifest expects them one folder down (for example game/anim.rpf).
    # Move those root files before hashing so external volumes are not forced
    # to duplicate multi-GB data and the root stays clean.
    entries = []
    target_paths = set()
    for manifest in manifests:
        for raw in manifest.read_text(encoding='utf-8', errors='replace').splitlines():
            m = MD5_LINE.match(raw.strip())
            if not m:
                continue
            rel = m.group(2).replace('\\', '/')
            logical = Path(os.path.normpath(str(manifest.parent / rel)))
            try:
                rel_under = logical.relative_to(out)
            except ValueError:
                continue
            entries.append((manifest, rel, rel_under))
            target_paths.add(rel_under.as_posix().lower())
    for manifest, rel, rel_under in entries:
        if len(rel_under.parts) < 2:
            continue
        if _resolve_ci(out, rel_under.as_posix()) is not None:
            continue
        root_rel = Path(*rel_under.parts[1:]).as_posix()
        if root_rel.lower() in target_paths:
            continue
        root_source = _resolve_ci(out, root_rel)
        if root_source is None or not root_source.is_file():
            continue
        dest = out / rel_under
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root_source), str(dest))
        _prune_empty_dirs(root_source.parent, out)
        log(f'moved {Path(root_rel)} -> {rel_under}')
    required_tops = _required_tops(source, skip, archive_files)
    # Top-level names that appear in any manifest, used to distinguish shared
    # staging files at the game root from files already inside an edition dir.
    target_tops = set()
    for manifest in manifests:
        for raw in manifest.read_text(encoding='utf-8', errors='replace').splitlines():
            m = MD5_LINE.match(raw.strip())
            if not m:
                continue
            rel = m.group(2).replace('\\', '/')
            logical = Path(os.path.normpath(str(manifest.parent / rel)))
            try:
                rel_under = logical.relative_to(out)
            except ValueError:
                continue
            if rel_under.parts:
                target_tops.add(rel_under.parts[0].lower())
    cache = {}
    dup_index = None
    failures = []
    verified = 0
    restored = 0
    skipped_optional = 0
    total_entries = 0
    active_roots = set()
    active_root_target = False
    last_status = 0.0
    for manifest in manifests:
        for raw in manifest.read_text(encoding='utf-8', errors='replace').splitlines():
            m = MD5_LINE.match(raw.strip())
            if not m:
                continue
            total_entries += 1
            expected, rel = m.group(1).lower(), m.group(2).replace('\\', '/')
            logical = Path(os.path.normpath(str(manifest.parent / rel)))
            try:
                rel_under = logical.relative_to(out)
            except ValueError:
                skipped_optional += 1
                continue
            top = rel_under.parts[0].lower() if rel_under.parts else ''
            if required_tops is not None and top not in required_tops:
                skipped_optional += 1
                continue
            active_roots.add(top)
            if len(rel_under.parts) <= 1:
                active_root_target = True
            target = _resolve_ci(manifest.parent, rel)
            resolved = target.resolve() if target is not None else None
            actual = None
            if resolved is not None:
                key = str(resolved)
                if key not in cache:
                    cache[key] = _md5_file(resolved) if resolved.is_file() else None
                actual = cache[key]
            if actual != expected:
                # FitGirl's installer also brings shared root files (exe, dlls,
                # bix, shaders) into edition folders (DE/LE) that the batch
                # scripts never touch. Restore any missing/incorrect manifest
                # file from an existing copy with the same basename and hash.
                if dup_index is None:
                    dup_index = _duplicate_index(out)
                for candidate in dup_index.get(Path(str(rel_under)).name.lower(), []):
                    try:
                        cpath = candidate.resolve()
                    except OSError:
                        continue
                    if resolved is not None and cpath == resolved:
                        continue
                    if not cpath.is_file():
                        continue
                    ckey = str(cpath)
                    if ckey not in cache:
                        cache[ckey] = _md5_file(cpath)
                    if cache[ckey] != expected:
                        continue
                    dest = out / rel_under
                    try:
                        c_rel = cpath.relative_to(out)
                    except ValueError:
                        continue
                    c_top = c_rel.parts[0].lower() if c_rel.parts else ''
                    # A top-level shared staging file (or one under root data/)
                    # moves into the edition folder; files already inside another
                    # edition folder are linked/copied so both stay complete.
                    staging = (c_top not in target_tops
                               and c_top not in ('_redist', 'work', 'mover', 'restore', 'temp'))
                    try:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        if dest.exists() or dest.is_symlink():
                            if dest.resolve() == cpath:
                                continue
                            dest.unlink()
                        if staging:
                            shutil.move(str(cpath), str(dest))
                            _prune_empty_dirs(cpath.parent, out)
                            action = 'moved'
                        else:
                            try:
                                os.link(cpath, dest)
                            except OSError:
                                shutil.copy2(cpath, dest)
                            action = 'restored'
                    except OSError as exc:
                        log(f'could not restore {rel_under} from {cpath}: {exc}')
                        continue
                    resolved = dest.resolve()
                    cache[str(resolved)] = expected
                    actual = expected
                    restored += 1
                    entry_list = dup_index.setdefault(dest.name.lower(), [])
                    if dest not in entry_list:
                        entry_list.append(dest)
                    log(f'{action} {rel_under} from {cpath.relative_to(out)}')
                    if status_fn:
                        status_fn(phase='post-processing: restoring shared files',
                                  restored=restored)
                    break
            if actual is None:
                failures.append((str(rel_under), 'missing'))
            elif actual != expected:
                failures.append((str(rel_under), 'MD5 mismatch'))
            else:
                verified += 1
            now = time.time()
            if status_fn and now - last_status > 2:
                last_status = now
                status_fn(phase='verifying FitGirl files', verified=verified,
                          verify_total=total_entries)
    if failures:
        fail_log = Path(work) / 'logs' / 'fitgirl-md5-failures.log'
        fail_log.parent.mkdir(parents=True, exist_ok=True)
        fail_log.write_text('\n'.join(f'{p}: {why}' for p, why in failures) + '\n')
        for path, why in failures[:20]:
            log(f'verification failure: {path}: {why}')
        sample = '; '.join(f'{p} ({why})' for p, why in failures[:3])
        more = f' (+{len(failures) - 3} more, see {fail_log})' if len(failures) > 3 else ''
        raise RuntimeError(f'FitGirl MD5 verification failed for {len(failures)} file(s): {sample}{more}')
    # If every verified file lives inside one edition subfolder (for example
    # DE/), loose helper files left at the root (such as a crack .ini) belong
    # in that folder too, and a duplicate exe at the root must not remain for
    # launchers to pick by mistake.
    if not active_root_target and len(active_roots) == 1:
        only = next(iter(active_roots))
        edition = next((p for p in out.iterdir() if p.is_dir() and p.name.lower() == only), None)
        if edition is not None:
            for item in list(out.iterdir()):
                if not item.is_file() or item.name.startswith('.'):
                    continue
                low = item.name.lower()
                if low == 'fitgirl.md5' or low.endswith('.addon'):
                    continue
                dest = edition / item.name
                if dest.exists():
                    continue
                try:
                    shutil.move(str(item), str(dest))
                    log(f'moved root file {item.name} into {edition.name}/')
                except OSError as exc:
                    log(f'warning: could not move {item.name} into {edition.name}/: {exc}')
    log(f'verified {verified} FitGirl file(s) against {len(manifests)} MD5 manifest(s)'
        + (f'; restored {restored} shared file(s)' if restored else '')
        + (f'; skipped {skipped_optional} optional/absent entries' if skipped_optional else ''))
    return verified


# ---------- game executable detection ----------
_HELPER_DIRS = {
    '_redist', 'redist', '__installer', 'installers', 'support', 'directx', 'dxredist',
    'dotnet', 'vcredist', 'commonredist', 'work', 'mover', 'restore', 'temp', 'tmp',
}
_HELPER_EXE_HINTS = (
    'unins', 'setup', 'redist', 'crashhandler', 'crashreport', 'dxsetup', 'dxwebsetup',
    'quicksfv', 'language selector', 'language_selector', 'vcredist', 'dotnet',
)


def find_game_executable(outdir):
    """Pick the main game executable to pin in the bottle (relative POSIX path).

    Helper executables installed by FitGirl in _Redist/Installers and launchers
    such as Language Selector are ignored; the largest remaining executable in
    the game tree is the primary game binary for the repacks seen so far.
    """
    out = Path(outdir)
    candidates = []
    for root, dirs, files in os.walk(out):
        rel_root = Path(root).relative_to(out)
        dirs[:] = [
            d for d in dirs
            if d.lower() not in _HELPER_DIRS and d.lower() not in ('work', 'mover', 'restore', 'temp')
        ]
        for name in files:
            low = name.lower()
            if not low.endswith('.exe') or name.startswith('.'):
                continue
            if any(hint in low for hint in _HELPER_EXE_HINTS):
                continue
            path = Path(root) / name
            try:
                size = path.stat().st_size
            except OSError:
                continue
            candidates.append((size, len(rel_root.parts), low, path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    return candidates[0][3].relative_to(out).as_posix()


# ---------- setup.exe plan replay ----------
def _preserve_postprocess_inputs(outdir, work):
    """Keep pristine build/mover/restore inputs under work for recovery."""
    out = Path(outdir)
    dest = Path(work) / 'scripts' / 'originals'
    try:
        for pattern in ('build*.bat', 'fitgirl*.txt'):
            for folder in (out / 'work' / 'work', out / 'work'):
                if not folder.is_dir():
                    continue
                for path in folder.glob(pattern):
                    target = dest / path.parent.relative_to(out) / path.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists():
                        shutil.copy2(path, target)
        for rel_dir in ('mover', 'restore'):
            folder = out / rel_dir
            if not folder.is_dir():
                continue
            for path in folder.glob('*.bat'):
                target = dest / rel_dir / path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.exists():
                    shutil.copy2(path, target)
    except OSError:
        pass


def _resolve_plan_path(outdir, rel):
    out = Path(outdir).resolve()
    path = (out / str(rel).replace('\\', '/')).resolve()
    try:
        path.relative_to(out)
    except ValueError as exc:
        raise RuntimeError(f'setup plan path escaped the game folder: {rel}') from exc
    return path


def _resolve_temp_literal(outdir, payload_root, temp_bases, literal):
    """Resolve a {tmp}\\... literal to the extracted helper/script on disk."""
    out = Path(outdir)
    text = str(literal).strip().strip('"')
    m = re.match(r'^\{tmp\}[\\/](.*)$', text, re.I)
    if not m:
        return None
    rest = m.group(1).replace('\\', '/').strip('/')
    candidates = []
    if payload_root:
        candidates.append(Path(payload_root) / 'tmp' / rest)
    for base in reversed(temp_bases or []):
        if base:
            candidates.append(out / base / rest)
            candidates.append(out / base / base / rest)
    candidates.append(out / 'work' / 'work' / rest)
    candidates.append(out / rest)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _run_plan_process(cmd, cwd, env, log_handle, status_fn, phase, timeout_note=None):
    log_handle.flush()
    started = time.time()
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                            stdout=log_handle, stderr=subprocess.STDOUT)
    while proc.poll() is None:
        if status_fn:
            status_fn(phase=phase, seconds=int(time.time() - started))
        time.sleep(1)
    log_handle.flush()
    return proc.returncode


def _safe_replay_shell(command):
    for part in [p.strip() for p in re.split(r'&&', command) if p.strip()]:
        tokens = [_unquote(t) for t in TOKEN.findall(part)]
        if not tokens:
            continue
        head = tokens[0].lower()
        if head not in ('del', 'rd', 'rmdir', 'move', 'copy', 'md', 'mkdir'):
            raise RuntimeError(f'refusing unsupported setup command: {part}')
        if '%' in part or '{' in part or re.search(r'[<>|^]', part):
            raise RuntimeError(f'refusing unsafe setup command characters: {part}')
        for tok in tokens[1:]:
            if tok.startswith('/'):
                continue
            if re.match(r'^[A-Za-z]:', tok) or tok.startswith('\\\\') or '..' in tok.replace('\\', '/').split('/'):
                raise RuntimeError(f'refusing unsafe setup command path: {part}')
    return command


def _run_plan_shell(command, run_cwd, env, log_handle, status_fn, label, log):
    _safe_replay_shell(command)
    wine = os.path.join(env['PORTER_WINE'], 'wine')
    if status_fn:
        status_fn(phase=f'post-processing: {label}')
    code = _run_plan_process([wine, 'cmd', '/c', command], run_cwd, env, log_handle,
                             status_fn, f'post-processing: {label}')
    if code != 0:
        log_handle.write(f'[shard] warning: setup command exited {code}: {command}\n'.encode(
            'cp1252', errors='replace'))
        log_handle.flush()


def _run_plan_helper(action, outdir, env, work, payload_root, temp_bases,
                     log_handle, status_fn, log):
    out = Path(outdir)
    run_cwd = _resolve_plan_path(out, action.workdir) if action.workdir else out.resolve()
    run_cwd.mkdir(parents=True, exist_ok=True)
    tool_path = _resolve_temp_literal(out, payload_root, temp_bases, action.tool)
    if tool_path is None:
        log(f'setup plan: skipping {action.label}; helper {action.tool} not found')
        log_handle.write(f'[shard] skipped {action.label}: helper {action.tool} not found\n'.encode())
        log_handle.flush()
        return False
    parts = [p.strip() for p in re.split(r'&&', action.args) if p.strip()]
    if not parts:
        return False
    tool_name = Path(tool_path).name.lower()
    if status_fn:
        status_fn(phase=f'post-processing: {action.label}')
    log(f'post-processing: {action.label} in {run_cwd}')
    if tool_name == 'builder.exe':
        args = [_unquote(t) for t in TOKEN.findall(parts[0])]
        if not args:
            return False
        base_name = args[0].replace('\\', '/')
        map_path = run_cwd / (base_name + '.map')
        if not map_path.is_file():
            resolved = _resolve_ci(run_cwd, base_name + '.map')
            if resolved is None or not resolved.is_file():
                log(f'setup plan: skipping builder {base_name}: map file not found')
                return False
            map_path = resolved
        built = run_builder_map(map_path, env, work, payload_root, log, status_fn)
        followups = ' && '.join(parts[1:])
        if built and followups:
            _run_plan_shell(followups, run_cwd, env, log_handle, status_fn,
                            action.label, log)
        return built
    args = [_unquote(tok) for tok in TOKEN.findall(parts[0])]
    code = _run_plan_process(
        [os.path.join(env['PORTER_WINE'], 'wine'), windows_path(tool_path), *args],
        run_cwd, env, log_handle, status_fn, f'post-processing: {action.label}')
    if code != 0:
        log_handle.write(f'[shard] warning: {action.label} exited {code}\n'.encode())
        log_handle.flush()
        return True
    followups = ' && '.join(parts[1:])
    if followups:
        _run_plan_shell(followups, run_cwd, env, log_handle, status_fn, action.label, log)
    return True


def _run_plan_batch(action, outdir, env, work, payload_root, temp_bases,
                    log_handle, status_fn, log):
    out = Path(outdir)
    script_path = _resolve_temp_literal(out, payload_root, temp_bases, action.script)
    if script_path is None:
        log(f'setup plan: skipping {action.label}; script {action.script} not found')
        log_handle.write(f'[shard] skipped {action.label}: {action.script} not found\n'.encode())
        log_handle.flush()
        return False
    run_cwd = _resolve_plan_path(out, action.workdir) if action.workdir else out.resolve()
    run_cwd.mkdir(parents=True, exist_ok=True)
    name = script_path.name.lower()
    strict = action.kind == 'build_script'
    if action.kind == 'batch_call' and (name == 'mover.bat' or name.startswith('restore')):
        strict = False
    code = _run_batch(script_path, out, env, work, log_handle, status_fn,
                      strict=strict, cwd=run_cwd, log=log, base_cwd=run_cwd)
    if code != 0 and not strict:
        log(f'{script_path.name}: exited {code} (optional step; final hash check will decide)')
    return True


def _run_plan_unpack(action, outdir, extractor, log_handle, status_fn, log, sequence=0):
    out = Path(outdir)
    archive = _resolve_ci(out, action.archive)
    if archive is None or not archive.is_file():
        log(f'setup plan: skipping unpack {action.archive}; archive not found')
        log_handle.write(f'[shard] skipped unpack {action.archive}: archive not found\n'.encode())
        log_handle.flush()
        return False
    target = _resolve_plan_path(out, action.target) if action.target else out.resolve()
    target.mkdir(parents=True, exist_ok=True)
    if extractor is None:
        log(f'setup plan: cannot unpack {action.archive} without extractor')
        return False
    if status_fn:
        status_fn(phase=f'post-processing: unpacking {archive.name}')
    log(f'post-processing: unpacking {action.archive} into {action.target or "."}')
    extractor.extract_nested_archive(archive, target, sequence=sequence)
    return True


def postprocess_plan(outdir, env, work, log, plan, status_fn=None, source=None, skip=None,
                     payload_root=None, extractor=None, archive_files=None):
    out = Path(outdir)
    work = Path(work)
    did = False
    if payload_root:
        did = overlay_app(payload_root, out, log) > 0 or did
    logs = work / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    scripts_dir = work / 'scripts'
    scripts_dir.mkdir(parents=True, exist_ok=True)
    _preserve_postprocess_inputs(out, work)
    try:
        import json
        (scripts_dir / 'setup_plan.json').write_text(
            json.dumps(plan.summary(), indent=2), encoding='utf-8')
    except Exception:
        pass
    log_path = logs / 'fitgirl-postprocess.log'
    temp_bases = list(getattr(plan, 'temp_bases', []) or [])
    run_kinds = {'build_script', 'batch_call', 'helper', 'shell', 'unpack_archive'}
    unpack_sequence = 0
    with open(log_path, 'ab') as log_handle:
        for action in plan.actions:
            if action.kind in ('extract_volume', 'extract_temp_volume'):
                continue
            if status_fn:
                status_fn(phase=f'post-processing: {action.label}')
            if action.kind in ('build_script', 'batch_call'):
                did = _run_plan_batch(action, out, env, work, payload_root, temp_bases,
                                      log_handle, status_fn, log) or did
            elif action.kind == 'helper':
                did = _run_plan_helper(action, out, env, work, payload_root, temp_bases,
                                       log_handle, status_fn, log) or did
            elif action.kind == 'shell':
                _run_plan_shell(action.command, _resolve_plan_path(out, action.workdir)
                                if action.workdir else out.resolve(),
                                env, log_handle, status_fn, action.label, log)
                did = True
            elif action.kind == 'unpack_archive':
                unpack_sequence += 1
                did = _run_plan_unpack(action, out, extractor, log_handle,
                                       status_fn, log, sequence=unpack_sequence) or did
            elif action.kind in run_kinds:
                log(f'setup plan: skipping unsupported action {action.kind}')
    verify_fitgirl_files(out, source, skip, payload_root, work, log, status_fn,
                         archive_files=archive_files)
    if status_fn:
        status_fn(phase='cleaning FitGirl staging folders')
    shutil.rmtree(out / 'work', ignore_errors=True)
    shutil.rmtree(out / 'mover', ignore_errors=True)
    shutil.rmtree(out / 'restore', ignore_errors=True)
    (out / 'done.rpf').unlink(missing_ok=True)
    if did:
        log(f'FitGirl post-processing complete ({len(plan.actions)} setup plan step(s))')
    return did


# ---------- top-level orchestration ----------
def postprocess(outdir, env, work, log, status_fn=None, source=None, skip=None,
                payload_root=None, archive_files=None, plan=None, extractor=None):
    """Run every FitGirl post-extraction step and verify the finished install.

    Returns True when any installer-specific step ran.
    """
    if plan is not None and getattr(plan, 'usable', False):
        return postprocess_plan(outdir, env, work, log, plan, status_fn=status_fn,
                                source=source, skip=skip, payload_root=payload_root,
                                extractor=extractor, archive_files=archive_files)
    out = Path(outdir)
    work = Path(work)
    did = False
    if payload_root:
        did = overlay_app(payload_root, out, log) > 0 or did
    _preserve_postprocess_inputs(out, work)

    builds, movers = find_postprocess_scripts(out)
    restores = find_restore_scripts(out)
    logs = work / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / 'fitgirl-postprocess.log'
    with open(log_path, 'ab') as log_handle:
        for script in builds:
            _run_batch(script, out, env, work, log_handle, status_fn, strict=True, log=log)
        did = did or bool(builds)
        did = run_builders(out, env, work, payload_root, log, status_fn) > 0 or did
        for script in movers:
            code = _run_batch(script, out, env, work, log_handle, status_fn,
                              strict=False, cwd=out, log=log)
            if code != 0:
                log(f'{script.name}: exited {code} (missing optional moves; final hash check will decide)')
        did = did or bool(movers)
        for script in restores:
            code = _run_batch(script, out, env, work, log_handle, status_fn,
                              strict=False, cwd=out, log=log)
            if code != 0:
                log(f'{script.name}: exited {code} (optional restore; continuing)')
        did = did or bool(restores)

    verify_fitgirl_files(out, source, skip, payload_root, work, log, status_fn,
                         archive_files=archive_files)
    if status_fn:
        status_fn(phase='cleaning FitGirl staging folders')
    shutil.rmtree(out / 'work', ignore_errors=True)
    shutil.rmtree(out / 'mover', ignore_errors=True)
    shutil.rmtree(out / 'restore', ignore_errors=True)
    (out / 'done.rpf').unlink(missing_ok=True)
    if did:
        log(f'FitGirl post-processing complete ({len(builds)} build, '
            f'{len(movers)} mover, {len(restores)} restore script(s))')
    return did
