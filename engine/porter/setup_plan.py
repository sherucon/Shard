"""Read the ordered install steps from FitGirl's Inno Setup script.

FitGirl stores post-extraction work in the compiled PascalScript of setup.exe
instead of only in work/work/build*.bat: build scripts run in explicit
folders, helpers run between them, and generated .fgpack archives are unpacked
in place. The compiled script is kept in the setup header block (an LZMA1
stream) and its string literals are stored inline in program order.

This module decodes that header without running setup.exe and turns the
literals into a small ordered action list. Any unsupported or unreadable
script returns a plan with warnings/errors instead of failing the import.
"""
import dataclasses
import lzma
import re
import struct
import zlib
from pathlib import Path, PureWindowsPath

SETUP_LOADER_MAGIC = b'rDlPtS\xcd\xe6\xd7\x7b\x0b\x2a'
SETUP_LOADER_FIELDS = struct.Struct('<8I')
SETUP_DATA_MAGIC = b'Inno Setup Setup Data ('
SETUP_ID_SIZE = 64
SETUP_BLOCK_HEADER = struct.Struct('<IIB')
SETUP_CHUNK_SIZE = 4096
SETUP_CHUNK_CRC = struct.Struct('<I')
LZMA_PROPS_SIZE = 5
SETUP_HEADER_LIMIT = 64 * 1024 * 1024
IFPS_MAGIC = b'IFPS'
IFPS_CONSTANT = 0x01
IFPS_TMP_LITERAL = re.compile(rb'\{tmp\}\\', re.IGNORECASE)
MAX_LITERAL_SIZE = 1 << 16
CONTROL_BYTES = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]')

INSTALLER_EXEC = re.compile(r'^\{tmp\}\\((?:[^\\{}]+\\)*[^\\{}]+\.exe)$', re.IGNORECASE)
INSTALLER_WORKDIR = re.compile(r'^\{app\}(?:\\(.*?))?\\?$', re.IGNORECASE)
INSTALLER_GAME_FILE = re.compile(r'^\{app\}\\(.*[^\\])$', re.IGNORECASE)
INSTALLER_VOLUME = re.compile(r'^\{src\}\\([^\\/{}]+\.bin)$', re.IGNORECASE)
INSTALLER_BUILD_SCRIPT = re.compile(r'^\{tmp\}\\work\\(build\d*\.bat)$', re.IGNORECASE)
INSTALLER_BATCH = re.compile(r'^\{tmp\}\\([^\\{}]+\.(?:bat|cmd))$', re.IGNORECASE)
BATCH_CALL = '/c call'
UNARC_LITERALS = ('{tmp}\\arc.ini', '{tmp}\\unarc.dll')
KNOWN_HELPERS = {
    'x5.exe', 'x5n.exe', 'x2.exe', 'x2n.exe', 'x6.exe',
    'fgpack.exe', 'fgpack2.exe', 'fgpack3.exe', 'fgpack4.exe',
    'raw.exe', 'builder.exe', 'xtool.exe', 'rtool.exe', 'fsb.exe', 'oo2reck.exe',
}
SHELL_COMMANDS = {'del', 'rd', 'rmdir', 'move', 'copy', 'md', 'mkdir'}


@dataclasses.dataclass
class PlanAction:
    kind: str
    label: str
    workdir: str = ''
    volume: str = ''
    target: str = ''
    base: str = ''
    script: str = ''
    tool: str = ''
    args: str = ''
    archive: str = ''
    command: str = ''

    def to_dict(self):
        return {k: v for k, v in dataclasses.asdict(self).items() if v not in ('', None)}


@dataclasses.dataclass
class SetupPlan:
    actions: list
    temp_bases: list
    warnings: list
    errors: list
    setup: str = ''

    @property
    def usable(self):
        return bool(self.actions) and not self.errors

    def summary(self):
        return {
            'available': True,
            'usable': self.usable,
            'setup': self.setup,
            'action_count': len(self.actions),
            'actions': [a.to_dict() for a in self.actions],
            'temp_bases': self.temp_bases,
            'warnings': self.warnings,
            'errors': self.errors,
        }


