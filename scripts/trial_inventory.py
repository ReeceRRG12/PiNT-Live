"""Static comparison of two freshly built PiNT Live packages on one native host.

Keep original byte digests. Additional part digests help localise differences.
Read the app used to stage a DMG, not a mounted copy. Never run package code.
"""

import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
import zipfile
import zlib

LIMIT = 96 * 1024**2
COOKIE = b'MEI\014\013\012\013\016'


def check(ok):
    if not ok:
        raise ValueError('Unexpected package layout')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def path_name(value):
    value = value.replace('\\', '/')
    check(value and len(value) < 1024 and not value.startswith('/') and ':' not in value
          and value.isprintable() and '..' not in PurePosixPath(value).parts)
    return value


def inflate(data):
    stream = zlib.decompressobj()
    block = stream.decompress(data, LIMIT + 1)
    check(len(block) <= LIMIT and stream.eof and not stream.unused_data)
    return block


def index_rows(table):
    """Read only a flat list of (text, (int, int, int)) PYZ index entries.

    Python 3.12 writes reference slots for flagged items, including containers.
    Accept only this exact schema. Never unmarshal modules or arbitrary objects.
    """
    stream = io.BytesIO(table)
    refs = []

    def take(n):
        check(0 <= n <= 1024)
        b = stream.read(n)
        check(len(b) == n)
        return b

    def number():
        return int.from_bytes(take(4), 'little')

    def field(kind):
        tag = take(1)[0]
        token = chr(tag & 127)
        if kind == 'list' and token == '[':
            result = number()
        elif kind == 'tuple' and token in ')(':
            result = take(1)[0] if token == ')' else number()
        elif kind == 'name' and token in 'zZaAu':
            result = take(take(1)[0] if token in 'zZ' else number()).decode('utf-8')
        elif kind == 'int' and token == 'i':
            result = number()
        elif kind in ('int', 'name') and token == 'r':
            slot = number()
            check(slot < len(refs) and type(refs[slot]) is (int if kind == 'int' else str))
            result = refs[slot]
        else:
            raise ValueError('Unsupported index field')
        if tag & 128:
            refs.append(result if kind in ('int', 'name') else None)
        return result

    count = field('list')
    check(0 < count < 5000)
    for _ in range(count):
        check(field('tuple') == 2)
        name = field('name')
        check(field('tuple') == 3)
        yield name, field('int'), field('int'), field('int')
    check(not stream.read(1))


