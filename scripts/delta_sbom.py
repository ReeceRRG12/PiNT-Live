"""Read wheel and packaged Rust SBOMs. Publish only fixed labels, counts and hashes."""

from collections import Counter
import hashlib
import json
from pathlib import Path

from intel_metadata import _canonical, _hash, _objects, _summary


# None denotes a list index and cannot be mistaken for a JSON property name.
_FIELDS = {
    ("serialNumber",): "serial",
    ("metadata", "timestamp"): "timestamp",
    ("metadata", "component", "bom-ref"): "root_id",
    ("components", None, "bom-ref"): "component_id",
    ("dependencies", None, "ref"): "dependency_ref",
    ("dependencies", None, "dependsOn", None): "depends_on",
    ("dependencies", None, "provides", None): "provides",
}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _strings(obj, path=()):
    """Yield all string tokens including keys, in document order."""
    if isinstance(obj, dict):
        for key, item in obj.items():
            yield None, key
            yield from _strings(item, path + (key,))
    elif isinstance(obj, list):
        for item in obj:
            yield from _strings(item, path + (None,))
    elif isinstance(obj, str):
        yield path, obj


def _references(doc):
    declared = []
    for obj in _objects(doc):
        if "bom-ref" in obj:
            identity = [obj.get(k) for k in ("type", "group", "name", "version", "purl")]
            declared.append((obj["bom-ref"], _hash(_canonical(identity)), bool(obj.get("name"))))
    ids = Counter(ref for ref, _, _ in declared)
    identities = Counter(identity for _, identity, _ in declared)
    return {ref: identity for ref, identity, named in declared
            if named and ids[ref] == identities[identity] == 1}


def _graph(doc, refs):
    # Unresolved targets retain their exact value in the digest.
    def target(ref):
        return ("mapped", refs[ref]) if ref in refs else ("unresolved", ref)

    edges = []
    for row in doc.get("dependencies", []):
        edges.append([target(row["ref"]), sorted(map(target, row.get("dependsOn", []))),
                      sorted(map(target, row.get("provides", [])))])
    return _hash(_canonical([sorted(refs.values()), sorted(edges)]))


def collect(app: Path) -> dict:
    path = app / "Contents/Resources/cryptography-51.0.1.dist-info/sboms/cryptography-rust.cyclonedx.json"
    if not path.resolve(strict=True).is_relative_to(app.resolve()) or not path.is_file() or path.stat().st_size > 4 * 1024**2:
        raise ValueError("Unexpected packaged SBOM")
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    doc = json.loads(text, object_pairs_hook=_unique)
    summary, _ = _summary(raw, None)
    del summary["native_hash_present"]  # An app binary can change after wheel installation.
    refs = _references(doc)
    groups = {key: dict(count=0, eligible=0, values_sha256=[]) for key in (*_FIELDS.values(), "other_id")}
    masks = {k: hashlib.sha256() for k in ("serial", "timestamp", "identifiers", "relationships")}
    tokens = {k: hashlib.sha256() for k in groups}
    start = cursor = count = 0
    for location, value in _strings(doc):
        at = text.index('"', cursor)
        decoded, cursor = json.decoder.scanstring(text, at + 1)
        if decoded != value:
            raise ValueError("Unexpected JSON token ordering")
        label = _FIELDS.get(location)
        if not label and location and location[-1] == "bom-ref":
            label = "other_id"
        if not label:
            continue
        count += 1
        if count > 4096:
            raise ValueError("Unexpected SBOM field count")
        group = groups[label]
        group["count"] += 1
        group["values_sha256"].append(_hash(value.encode()))
        tokens[label].update(text[at:cursor].encode())
        replacement = "" if label in ("serial", "timestamp") else refs.get(value)
        if replacement is None:
            continue
        group["eligible"] += 1
        # Preserve every byte outside the selected string tokens. Literal NUL
        # cannot occur in UTF-8 JSON, so marker frames cannot alias input text.
        stage = label if label in ("serial", "timestamp") else (
            "identifiers" if label.endswith("_id") else "relationships")
        replace = False
        for key, digest in masks.items():
            replace |= key == stage
            digest.update(text[start:at].encode())
            digest.update(b"\0" + label.encode() + b"\0" + replacement.encode() + b"\0"
                          if replace else text[at:cursor].encode())
        start = cursor
    if '"' in text[cursor:]:
        raise ValueError("Unconsumed JSON string")
    for digest in masks.values():
        digest.update(text[start:].encode())
    for key, group in groups.items():
        group["tokens_sha256"] = tokens[key].hexdigest()
        group["sha256"] = _hash(_canonical(group["values_sha256"]))
    cumulative = {k: digest.hexdigest() for k, digest in masks.items()}
    return dict(**summary, size=len(raw), groups=groups, masked_sha256=cumulative["relationships"],
                cumulative_sha256=cumulative,
                graph_sha256=_graph(doc, refs),
                unresolved=sum(g["count"] - g["eligible"] for g in groups.values()))