def _decode_lzma1(payload):
    if len(payload) < LZMA_PROPS_SIZE or payload[0] >= 9 * 5 * 5:
        raise ValueError('setup header has invalid LZMA properties')
    props = payload[0]
    (dict_size,) = struct.unpack_from('<I', payload, 1)
    lzma_filter = {
        'id': lzma.FILTER_LZMA1,
        'lc': props % 9,
        'lp': props // 9 % 5,
        'pb': props // 45,
        'dict_size': min(dict_size, SETUP_HEADER_LIMIT),
    }
    decompressor = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[lzma_filter])
    return decompressor.decompress(payload[LZMA_PROPS_SIZE:], max_length=SETUP_HEADER_LIMIT)


def _find_setup_data(data):
    checked_size = SETUP_LOADER_FIELDS.size - SETUP_CHUNK_CRC.size
    table = data.find(SETUP_LOADER_MAGIC)
    while table >= 0:
        fields_at = table + len(SETUP_LOADER_MAGIC)
        if len(data) < fields_at + SETUP_LOADER_FIELDS.size:
            break
        fields = SETUP_LOADER_FIELDS.unpack_from(data, fields_at)
        version, offset0, table_crc = fields[0], fields[5], fields[7]
        checked = data[table:fields_at + checked_size]
        if version == 1 and zlib.crc32(checked) == table_crc:
            return int(offset0)
        table = data.find(SETUP_LOADER_MAGIC, table + 1)
    raise ValueError('no supported Inno Setup loader table found')


def read_setup_header(setup):
    data = Path(setup).read_bytes()
    offset0 = _find_setup_data(data)
    if not data.startswith(SETUP_DATA_MAGIC, offset0):
        raise ValueError('setup data header not found where loader points')
    position = offset0 + SETUP_ID_SIZE
    start = position + SETUP_BLOCK_HEADER.size
    if len(data) < start:
        raise ValueError('setup header is truncated')
    header_crc, stored_size, compressed = SETUP_BLOCK_HEADER.unpack_from(data, position)
    sizes = data[position + SETUP_CHUNK_CRC.size:start]
    block = data[start:start + stored_size]
    if zlib.crc32(sizes) != header_crc or len(block) != stored_size:
        raise ValueError('setup header is damaged')
    payload = bytearray()
    for offset in range(0, stored_size, SETUP_CHUNK_SIZE + SETUP_CHUNK_CRC.size):
        chunk_start = offset + SETUP_CHUNK_CRC.size
        if chunk_start >= stored_size:
            raise ValueError('setup header ends inside a chunk')
        (chunk_crc,) = SETUP_CHUNK_CRC.unpack_from(block, offset)
        chunk = block[chunk_start:chunk_start + SETUP_CHUNK_SIZE]
        if zlib.crc32(chunk) != chunk_crc:
            raise ValueError('setup header chunk fails its checksum')
        payload += chunk
    return _decode_lzma1(bytes(payload)) if compressed else bytes(payload)


def _literal_type(code):
    types = {}
    for match in IFPS_TMP_LITERAL.finditer(code):
        start = match.start() - 9
        if start >= 0 and code[start] == IFPS_CONSTANT:
            key = code[start + 1:start + 5]
            types[key] = types.get(key, 0) + 1
    if not types:
        return None
    return max(types.items(), key=lambda item: item[1])[0]


def installer_literals(header):
    start = header.find(IFPS_MAGIC)
    if start < 0:
        return []
    code = header[start:]
    string_type = _literal_type(code)
    if string_type is None:
        return []
    pattern = re.compile(
        re.escape(bytes([IFPS_CONSTANT]) + string_type) + rb'(.{4})', re.DOTALL
    )
    literals = []
    position = 0
    while match := pattern.search(code, position):
        (length,) = struct.unpack('<I', match.group(1))
        body = code[match.end():match.end() + length]
        if 0 < length <= MAX_LITERAL_SIZE and len(body) == length and not CONTROL_BYTES.search(body):
            literals.append(body.decode('cp1252', errors='replace'))
            position = match.end() + length
        else:
            position = match.start() + 1
    return literals


def _workdir(literal):
    match = INSTALLER_WORKDIR.match(literal)
    if match is None:
        return None
    return (match.group(1) or '').replace('\\', '/').strip('/')


