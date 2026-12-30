"""Read-only linkage between the Intel app inventory, resource seals and code pages.

The build's strict codesign check remains independent of this static receipt.
"""
from pathlib import Path
import base64
import hashlib
import re
import plistlib
import struct

EXE = "Contents/MacOS/PiNT Live"
RES = "Contents/_CodeSignature/CodeResources"
LABELS = {
    "base_library": "Contents/Resources/base_library.zip",
    "rust_sbom": "Contents/Resources/cryptography-51.0.1.dist-info/sboms/cryptography-rust.cyclonedx.json",
}
for dist in """bcrypt-5.1.0 cffi-2.1.1 cryptography-51.0.1 markdown_it_py-4.4.0 mdurl-0.1.2
netmiko-4.8.0 ntc_templates-9.4.1 paramiko-3.5.1 pycparser-3.12 pygments-2.21.1
pynacl-1.6.2 pyserial-3.5 pyyaml-6.0.5 rich-15.0.0 scp-0.16.2 textfsm-2.1.2""".split():
    LABELS["record_" + dist.split("-")[0]] = "Contents/Resources/" + dist + ".dist-info/RECORD"


def check(ok):
    if not ok:
        raise ValueError("Unsupported evidence layout")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return sha(plistlib.dumps(data, fmt=plistlib.FMT_BINARY, sort_keys=True))


def resources(raw, read, gaps):
    doc = plistlib.loads(raw)
    tables = {k: doc.get(k, {}) for k in ("files", "files2")}
    check(all(isinstance(t, dict) and len(t) <= 12000 for t in tables.values()))
    tracked = {path.removeprefix("Contents/") for path in LABELS.values()}
    rest = {k: v for k, v in doc.items() if k not in tables}
    rules = canonical({k: doc[k] for k in ("rules", "rules2") if k in doc})
    for key, table in tables.items():
        rest[key] = {k: v for k, v in table.items() if k not in tracked}
    entries = {}
    known = {}
    for label, path in LABELS.items():
        member = read(path)
        row = {"sha256": sha(member)}
        for key, table in tables.items():
            item = table.get(path.removeprefix("Contents/"))
            row[key] = None
            if item is None:
                continue
            values = item if isinstance(item, dict) else {"hash": item}
            # Read the legacy seal only to cross-check its existing digest.
            h1 = hashlib.sha1(member, usedforsecurity=False).digest()
            h2 = hashlib.sha256(member).digest()
            one = values["hash"] == h1 if "hash" in values else None
            two = values["hash2"] == h2 if "hash2" in values else None
            if False in (one, two) or True not in (one, two):
                gaps.append("seal:" + label + ":" + key)
            for algo, value, matched in (("sha1", h1, one), ("sha256", h2, two)):
                if matched:
                    known.setdefault(base64.b64encode(value), set()).add((label, algo))
            row[key] = dict(entry_sha256=canonical(item), sha1_matches=one, sha256_matches=two)
        if not row["files2"] or row["files2"]["sha256_matches"] is not True:
            gaps.append("no-sha256-seal:" + label)
        entries[label] = row
    # Independently compare the original XML outside verified resource hash
    # text. Preserve wrapping, indentation and any unidentified values.
    seen = {}

    def mark(match):
        token = b"".join(match[1].split())
        options = known.get(token, set())
        if len(options) != 1:
            return match[0]
        label, algo = next(iter(options))
        name = label + ":" + algo
        seen[name] = seen.get(name, 0) + 1
        shape = re.sub(rb"[^\s]", b"*", match[1])
        return b"<data>\0" + name.encode() + b"\0" + shape + b"</data>"

    masked = re.sub(rb"<data>([a-zA-Z0-9+/=\s]+)</data>", mark, raw)
    return dict(entries=entries, other_sha256=canonical(rest), rules_sha256=rules,
                xml_other_sha256=sha(masked) if seen else None, masked_counts=seen,
                counts={k: len(v) for k, v in tables.items()})