class Reader:
    def __init__(self):
        self.rows = {}
        self.links = {}
        self.parts = {}
        self.details = {}
        self.counts = {}
        self.namespaces = []
        self.gaps = []
        self.total = 0

    def attempt(self, label, callback, *args):
        try:
            callback(*args)
        except (ValueError, OSError, struct.error, zlib.error, zipfile.BadZipFile,
                RuntimeError, EOFError, subprocess.SubprocessError) as exc:
            self.gaps.append(label + ' (' + type(exc).__name__ + ')')

    def add(self, name, data, kind):
        self.total += len(data)
        check(len(data) <= LIMIT and self.total <= 600 * 1024**2 and len(self.rows) < 12000)
        check(name not in self.rows and name not in self.links)
        self.rows[name] = sha(data)
        self.counts[kind] = self.counts.get(kind, 0) + 1
        if name.endswith('base_library.zip') and kind in ('bundle-file', 'bundled-file'):
            self.attempt('base_library.zip', self.base, name, data)
        elif kind == 'pyz':
            self.attempt('PYZ', self.pyz, name, data)

    def base(self, name, data):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            check(len(archive.infolist()) < 1000)
            order, times = [], []
            for item in archive.infolist():
                if item.is_dir():
                    continue
                check(item.file_size <= LIMIT)
                path = path_name(item.filename)
                order.append(path)
                times.append((path, item.date_time))
                self.add(name + '!/' + path, archive.read(item), 'base-library')
            self.parts['base/order'] = sha('\n'.join(order).encode())
            self.parts['base/timestamps'] = sha(repr(sorted(times)).encode())

    def pyz(self, name, data):
        check(data[:4] == b'PYZ\0')
        table, = struct.unpack_from('!I', data, 8)
        check(12 <= table < len(data) and len(data) - table <= 2**20)
        self.parts['pyz/index'] = sha(data[table:])
        self.parts['pyz/payload'] = sha(data[12:table])
        for path, kind, pos, size in index_rows(data[table:]):
            member = name + '!/' + path_name(path)
            check(12 <= pos <= pos + size <= table)
            if kind == 3 and size == 0:
                self.namespaces.append(member)
            else:
                check(kind in (0, 1, 2))
                self.add(member, inflate(data[pos:pos + size]), ('pyz-module', 'pyz-package', 'pyz-data')[kind])

    def frozen(self, name, data, windows=False):
        end = data.rfind(COOKIE)
        check(0 < end <= len(data) - 88)
        _, size, toc, length, py, _ = struct.unpack_from('!8sIIII64s', data, end)
        start = end + 88 - size
        cursor = start + toc
        check(start > 0 and py == 312 and cursor + length == end)
        self.parts['executable/prefix'] = sha(data[:start])
        self.parts['executable/trailer'] = sha(data[end + 88:])
        self.parts['carchive/full'] = sha(data[start:end + 88])
        self.parts['carchive/payload'] = sha(data[start:cursor])
        self.parts['carchive/index'] = sha(data[cursor:end])
        self.parts['carchive/cookie'] = sha(data[end:end + 88])
        if windows:
            self.attempt('PE header', self.pe, data[:start])
        kinds = {b'm': 'bootstrap-module', b's': 'bootstrap-script', b'z': 'pyz',
                 b'b': 'bundled-file', b'x': 'bundled-file'}
        order = []
        while cursor < end:
            length, pos, size, raw_size, compressed, kind = struct.unpack_from('!iIIIBc', data, cursor)
            check(18 < length <= 2048 and cursor + length <= end and pos + size <= toc
                  and compressed in (0, 1) and raw_size <= LIMIT and len(order) < 12000)
            key = data[cursor + 18:cursor + length].rstrip(b'\0').decode()
            cursor += length
            order.append(key)
            if kind == b'o':
                check(size == raw_size == 0)
                continue
            check(kind in kinds)
            payload = data[start + pos:start + pos + size]
            block = inflate(payload) if compressed else payload
            check(len(block) == raw_size)
            native = key.lower().endswith(('.dll', '.pyd', '.exe')) and block.startswith(b'MZ')
            self.add(name + '!/' + path_name(key), block, 'windows-binary' if native else kinds[kind])
        self.parts['carchive/order'] = sha('\n'.join(order).encode())

    def pe(self, prefix):
        pe, = struct.unpack_from('<I', prefix, 0x3c)
        optional = pe + 24
        check(prefix[:2] == b'MZ' and prefix[pe:pe + 6] == b'PE\0\0d\x86')
        check(struct.unpack_from('<H', prefix, optional)[0] == 0x20b)
        header, checksum = struct.unpack_from('<II', prefix, optional + 60)
        check(optional + 68 <= header <= len(prefix))
        self.details['pe_timestamp'] = struct.unpack_from('<I', prefix, pe + 8)[0]
        self.details['pe_checksum'] = checksum
        self.parts['pe/headers'] = sha(prefix[:header])
        self.parts['pe/headers-excluding-timestamp-and-checksum'] = sha(
            prefix[:pe + 8] + prefix[pe + 12:optional + 64] + prefix[optional + 68:header])
        self.parts['pe/after-headers-before-archive'] = sha(prefix[header:])

    def macho(self, name, data):
        # Native PyInstaller builds contain thin 64-bit Mach-O slices.
        check(data[:4] == b'\xcf\xfa\xed\xfe')
        count, length = struct.unpack_from('<II', data, 16)
        check(count <= 2048 and 32 + length <= len(data))
        pos = 32
        for _ in range(count):
            command, size = struct.unpack_from('<II', data, pos)
            check(8 <= size <= 32 + length - pos)
            if command == 0x1d:  # LC_CODE_SIGNATURE
                check(size >= 16)
                offset, span = struct.unpack_from('<II', data, pos + 8)
                check(32 + length <= offset <= offset + span <= len(data))
                self.parts['mach-signature/' + name] = sha(data[offset:offset + span])
                self.parts['mach-excluding-signature/' + name] = sha(data[:offset] + data[offset + span:])
                return
            pos += size
        self.gaps.append('No signature range for ' + name)

    def image(self, data):
        trailer = data[-512:]
        check(trailer[:4] == b'koly')
        pos, length = struct.unpack_from('>QQ', trailer, 216)
        check(0 < pos <= pos + length <= len(data) - 512)
        self.parts['dmg/before-plist'] = sha(data[:pos])
        self.parts['dmg/plist'] = sha(data[pos:pos + length])
        self.parts['dmg/trailer'] = sha(trailer)

    def signing(self, app):
        command = ['/usr/bin/codesign']
        subprocess.run(command + ['--verify', '--deep', '--strict', app], check=True,
                       capture_output=True, timeout=60)
        self.details['strict_verify'] = True
        info = subprocess.run(command + ['--display', '--verbose=4', app], check=True,
                              capture_output=True, text=True, timeout=30).stderr
        self.details['ad_hoc'] = 'Signature=adhoc' in info.splitlines()
        match = re.search(r'^CDHash=([0-9a-fA-F]{40,64})$', info, re.M)
        if match:
            self.details['cdhash'] = match[1]

    def mac(self, app):
        check(app.is_dir() and not app.is_symlink())
        self.attempt('codesign', self.signing, app)
        modes, mtimes = [], []
        for path in sorted(app.rglob('*')):
            name = path_name(path.relative_to(app).as_posix())
            st = path.lstat()
            modes.append((name, st.st_mode))
            mtimes.append((name, st.st_mtime_ns))
            if path.is_symlink():
                target = os.readlink(path)
                check(not target.startswith('/') and path.resolve(strict=True).is_relative_to(app.resolve()))
                self.links[name] = target
            elif not path.is_dir():
                check(path.is_file() and st.st_size <= LIMIT)
                data = path.read_bytes()
                native = data[:4] in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf')
                self.add(name, data, 'mach-o' if native else 'bundle-file')
                if native:
                    self.attempt('Mach-O ' + name, self.macho, name, data)
                if name == 'Contents/MacOS/PiNT Live':
                    self.attempt('CArchive', self.frozen, name, data)
        self.parts['app/modes'] = sha(repr(modes).encode())
        self.parts['app/mtimes'] = sha(repr(mtimes).encode())


def inventory(root: Path, package: Path) -> dict:
    """Inventory the exact installer and, on Mac, its pre-staging app."""
    check(package.is_file() and not package.is_symlink() and package.stat().st_size <= LIMIT)
    data = package.read_bytes()
    reader = Reader()
    if package.suffix.lower() == '.exe':
        reader.attempt('CArchive', reader.frozen, path_name(package.name), data, True)
    elif package.suffix.lower() == '.dmg':
        reader.attempt('DMG trailer', reader.image, data)
        reader.attempt('app bundle', reader.mac, root / 'dist' / 'PiNT Live.app')
    else:
        reader.gaps.append('Unsupported installer type')
    if reader.counts.get('pyz') != 1 or not all(reader.counts.get(k) for k in ('pyz-module', 'base-library')):
        reader.gaps.append('Incomplete nested inventory')
    return dict(sha256=sha(data), size=len(data), files=reader.rows, links=reader.links,
                namespaces=sorted(reader.namespaces), parts=reader.parts, details=reader.details,
                counts=reader.counts, complete=not reader.gaps, gaps=reader.gaps)