def _clean_rel(path, warnings, what):
    path = path.replace('\\', '/').strip('/')
    parts = [p for p in path.split('/') if p and p != '.']
    if any(p == '..' for p in parts):
        warnings.append(f'refusing setup path outside game folder: {what} ({path})')
        return None
    if path.startswith('/') or re.match(r'^[A-Za-z]:', path):
        warnings.append(f'refusing absolute setup path: {what} ({path})')
        return None
    return '/'.join(parts)


def _safe_arg(arg_text, warnings, label):
    if '{' in arg_text or '%' in arg_text:
        warnings.append(f'{label}: unsupported placeholder in arguments, skipped')
        return False
    if re.search(r'[<>|]', arg_text):
        warnings.append(f'{label}: redirection/pipe in arguments, skipped')
        return False
    for raw in re.findall(r'"[^"]*"|\S+', arg_text):
        tok = raw.strip('"')
        if not tok or tok.startswith('-') or tok.startswith('/'):
            continue
        if re.match(r'^[A-Za-z]:', tok) or tok.startswith('\\\\'):
            warnings.append(f'{label}: absolute path in arguments, skipped')
            return False
        norm = tok.replace('\\', '/')
        if '..' in norm.split('/'):
            warnings.append(f'{label}: parent path in arguments, skipped')
            return False
    return True


def _safe_shell(command, warnings, label):
    parts = [p.strip() for p in re.split(r'&&', command) if p.strip()]
    if not parts or len(parts) > 20:
        warnings.append(f'{label}: unsupported shell command skipped')
        return None
    for part in parts:
        if '%' in part or '{' in part or re.search(r'[<>|^]', part):
            warnings.append(f'{label}: unsupported shell characters, skipped')
            return None
        tokens = [t.strip('"') for t in re.findall(r'"[^"]*"|\S+', part)]
        if not tokens:
            return None
        head = tokens[0].lower()
        if head not in SHELL_COMMANDS:
            warnings.append(f'{label}: unsupported setup command {head!r}, skipped')
            return None
        for tok in tokens[1:]:
            if tok.startswith('/'):
                continue
            if '{' in tok or '%' in tok or tok.startswith('\\\\') or re.match(r'^[A-Za-z]:', tok):
                warnings.append(f'{label}: unsafe path in setup command, skipped')
                return None
            if '..' in tok.replace('\\', '/').split('/'):
                warnings.append(f'{label}: parent path in setup command, skipped')
                return None
    return parts