def directory(cd, prefix, seals, gaps):
    check(len(cd) >= 44)
    _, _, version, _, offset, _, special, count, limit, width, algo, _, exponent = struct.unpack_from(
        ">9I4B", cd)
    if version >= 0x20100:
        check(len(cd) >= 48 and struct.unpack_from(">I", cd, 44)[0] == 0)  # no scattered pages
    check(3 <= special <= 64 and 0 < count <= 32768 and 0 < limit <= len(prefix))
    check((algo, width) in {(1, 20), (2, 32), (3, 20), (4, 48)})
    check(44 <= offset - special * width and offset + count * width <= len(cd))
    check(exponent == 0 or 10 <= exponent <= 20)
    stride = (1 << exponent) if exponent else limit
    check(count == (limit + stride - 1) // stride)
    algorithm = {1: "sha1", 2: "sha256", 3: "sha256", 4: "sha384"}[algo]

    def hashed(value):
        return hashlib.new(algorithm, value, usedforsecurity=False).digest()[:width]

    start = offset - 3 * width  # CSSLOT_RESOURCEDIR
    slot = cd[start:start + width]
    pages = cd[offset:offset + count * width]
    measured = b"".join(hashed(prefix[i:min(i + stride, limit)]) for i in range(0, limit, stride))
    if slot != hashed(seals):
        gaps.append("resource-slot-mismatch")
    if measured != pages:
        gaps.append("code-page-mismatch")
    return dict(cdhash=hashed(cd)[:20].hex(), hash_type=algo, page_count=count, page_size=stride,
                code_limit=limit, prefix_sha256=sha(prefix[:limit]), pages_sha256=sha(pages),
                pages_match=measured == pages, resources_match=slot == hashed(seals),
                slot_hex=slot.hex(), other_sha256=sha(cd[:start] + cd[start + width:])), (start, start + width)


def signature(exe, seals, gaps):
    magic, cpu, _, kind, count, size, _, _ = struct.unpack_from("<8I", exe)
    check((magic, cpu, kind) == (0xfeedfacf, 0x01000007, 2))
    check(1 <= count <= 512 and 32 + size <= len(exe))
    pos, found = 32, []
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", exe, pos)
        check(8 <= length <= 32 + size - pos)
        if cmd == 0x1d:
            check(length == 16)
            found.append(struct.unpack_from("<II", exe, pos + 8))
        pos += length
    check(pos == 32 + size and len(found) == 1)
    base, extent = found[0]
    check(pos <= base and extent <= 4 * 1024**2 and base + extent <= len(exe))
    raw = exe[base:base + extent]
    tag, length, count = struct.unpack_from(">3I", raw)
    check(tag == 0xfade0cc0 and 0 < count <= 64 and 12 + count * 8 <= length <= extent)
    blobs, directories, omit, bounds = {}, {}, [], []
    for i in range(count):
        slot, at = struct.unpack_from(">II", raw, 12 + 8 * i)
        kind, size = struct.unpack_from(">II", raw, at)
        key = str(slot)
        check(key not in blobs and 12 + count * 8 <= at and 8 <= size <= length - at)
        check(all(at + size <= a or at >= b for a, b in bounds))
        bounds.append((at, at + size))
        blob = raw[at:at + size]
        blobs[key] = sha(blob)
        if kind == 0xfade0c02:
            check(slot == 0 or 0x1000 <= slot <= 0x1005)
            directories[key], (a, b) = directory(blob, exe[:base], seals, gaps)
            omit.append((at + a, at + b))
    check("0" in directories)
    # Compare all other signature bytes including blob index, padding and any extra blobs.
    other = hashlib.sha256()
    cursor = 0
    for a, b in sorted(omit):
        other.update(raw[cursor:a])
        cursor = b
    other.update(raw[cursor:])
    return dict(sha256=sha(raw), outside_sha256=sha(exe[:base] + exe[base + extent:]),
                blobs=blobs, directories=directories, other_sha256=other.hexdigest())


def collect(app: Path, files: dict[str, str]) -> dict:
    gaps = []
    result = dict(gaps=gaps)

    def read(name):
        path = app / name
        check(path.is_file() and not path.is_symlink() and path.resolve(strict=True).is_relative_to(app))
        check(0 < path.stat().st_size <= (96 if name == EXE else 16) * 1024**2)
        data = path.read_bytes()
        check(sha(data) == files[name])
        return data

    try:
        app = app.resolve(strict=True)
        seals, exe = read(RES), read(EXE)
        result.update(resources_sha256=sha(seals), executable_sha256=sha(exe))
        for key, inspect, args in (("resources", resources, (seals, read)), ("signature", signature, (exe, seals))):
            try:
                result[key] = inspect(*args, gaps)
            except Exception:
                # Unexpected plist or binary layouts must not expose exception payloads or file names.
                gaps.append(key + "-unavailable")
    except (OSError, KeyError, ValueError, RuntimeError):
        gaps.append("inventory-unavailable")
    result["complete"] = not gaps
    return result
