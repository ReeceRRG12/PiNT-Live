"""Read bounded, thin x86_64 Mach-O bytes for the Intel reproducibility trial.

All masking is a diagnostic in memory. Original byte digests remain authoritative.
Offsets below are file offsets. Never print paths, symbols or instruction bytes.
"""

from hashlib import sha256
import struct

ROOTS = ('cargo', 'source', 'python', 'temp', 'workspace', 'openssl', 'backend')
SEGMENTS = {b'__TEXT', b'__DATA', b'__DATA_CONST', b'__LINKEDIT', b'__DWARF',
            b'__LLVM', b'__AUTH', b'__AUTH_CONST', b'__RODATA'}
SECTIONS = set(b"""__text __stubs __stub_helper __const __cstring __literal4 __literal8
__literal16 __unwind_info __eh_frame __gcc_except_tab __objc_methname __objc_classname
__objc_methtype __objc_imageinfo __objc_selrefs __got __la_symbol_ptr __nl_symbol_ptr
__mod_init_func __mod_term_func __cfstring __common __bss __data __thread_vars
__thread_data __thread_bss __thread_ptrs __thread_init __ustring __constdata __oslogstring
__debug_info __debug_line __debug_str __debug_abbrev __debug_ranges __debug_loc
__debug_frame __debug_pubnames __debug_pubtypes __apple_names __apple_types""".split())
LINK_DATA = {
    0x1d: 'signature', 0x1e: 'split_info', 0x26: 'function_starts',
    0x29: 'data_in_code', 0x2b: 'dylib_requirements', 0x2e: 'optimisation_hints',
    0x80000033: 'exports_trie', 0x80000034: 'chained_fixups',
}


def require(value):
    if not value:
        raise ValueError('Unexpected Intel binary format or trial input')


def digest(data):
    return sha256(data).hexdigest()


def different(a, b):
    """Count differing positions, including the extra tail of a longer value."""
    if a == b:
        return 0
    total = abs(len(a) - len(b))
    for start in range(0, min(len(a), len(b)), 4096):
        x, y = a[start:start + 4096], b[start:start + 4096]
        if x != y:
            total += sum(p != q for p, q in zip(x, y))
    return total


def parse(data):
    require(isinstance(data, bytes) and 32 <= len(data) <= 64 * 1024**2)
    magic, cpu, _, kind, count, span, _, _ = struct.unpack_from('<8I', data)
    require((magic, cpu) == (0xfeedfacf, 0x01000007) and kind in (6, 8))
    require(1 <= count <= 512 and 32 + span <= len(data))
    regions, sections, commands, volatile = {}, {}, {}, []
    uuid = None

    def region(name, offset, size):
        if size:
            require(name not in regions and offset + size <= len(data))
            regions[name] = (offset, size)

    region('header', 0, 32)
    region('load_commands', 32, span)
    cursor = 32
    total_span = 0
    for n in range(count):
        require(cursor + 8 <= 32 + span)
        cmd, length = struct.unpack_from('<II', data, cursor)
        require(8 <= length <= 32 + span - cursor and length % 8 == 0)
        commands[f'{n:03d}:0x{cmd:x}'] = digest(data[cursor:cursor + length])
        at = cursor
        cursor += length
        if cmd == 0x19:  # LC_SEGMENT_64
            require(length >= 72)
            name = data[at + 8:at + 24].split(b'\0')[0]
            segment = name.decode() if name in SEGMENTS else f'segment_{n}'
            offset, size, _, _, nsects = struct.unpack_from('<QQIII', data, at + 40)
            require(72 + nsects * 80 == length and len(sections) + nsects <= 512)
            region(segment, offset, size)
            for i in range(nsects):
                pos = at + 72 + 80 * i
                raw = data[pos:pos + 16].split(b'\0')[0]
                title = raw.decode() if raw in SECTIONS else f'section_{i}'
                key = segment + ',' + title
                require(key not in sections)
                width, start = struct.unpack_from('<QI', data, pos + 40)
                flags, = struct.unpack_from('<I', data, pos + 64)
                zero = (flags & 255) in (1, 12, 18)
                code = raw == b'__text' or bool(flags & 0x80000400)
                if not zero and width:
                    require(32 + span <= start and offset <= start <= start + width <= offset + size)
                    total_span += width
                sections[key] = (start, 0 if zero else width, code, width if zero else 0)
        elif cmd == 0x1b:  # LC_UUID
            require(length == 24 and uuid is None)
            uuid = data[at + 8:cursor].hex()
            volatile.append((at + 8, cursor, 'uuid'))
        elif cmd == 0x2:  # LC_SYMTAB
            require(length == 24)
            symbols, number, strings, size = struct.unpack_from('<4I', data, at + 8)
            region('symbols', symbols, number * 16)
            region('symbol_strings', strings, size)
        elif cmd == 0xb:  # LC_DYSYMTAB
            require(length == 80)
            for i, label in enumerate(('indirect_symbols', 'external_relocations', 'local_relocations')):
                offset, number = struct.unpack_from('<II', data, at + 56 + i * 8)
                region(label, offset, number * (4 if i == 0 else 8))
        elif cmd in (0x22, 0x80000022):
            require(length == 48)
            for i, label in enumerate(('rebase', 'bind', 'weak_bind', 'lazy_bind', 'export')):
                region(label, *struct.unpack_from('<II', data, at + 8 + i * 8))
        elif cmd in LINK_DATA:
            require(length == 16)
            offset, size = struct.unpack_from('<II', data, at + 8)
            region(LINK_DATA[cmd], offset, size)
            if cmd == 0x1d and size:
                volatile.append((offset, offset + size, 'signature'))
    require(cursor == 32 + span and '__TEXT,__text' in sections and sections['__TEXT,__text'][1] > 0)
    require(total_span <= len(data) and sum(size for _, size in regions.values()) <= 5 * len(data))
    ranges = sorted((start, start + size) for start, size, _, _ in sections.values() if size)
    require(all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:])))
    if '__LINKEDIT' in regions:
        offset, size = regions['__LINKEDIT']
        require(ranges[-1][1] <= offset)
        for start, end, label in volatile:
            if label == 'signature':
                require(offset <= start < end <= offset + size)
    else:
        require('signature' not in regions)
    return uuid, commands, sections, regions, volatile


