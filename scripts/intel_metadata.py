"""Compare Intel source-built wheels without retaining raw row or SBOM values."""

import base64
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile


# Limit public field paths to a fixed vocabulary, including on unexpected input.
_FIELDS = set("""
bomFormat specVersion serialNumber version metadata timestamp tools authors component
components dependencies ref dependsOn provides bom-ref name group type purl
licenses license id expression hashes alg content properties value description
scope supplier externalReferences url copyright evidence services
""".split())


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _changes(a, b, counts, path="$"):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a.keys() | b.keys():
            child = path + "." + (k if k in _FIELDS else "other")
            if k in a and k in b:
                _changes(a[k], b[k], counts, child)
            else:
                counts[child] += 1
    elif isinstance(a, list) and isinstance(b, list):
        counts[path + "[]"] += abs(len(a) - len(b))
        for x, y in zip(a, b):
            _changes(x, y, counts, path + "[]")
    elif type(a) is not type(b) or a != b:
        counts[path] += 1


def _objects(value):
    if isinstance(value, list):
        for item in value:
            yield from _objects(item)
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _objects(item)


def _summary(raw, native):
    data = json.loads(raw)
    if data.get("bomFormat") != "CycloneDX":
        raise ValueError("Unexpected SBOM format")
    sections = {}
    for key in ("components", "dependencies"):
        items = data.get(key, [])
        sections[key] = dict(count=len(items), sha256=_hash(_canonical(items)))
    objects = list(_objects(data))
    present = any(
        str(row.get("alg", "")).upper().replace("-", "") == "SHA256"
        and str(row.get("content", "")).lower() == native
        for obj in objects for row in obj.get("hashes", [])
    )
    # Normalise only unambiguous identifiers. Keep dependency edges intact,
    # including references that do not resolve to a known component.
    refs = {}
    duplicates = set()
    for obj in objects:
        if "bom-ref" in obj and "name" in obj:
            identity = [obj.get(k) for k in ("type", "group", "name", "version", "purl")]
            ref = obj["bom-ref"]
            if ref in refs:
                duplicates.add(ref)
            refs[ref] = _hash(_canonical(identity))
    unique = Counter(refs.values())
    refs = {k: ["mapped", v] for k, v in refs.items() if unique[v] == 1 and k not in duplicates}
    normal = json.loads(raw)
    if "serialNumber" in normal:
        normal["serialNumber"] = None
    if "timestamp" in normal.get("metadata", {}):
        normal["metadata"]["timestamp"] = None
    for obj in _objects(normal):
        if "bom-ref" in obj and obj["bom-ref"] in refs:
            obj["bom-ref"] = refs[obj["bom-ref"]]
    for edge in normal.get("dependencies", []):
        if "ref" in edge:
            edge["ref"] = refs.get(edge["ref"], edge["ref"])
        for key in ("dependsOn", "provides"):
            if key in edge:
                edge[key] = [refs.get(item, item) for item in edge[key]]
    for key in sections:
        sections[key]["normalised_sha256"] = _hash(_canonical(normal.get(key, [])))
    digest = _hash(_canonical(normal))
    # A separate test allows collection order changes. It is deliberately
    # excluded from the stricter volatile-fields-only result.
    for edge in normal.get("dependencies", []):
        for key in ("dependsOn", "provides"):
            if key in edge:
                edge[key].sort(key=_canonical)
    for key in sections:
        if key in normal:
            normal[key].sort(key=_canonical)
    return dict(sha256=_hash(raw), normalised_sha256=digest, native_hash_present=present,
                sorted_sha256=_hash(_canonical(normal)), **sections), data


