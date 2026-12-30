"""Read-only Intel trial. Compare exact installed and bundled RECORD bytes."""
import base64
import csv
import hashlib
from pathlib import Path
import sys
import sysconfig

LAUNCHERS = {
    "cffi": ("cffi-gen-src",),
    "markdown-it-py": ("markdown-it",),
    "netmiko": ("netmiko-bulk-encrypt", "netmiko-cfg", "netmiko-encrypt",
                "netmiko-grep", "netmiko-show"),
    "pygments": ("pygmentize",),
    "pyserial": ("pyserial-miniterm", "pyserial-ports"),
    "textfsm": ("textfsm",),
}
VERSIONS = {"cffi": "2.1.1", "markdown-it-py": "4.4.0", "netmiko": "4.8.0",
            "pygments": "2.21.1", "pyserial": "3.5", "textfsm": "2.1.2",
            "cryptography": "51.0.1"}
SBOM = "cryptography-rust.cyclonedx.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(digest):
    return b"sha256=" + base64.urlsafe_b64encode(bytes.fromhex(digest)).rstrip(b"=")


def read(root, relative, limit=2 * 1024**2):
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError("Unexpected evidence file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("Evidence file outside bounds")
    return data


def directory(name):
    return name.replace("-", "_") + "-" + VERSIONS[name] + ".dist-info"


def expected(name):
    if name == "cryptography":
        return {directory(name) + "/sboms/" + SBOM: SBOM}
    return {"../../../bin/" + command: command for command in LAUNCHERS[name]}


def variant(script, label):
    # Keep the exact executable basename, symlink spelling and shebang format.
    prefix = b"/pint-runtime/"
    marker = prefix + label.encode("ascii") + b"/python/bin/"
    if not script.startswith(b"#!") or script.count(marker) != 1 or marker not in script[:1024]:
        raise ValueError("No unambiguous runtime marker")
    offset = script.index(marker) + len(prefix)
    other = b"B" if label == "A" else b"A"
    return offset, sha(script[:offset] + other + script[offset + 1:])


def collect(app: Path, label: str, runtime_slot=None) -> dict:
    # Runner identity and the runtime directory are independent experimental variables.
    if runtime_slot is None:
        runtime_slot = label
    if label not in ("A", "B") or runtime_slot not in ("A", "B"):
        raise ValueError("Invalid trial label")
    site = Path(sysconfig.get_path("purelib"))
    commands = Path(sysconfig.get_path("scripts"))
    if not all(p.resolve().is_relative_to(Path(sys.prefix).resolve()) for p in (site, commands)):
        raise ValueError("Unexpected interpreter layout")
    records, gaps = {}, []
    for name in VERSIONS:
        filename = directory(name) + "/RECORD"
        packaged = "Contents/Resources/" + filename
        installed = read(site, filename)
        raw = read(app, packaged)
        if installed != raw:
            raise ValueError("Packaged and installed RECORD differ for " + name)
        lines = raw.splitlines(keepends=True)
        if len(lines) > 10000:
            raise ValueError("Excessive RECORD length")
        entries = {}
        records[name] = dict(file=packaged, sha256=sha(raw), installed_sha256=sha(installed),
                             size=len(raw), rows=len(lines), entries=entries, alternate_sha256=None)
        targets = expected(name)
        remaining = bytearray()
        predicted = bytearray()
        offset = 0
        try:
            for index, line in enumerate(lines, 1):
                start = offset
                offset += len(line)
                rel, token, length = next(csv.reader([line.decode("utf-8")], strict=True))
                if rel not in targets:
                    remaining.extend(line)
                    predicted.extend(line)
                    continue
                key = targets[rel]
                if key in entries:
                    raise ValueError("Duplicate row")
                if key == SBOM:
                    data = read(site, rel)
                    if data != read(app, "Contents/Resources/" + rel):
                        raise ValueError("Different packaged SBOM")
                else:
                    data = read(commands, key, 65536)
                digest = sha(data)
                field = encoded(digest)
                if token.encode() != field or length != str(len(data)) or line.count(field) != 1:
                    raise ValueError("Invalid file receipt")
                entry = entries[key] = dict(line=index, offset=start, line_size=len(line),
                                            line_sha256=sha(line), size=len(data), sha256=digest)
                if key != SBOM:
                    pos, alternate = variant(data, runtime_slot)
                    new_line = line.replace(field, encoded(alternate), 1)
                    entry.update(label_offset=pos, alternate_sha256=alternate,
                                 alternate_line_sha256=sha(new_line))
                    predicted.extend(new_line)
            if set(entries) != set(targets.values()):
                raise ValueError("Missing row")
            records[name].update(remaining_sha256=sha(remaining), remaining_size=len(remaining))
            if name in LAUNCHERS:
                records[name]["alternate_sha256"] = sha(predicted)
        except (csv.Error, UnicodeError, OSError, ValueError):
            gaps.append(name)
    return dict(label=label, runtime_slot=runtime_slot, records=records, gaps=gaps)


def valid_lines(name, row):
    for path, key in expected(name).items():
        item = row["entries"][key]
        raw = path.encode() + b"," + encoded(item["sha256"]) + b"," + str(item["size"]).encode()
        if not any(len(line) == item["line_size"] and sha(line) == item["line_sha256"]
                   for line in (raw + b"\r\n", raw + b"\n", raw)):
            return False
    return True


def compare(a, b):
    """Offline reciprocal check. An absent or unsupported row is never a match."""
    if (a["label"], b["label"]) != ("A", "B"):
        raise ValueError("Expected A and B")
    results = {}
    for name in VERSIONS:
        x, y = a["records"][name], b["records"][name]
        keys = set(expected(name).values())
        matched = all(name not in doc["gaps"] and set(row["entries"]) == keys and
                      valid_lines(name, row) and row["sha256"] == row["installed_sha256"] and
                      row["file"] == "Contents/Resources/" + directory(name) + "/RECORD" and
                      row["remaining_size"] + sum(v["line_size"] for v in row["entries"].values())
                      == row["size"] for doc, row in ((a, x), (b, y)))
        if matched:
            matched = (all(x[k] == y[k] for k in ("rows", "remaining_size", "remaining_sha256"))
                       and x["sha256"] != y["sha256"])
            for key in keys:
                u, v = x["entries"][key], y["entries"][key]
                matched &= (u["line"] == v["line"] and u["offset"] == v["offset"]
                            and u["sha256"] != v["sha256"] and u["line_sha256"] != v["line_sha256"])
                if key != SBOM:
                    matched &= all(u[k] == v[k] for k in ("label_offset", "size", "line_size"))
                    for first, second in ((u, v), (v, u)):
                        matched &= (first["alternate_sha256"] == second["sha256"] and
                                    first["alternate_line_sha256"] == second["line_sha256"])
            if name in LAUNCHERS:
                matched &= x["alternate_sha256"] == y["sha256"] and y["alternate_sha256"] == x["sha256"]
        results[name] = matched
    return results