def parse_literals(literals, setup_name='setup.exe'):
    actions, warnings = [], []
    temp_bases = []
    seen_openers = set()

    def fail(message):
        warnings.append(message)

    for index, literal in enumerate(literals):
        if index in seen_openers:
            continue
        low = literal.lower()
        # unarc.dll calls: either unpack a volume into the game/temp or an
        # archive from the game folder into a subfolder.
        if low == '{tmp}\\arc.ini' and index + 1 < len(literals) \
                and literals[index + 1].lower() == '{tmp}\\unarc.dll':
            first = literals[index + 2] if index + 2 < len(literals) else ''
            second = literals[index + 3] if index + 3 < len(literals) else ''
            third = literals[index + 4] if index + 4 < len(literals) else ''
            vol = INSTALLER_VOLUME.match(second)
            if vol and INSTALLER_WORKDIR.match(first):
                target = _workdir(first)
                if target is not None:
                    actions.append(PlanAction('extract_volume', f'extract {vol.group(1)}',
                                              volume=vol.group(1), target=target))
                    seen_openers.update(range(index, min(len(literals), index + 4)))
                    continue
            vol_third = INSTALLER_VOLUME.match(third)
            if first.lower() == '{tmp}\\' and vol:
                actions.append(PlanAction('extract_temp_volume', f'extract {vol.group(1)} to temp',
                                          volume=vol.group(1), base=''))
                seen_openers.update(range(index, min(len(literals), index + 4)))
                continue
            if vol_third and second.lower() == '{tmp}\\':
                base = _clean_rel(first, warnings, 'temp volume base')
                if base is not None:
                    temp_bases.append(base)
                    actions.append(PlanAction('extract_temp_volume',
                                              f'extract {vol_third.group(1)} to {base or "temp"}',
                                              volume=vol_third.group(1), base=base))
                    seen_openers.update(range(index, min(len(literals), index + 5)))
                    continue
            archive = INSTALLER_GAME_FILE.match(second)
            if archive and INSTALLER_WORKDIR.match(first):
                target = _workdir(first)
                rel = _clean_rel(archive.group(1), warnings, 'archive path')
                if target is not None and rel is not None:
                    actions.append(PlanAction('unpack_archive', f'unpack {rel}',
                                              archive=rel, target=target))
                    seen_openers.update(range(index, min(len(literals), index + 4)))
                    continue
            continue

        # {app}\Folder\ + /C call + {tmp}\NAME.bat + {cmd}
        if low.strip() == BATCH_CALL and index > 0 and index + 2 < len(literals):
            script = INSTALLER_BATCH.match(literals[index + 1].strip())
            if script and literals[index + 2].strip().lower() == '{cmd}':
                workdir = _workdir(literals[index - 1])
                if workdir is not None:
                    actions.append(PlanAction('batch_call', f'call {script.group(1)}',
                                              workdir=workdir, script=literals[index + 1].strip()))
                    seen_openers.add(index)
                    continue

        # {tmp}\work\buildNN.bat preceded by {app}\Folder\
        if INSTALLER_BUILD_SCRIPT.match(literal) and index > 0:
            workdir = _workdir(literals[index - 1])
            if workdir is not None:
                actions.append(PlanAction('build_script',
                                          f'run {PureWindowsPath(literal).name}',
                                          workdir=workdir, script=literal))
                seen_openers.add(index)
                continue

        # Builder/helper command: {app}\Folder\, /C , {tmp}\tool.exe, ARGS, {cmd}
        if index >= 2 and literals[index - 1].strip().lower() == '/c' \
                and index + 2 < len(literals) and literals[index + 2].strip().lower() == '{cmd}':
            match = INSTALLER_EXEC.match(literal.strip())
            workdir = _workdir(literals[index - 2])
            if match and workdir is not None:
                tool_name = PureWindowsPath(match.group(1)).name.lower()
                if tool_name in KNOWN_HELPERS:
                    arg_text = literals[index + 1]
                    if _safe_arg(arg_text, warnings, f'{tool_name} setup command'):
                        actions.append(PlanAction('helper', f'run {tool_name}',
                                                  workdir=workdir, tool=literal.strip(), args=arg_text))
                        seen_openers.update((index - 1, index + 2))
                else:
                    fail(f'unsupported setup helper {tool_name}; skipped')
                continue

        # Plain shell command: {app}\Folder\, /C , COMMANDS, {cmd}
        if index >= 1 and low.strip() == '/c' and index + 2 < len(literals) \
                and literals[index + 2].strip().lower() == '{cmd}':
            if INSTALLER_EXEC.match(literals[index + 1].strip()):
                continue
            workdir = _workdir(literals[index - 1])
            if workdir is None:
                continue
            parts = _safe_shell(literals[index + 1], warnings, 'setup shell command')
            if parts:
                actions.append(PlanAction('shell', f'run {parts[0].split()[0].lower()}',
                                          workdir=workdir, command=' && '.join(parts)))
                seen_openers.update((index, index + 2))
            continue

    # Drop duplicate action entries that can appear if the same literal window
    # was visited through another opener.
    cleaned = []
    seen = set()
    for action in actions:
        key = dataclasses.astuple(action)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(action)
    return SetupPlan(cleaned, temp_bases, warnings, [], setup_name)


def parse_setup(setup_path):
    setup_path = Path(setup_path)
    try:
        header = read_setup_header(setup_path)
        literals = installer_literals(header)
    except (OSError, ValueError, lzma.LZMAError) as exc:
        return SetupPlan([], [], [f'could not read setup install script: {exc}'], [],
                         setup_path.name)
    if not literals:
        return SetupPlan([], [], ['setup.exe has no readable compiled install script'], [],
                         setup_path.name)
    return parse_literals(literals, setup_path.name)


def parse_repack(source):
    source = Path(source)
    setup = source / 'setup.exe'
    if not setup.is_file():
        return SetupPlan([], [], ['setup.exe not found'], [], 'setup.exe')
    return parse_setup(setup)