def _wheel(path):
    files, infos = {}, {}
    if path.stat().st_size > 64 * 1024**2:
        raise ValueError("Unexpected wheel size")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 2048 or sum(e.file_size for e in entries) > 128 * 1024**2:
            raise ValueError("Unexpected wheel contents")
        for e in entries:
            name = e.filename
            if e.is_dir() and re.fullmatch(r"(bcrypt|cryptography)(-\d[\d.]*\.dist-info)?/", name):
                if name in infos:
                    raise ValueError("Duplicate wheel directory")
                infos[name] = e
                continue
            if (not re.fullmatch(r"(bcrypt|cryptography)(-\d[\d.]*\.dist-info)?"
                                 r"(/[A-Za-z0-9_+-][A-Za-z0-9_.+-]*)+/?", name)
                    or name in infos or len(name) > 300):
                raise ValueError("Unexpected wheel path")
            infos[name] = e
            if not e.is_dir():
                files[name] = (_hash(archive.read(e)), e.file_size)
        record, = [n for n in files if n.endswith(".dist-info/RECORD")]
        native, = [n for n in files if n.endswith(".so")]
        rows = {}
        for name, checksum, size in csv.reader(io.StringIO(archive.read(record).decode("utf-8"))):
            if name in rows or name not in files:
                raise ValueError("Unexpected RECORD row")
            h, length = files[name]
            expected = "sha256=" + base64.urlsafe_b64encode(bytes.fromhex(h)).decode().rstrip("=")
            if (checksum, size) != (("", "") if name == record else (expected, str(length))):
                raise ValueError("Wheel member does not match RECORD")
            rows[name] = (checksum, size)
        if rows.keys() != files.keys():
            raise ValueError("Incomplete RECORD")
        sbom = None
        if native.startswith("cryptography/"):
            document, = [n for n in files if n.endswith(".cyclonedx.json")]
            if files[document][1] > 4 * 1024**2:
                raise ValueError("Unexpected CycloneDX size")
            sbom = _summary(archive.read(document), files[native][0])
        return files, infos, archive.comment, rows, files[native][0], sbom


def compare_wheels(left: Path, right: Path) -> dict:
    """Compare a matching pair. All two-element lists are in input order."""
    a, ia, ca, ra, na, sa = _wheel(left)
    b, ib, cb, rb, nb, sb = _wheel(right)
    common = ia.keys() & ib.keys()
    attrs = ("create_system", "create_version", "extract_version", "flag_bits", "compress_type",
             "internal_attr", "external_attr", "extra", "comment")
    changed = {k: sum(getattr(ia[n], k) != getattr(ib[n], k) for n in common) for k in attrs}
    packaging = dict(order_equal=list(ia) == list(ib), comment_equal=ca == cb,
                     timestamp_changes=sum(ia[n].date_time != ib[n].date_time for n in common),
                     compressed_size_changes=sum(ia[n].compress_size != ib[n].compress_size for n in common),
                     attribute_changes={k: v for k, v in changed.items() if v})
    record = dict(verified=True, hashes_match_native=True, order_equal=list(ra) == list(rb),
                  changed_rows=sorted(n for n in ra.keys() | rb.keys() if ra.get(n) != rb.get(n)))
    if (sa is None) != (sb is None):
        raise ValueError("Mismatched wheel pair")
    sbom = None
    if sa is not None:
        changes = Counter()
        _changes(sa[1], sb[1], changes)
        equal = sa[0]["normalised_sha256"] == sb[0]["normalised_sha256"]
        sbom = dict(documents=[sa[0], sb[0]], normalised_equal=equal,
                    volatile_only=equal and any(changes.values()),
                    order_insensitive_equal=sa[0]["sorted_sha256"] == sb[0]["sorted_sha256"],
                    native_hash_present=[sa[0]["native_hash_present"], sb[0]["native_hash_present"]],
                    field_changes={k: v for k, v in sorted(changes.items()) if v})
    return dict(wheel_sha256=[_hash(p.read_bytes()) for p in (left, right)],
                member_counts=[len(a), len(b)], zip=packaging, record=record,
                changed_payloads=sorted(n for n in a.keys() & b.keys() if a[n] != b[n]),
                left_only=sorted(a.keys() - b.keys()), right_only=sorted(b.keys() - a.keys()),
                native_sha256=[na, nb], sbom=sbom)