def _inspect(data, roots):
    uuid, commands, sections, regions, volatile = parse(data)
    require(isinstance(roots, dict) and set(roots) <= set(ROOTS))
    require(all(isinstance(x, bytes) and x.startswith(b'/') and 4 <= len(x) <= 4096
                and b'\0' not in x for x in roots.values()))
    masked = bytearray(data)
    for start, end, _ in volatile:
        masked[start:end] = bytes(end - start)
    excluding_volatile = digest(masked)
    ranges = set(volatile)
    hits = {label: 0 for label in roots}
    # Prefer the longest overlapping prefix. A sentinel outside valid UTF-8
    # replaces each recognised root, preserving length and label, never its text.
    for name in sorted(roots, key=lambda k: (-len(roots[k]), k)):
        root = roots[name]
        pos = 0
        replacement = bytes([0xf8 + ROOTS.index(name)]) * len(root)
        while True:
            start = masked.find(root, pos)
            if start < 0:
                break
            pos = start + len(root)
            require(len(ranges) < 100000)
            hits[name] += 1
            ranges.add((start, pos, name))
            masked[start:pos] = replacement

    def record(offset, size):
        return dict(offset=offset, size=size, sha256=digest(data[offset:offset + size]),
                    normalised_sha256=digest(masked[offset:offset + size]))

    return dict(sha256=digest(data), size=len(data), uuid=uuid, commands=commands,
                roots=hits, excluding_volatile_sha256=excluding_volatile,
                normalised_sha256=digest(masked),
                sections={k: dict(**record(start, size), instructions=code, zerofill_bytes=zf)
                          for k, (start, size, code, zf) in sections.items()},
                regions={k: record(start, size) for k, (start, size) in regions.items()}), ranges, masked


def inspect_binary(data: bytes, roots: dict[str, bytes]) -> dict:
    return _inspect(data, roots)[0]


def compare_binaries(left: bytes, right: bytes, roots_left: dict[str, bytes],
                     roots_right: dict[str, bytes]) -> dict:
    """Offset attribution uses only equal-width, equally positioned ranges.

    Section comparisons use offsets relative to each section. Counts for regions
    can overlap those for sections, and must not be added to them.
    """
    a, ra, ma = _inspect(left, roots_left)
    b, rb, mb = _inspect(right, roots_right)
    common = sorted(ra & rb)
    by_cause = dict.fromkeys(['uuid', 'signature', *ROOTS], 0)
    changed = different(left, right)
    for start, end, label in common:
        by_cause[label] += different(left[start:end], right[start:end])
    by_cause['other'] = changed - sum(by_cause.values())
    require(by_cause['other'] >= 0)

    def payload(data, item):
        if item is None:
            return b''
        return data[item['offset']:item['offset'] + item['size']]

    changed_sections, changed_regions = {}, {}
    same_layout = True
    instructions = normalised_instructions = 0
    for group, result in (('sections', changed_sections), ('regions', changed_regions)):
        for name in sorted(a[group].keys() | b[group].keys()):
            x, y = a[group].get(name), b[group].get(name)
            if not x or not y or any(x.get(k) != y.get(k) for k in ('size', 'offset', 'zerofill_bytes')):
                same_layout = False
            if x == y:
                continue
            count = different(payload(left, x), payload(right, y))
            normalised = different(payload(ma, x), payload(mb, y))
            instruction = any(item and item.get('instructions') for item in (x, y))
            if instruction:
                instructions += count
                normalised_instructions += normalised
            result[name] = dict(changed_bytes=count, normalised_changed_bytes=normalised, normalised_equal=bool(
                x and y and x['normalised_sha256'] == y['normalised_sha256']))
    commands = sorted(k for k in a['commands'].keys() | b['commands'].keys()
                      if a['commands'].get(k) != b['commands'].get(k))
    text = changed_sections.get('__TEXT,__text', {}).get('changed_bytes', 0)
    return dict(equal=left == right, same_layout=same_layout, changed_bytes=changed,
                by_cause=by_cause, changed_sections=changed_sections, changed_regions=changed_regions,
                changed_commands=commands, text_equal=text == 0, text_changed_bytes=text,
                instructions_equal=instructions == 0, instructions_changed_bytes=instructions,
                normalised_instructions_changed_bytes=normalised_instructions,
                normalised_changed_bytes=different(ma, mb),
                excluding_volatile_equal=a['excluding_volatile_sha256'] == b['excluding_volatile_sha256'],
                normalised_equal=a['normalised_sha256'] == b['normalised_sha256'] and ra == rb)