def generation(raw, source, epoch):
    """Read-only evidence for the generator's output, never a replacement BOM."""
    from datetime import datetime, timezone
    if not 0 < len(raw) <= 4 * 1024**2:
        raise ValueError("Unexpected SBOM length")
    doc = json.loads(raw, object_pairs_hook=_unique)
    if doc.get("bomFormat") != "CycloneDX" or doc.get("specVersion") != "1.5":
        raise ValueError("Unexpected SBOM format")
    timestamp = doc["metadata"]["timestamp"]
    emitted = datetime.fromisoformat(timestamp)
    if emitted.tzinfo is None:
        raise ValueError("Unqualified SBOM time")
    refs = _references(doc)
    declarations = [row["bom-ref"] for row in _objects(doc) if "bom-ref" in row]
    if len(declarations) != len(refs) or not all(isinstance(k, str) and k for k in declarations):
        raise ValueError("Ambiguous SBOM declarations")
    edges = doc["dependencies"]
    targets = [ref for edge in edges for ref in edge.get("dependsOn", [])]
    provided = [ref for edge in edges for ref in edge.get("provides", [])]
    origins = [edge["ref"] for edge in edges]
    if len(set(origins)) != len(origins) or not set(origins + targets + provided) <= refs.keys():
        raise ValueError("Duplicate or unresolved SBOM relationships")

    # The earlier comparison mask replaced an existing serial with null. Use the
    # same shape on a comparison-only copy when the producer omits the serial.
    # Preserve the actual field presence, timestamp and raw hash independently.
    comparison = dict(doc, serialNumber=None)
    masked, _ = _summary(_canonical(comparison), None)
    prefix = str(source) + "/"
    return dict(baseline=52838524337, sha256=_hash(raw), size=len(raw),
                epoch=epoch, timestamp_sha256=_hash(timestamp.encode()),
                epoch_matches=emitted == datetime.fromtimestamp(epoch, timezone.utc),
                serial_present="serialNumber" in doc,
                extraction_sha256=_hash(str(source).encode()),
                source_declarations=sum(prefix in k for k in declarations),
                source_origins=sum(prefix in k for k in origins),
                source_targets=sum(prefix in k for k in targets),
                declarations=len(refs), rows=len(origins), targets=len(targets),
                provided=len(provided), graph_sha256=_graph(doc, refs),
                comparison_sha256=masked["normalised_sha256"])


def read_wheel(path, source, epoch):
    import zipfile
    # fixed_build.measure already validated the bounded wheel and its RECORD.
    with zipfile.ZipFile(path) as z:
        member, = [i for i in z.infolist() if i.filename.endswith(".cyclonedx.json")]
        if member.file_size > 4 * 1024**2:
            raise ValueError("Oversized SBOM")
        return generation(z.read(member), source, epoch)
