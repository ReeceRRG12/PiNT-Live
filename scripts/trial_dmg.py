"""Trial only. Compare verified images of a disposable staging copy on hosted Intel macOS."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import zlib

APP = "PiNT Live.app"
MIB = 1024**2
LIMIT = 96 * MIB
CHUNK = 512 * 1024
MAX_RAW = 1024 * MIB
FIELDS = {
    "format": (0, 16), "data_extent": (16, 40), "resource_extent": (40, 56),
    "segments": (56, 64), "segment_id": (64, 80), "data_check": (80, 216),
    "plist_extent": (216, 232), "reserved": (232, 352), "master_check": (352, 488),
    "variant": (488, 492), "sectors": (492, 500), "tail": (500, 512),
}


def require(ok):
    if not ok:
        raise ValueError("Unexpected image or staging evidence")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def space(path):
    require(shutil.disk_usage(path).free > 2 * 1024**3)


def command(*args, timeout=150):
    for attempt in range(3):
        call = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              env={**os.environ, "TZ": "UTC"}, timeout=timeout)
        if call.returncode == 0:
            return
        if args[0] != "/usr/bin/hdiutil" or b"resource busy" not in call.stderr.lower() or attempt == 2:
            raise RuntimeError("Hosted image operation failed: " + Path(args[0]).name)
        time.sleep(attempt + 1)


def entries(root):
    require(root.resolve(strict=True) == root and root.is_dir())
    require({p.name for p in root.iterdir()} == {APP, "Applications"})
    require((root / APP).is_dir() and not (root / APP).is_symlink())
    require((root / "Applications").is_symlink() and os.readlink(root / "Applications") == "/Applications")
    items = [root]
    def fail(err):
        raise err
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        items.extend(Path(directory) / n for n in dirs + files)
        require(len(items) < 10000)
    return sorted(items)


def snapshot(root, inv):
    files, links, layout, modes, attrs, birthdays, changes = {}, {}, [], [], [], [], []
    mtimes = {k: [] for k in ("files", "links", "directories", "app_root", "stage_root", "shortcut")}
    total = 0
    for p in entries(root):
        name = p.relative_to(root).as_posix()
        relative = name[len(APP) + 1:]
        st = p.lstat()
        if stat.S_ISREG(st.st_mode):
            total += st.st_size
            require(st.st_size <= LIMIT and total <= 600 * MIB)
            group = "files"
            files[relative] = file_hash(p)
        elif stat.S_ISLNK(st.st_mode):
            group = "shortcut" if name == "Applications" else "links"
            if group == "links":
                links[relative] = os.readlink(p)
        else:
            require(stat.S_ISDIR(st.st_mode))
            group = "stage_root" if p == root else "app_root" if name == APP else "directories"
        mtimes[group].append(st.st_mtime_ns)
        layout.append((group, name))
        modes.append((st.st_mode, st.st_uid, st.st_gid, getattr(st, "st_flags", 0)))
        birthdays.append(getattr(st, "st_birthtime_ns", getattr(st, "st_birthtime", None)))
        changes.append(st.st_ctime_ns)
        if hasattr(os, "listxattr"):
            try:
                keys = os.listxattr(p, follow_symlinks=False)
                require(len(keys) <= 128)
                attrs.append([(k, sha(os.getxattr(p, k, follow_symlinks=False))) for k in sorted(keys)])
            except (NotImplementedError, OSError):
                attrs.append(None)
    require(files == {k: v for k, v in inv["files"].items() if "!/" not in k} and links == inv["links"])
    return dict(layout=fingerprint(layout), content=fingerprint([files, links]), modes=fingerprint(modes),
                mtime=mtimes, birth=fingerprint(birthdays), ctime=fingerprint(changes),
                xattrs=fingerprint(attrs) if len(attrs) == len(layout) and None not in attrs else None)


def fix_times(copy, epoch):
    paths = entries(copy)
    # Do not retime a file linked outside this private scratch tree.
    counts = Counter((s.st_dev, s.st_ino) for s in (p.lstat() for p in paths) if not stat.S_ISDIR(s.st_mode))
    target = epoch * 10**9
    for path in reversed(paths):
        st = path.lstat()
        require(stat.S_ISDIR(st.st_mode) or counts[st.st_dev, st.st_ino] == st.st_nlink)
        try:
            os.utime(path, ns=(st.st_atime_ns, target), follow_symlinks=False)
        except NotImplementedError:
            stamp = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%d%H%M.%S")
            command("/usr/bin/touch", "-h", "-m", "-t", stamp, str(path), timeout=10)
        require(path.lstat().st_mtime_ns == target)


def plist_parts(blob):
    obj = plistlib.loads(blob)
    resources = obj["resource-fork"]
    require(isinstance(resources, dict) and 0 < len(resources) < 128)
    def encode(value):
        return sha(plistlib.dumps(value, fmt=plistlib.FMT_BINARY, sort_keys=True))
    labels = ("blkx", "cSum", "nsiz", "plst", "size", "vers")
    result = {k: encode(resources[k]) for k in labels if k in resources}
    result["others"] = encode({k: v for k, v in resources.items() if k not in labels})
    result["top"] = encode({k: v for k, v in obj.items() if k != "resource-fork"})
    tables = resources["blkx"]
    require(0 < len(tables) <= 128)
    result["map_labels"] = encode([{k: v for k, v in row.items() if k != "Data"} for row in tables])
    starts, parts = [], []
    for row in tables:
        data = row["Data"]
        require(data[:4] == b"mish" and len(data) >= 204)
        first, count = struct.unpack_from(">QQ", data, 8)
        starts.append(first)
        parts.append(dict(first=first, count=count, header=sha(data[:64]),
                          check=sha(data[64:200]), runs=sha(data[200:])))
    return result, parts, starts


def container(path):
    require(path.is_file() and not path.is_symlink() and 512 < path.stat().st_size <= LIMIT)
    with path.open("rb") as f:
        f.seek(-512, os.SEEK_END)
        trailer = f.read(512)
        require(trailer[:4] == b"koly" and struct.unpack_from(">I", trailer, 8)[0] == 512)
        start, length = struct.unpack_from(">QQ", trailer, 216)
        sectors = struct.unpack_from(">Q", trailer, 492)[0]
        size = path.stat().st_size
        require(0 < length <= 4 * MIB and 0 < start < start + length <= size - 512)
        f.seek(0)
        before = hashlib.sha256()
        remaining = start
        while remaining:
            data = f.read(min(MIB, remaining))
            require(data)
            before.update(data)
            remaining -= len(data)
        blob = f.read(length)
        gap = f.read(size - 512 - start - length)
        require(f.read() == trailer)
    parts = {"before-plist": before.hexdigest(), "plist": sha(blob), "gap": sha(gap), "trailer": sha(trailer)}
    fields = {key: sha(trailer[i:j]) for key, (i, j) in FIELDS.items()}
    row = dict(sha256=file_hash(path), size=size, sectors=sectors, plist_start=start, plist_size=length,
               gap_size=len(gap), parts=parts, fields=fields)
    try:
        row["resources"], row["maps"], starts = plist_parts(blob)
    except (KeyError, TypeError, ValueError, OverflowError, plistlib.InvalidFileException):
        row["plist_unresolved"] = True
        starts = []
    return row, starts


def headers(f, size, starts):
    result = {}
    sectors = set(starts) | {0}
    for block in (512, 4096):
        f.seek(block)
        h = f.read(block)
        if h[:8] != b"EFI PART":
            continue
        length, check = struct.unpack_from("<II", h, 12)
        if not (92 <= length <= block and zlib.crc32(h[:16] + bytes(4) + h[20:length]) == check):
            continue
        at, n, width, checksum = struct.unpack_from("<QIII", h, 72)
        if not (0 < n <= 4096 and 128 <= width <= 1024 and at * block + n * width <= size):
            continue
        f.seek(at * block)
        table = f.read(n * width)
        if zlib.crc32(table) != checksum:
            continue
        rows = [table[i:i + width] for i in range(0, len(table), width) if any(table[i:i + 16])]
        require(len(rows) <= 128)
        result["gpt"] = dict(block=block, disk_id=sha(h[56:72]), header_check=sha(h[16:20]),
                             table_check=sha(h[88:92]), other=sha(h[:16] + h[20:56] + h[72:88] + h[92:]),
                             table=sha(table), ids=fingerprint([sha(r[16:32]) for r in rows]),
                             layout=fingerprint([sha(r[:16] + r[32:]) for r in rows]))
        for row in rows:
            sectors.add(struct.unpack_from("<Q", row, 32)[0] * block // 512)
        break
    volumes = []
    for sector in sorted(sectors):
        if sector * 512 + 2048 > size:
            continue
        f.seek(sector * 512)
        raw = f.read(2048)
        header = raw[1024:1536]
        if header[:4] in (b"H+\x00\x04", b"HX\x00\x05"):
            volumes.append(dict(sector=sector, kind="HFS+", created=sha(header[16:20]),
                                modified=sha(header[20:24]), backup_check=sha(header[24:32]),
                                finder_tail=sha(header[104:112]), other=sha(header[:16] + header[32:104] + header[112:])))
        elif raw[32:36] == b"NXSB":
            volumes.append(dict(sector=sector, kind="APFS", container_id=sha(raw[72:88]),
                                prefix=sha(raw[:72] + raw[88:])))
    result["volumes"] = volumes
    return result


def logical(path, starts, epoch):
    size = path.stat().st_size
    require(path.is_file() and not path.is_symlink() and 0 < size <= MAX_RAW)
    digest, chunks = hashlib.sha256(), []
    # Byte pattern occurrences only. Do not equate them with parsed catalogue dates.
    hfs = struct.pack(">I", epoch + 2082844800)
    apfs = struct.pack("<Q", epoch * 10**9)
    counts = [0, 0]
    with path.open("rb") as f:
        structure = headers(f, size, starts)
        f.seek(0)
        tail = b""
        for _ in range((size + CHUNK - 1) // CHUNK):
            block = f.read(CHUNK)
            require(block)
            digest.update(block)
            chunks.append(sha(block))
            counts[0] += (tail[-3:] + block).count(hfs)
            counts[1] += (tail + block).count(apfs)
            tail = block[-7:]
        require(f.tell() == size and not f.read(1))
    return dict(size=size, sha256=digest.hexdigest(), block_size=CHUNK, blocks=chunks,
                timestamp_patterns=counts, structure=structure)


def image(path, scratch, epoch):
    command("/usr/bin/hdiutil", "verify", str(path))
    result, starts = container(path)
    space(scratch)
    # Read a bounded raw export on the hosted runner, without attach or mount.
    try:
        require(0 < result["sectors"] * 512 <= MAX_RAW)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            output = Path(tmp) / "decoded"
            command("/usr/bin/hdiutil", "convert", str(path), "-format", "UDTO", "-o", str(output))
            raw, = Path(tmp).iterdir()
            result["logical"] = logical(raw, starts, epoch)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        result["logical_unavailable"] = type(exc).__name__
    require(file_hash(path) == result["sha256"])
    return result


def verify_tree(tree, inv):
    command("/usr/bin/codesign", "--verify", "--deep", "--strict", str(tree / APP), timeout=60)
    return snapshot(tree, inv)


def capture(root, ordinary, epoch):
    from fixed_gate import BRANCH, REPO
    require(os.environ.get("GITHUB_REF") == BRANCH and os.environ.get("GITHUB_REPOSITORY") == REPO
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("RUNNER_OS") == "macOS" and os.uname().machine == "x86_64")
    stage = root / "build/dmg-staging"
    original = root / "dist/release" / ordinary["file"]
    inv = ordinary["inventory"]
    space(root)
    source = verify_tree(stage, inv)
    with tempfile.TemporaryDirectory(prefix="image-trial-", dir=root / "build") as tmp:
        scratch = Path(tmp)
        require(scratch.resolve(strict=True) == scratch)
        result = dict(baseline=52842600073, epoch=epoch, original=source, images={})
        images = result["images"]
        images["ordinary"] = image(original, scratch, epoch)
        require(images["ordinary"]["sha256"] == ordinary["sha256"])
        clone = scratch / "dmg-staging"
        command("/usr/bin/ditto", str(stage), str(clone))
        require(clone.is_dir() and not clone.is_symlink())
        control = result["control"] = verify_tree(clone, inv)
        require(control["layout"] == source["layout"])
        for label in ("control", "fixed", "repeat"):
            space(scratch)
            if label == "fixed":
                fix_times(clone, epoch)
                result["fixed"] = verify_tree(clone, inv)
            prepared = result["control" if label == "control" else "fixed"]
            require(prepared["modes"] == control["modes"] and snapshot(clone, inv) == prepared)
            with tempfile.TemporaryDirectory(dir=scratch) as folder:
                target = Path(folder) / original.name
                command("/usr/bin/hdiutil", "create", "-volname", "PiNT Live", "-srcfolder",
                        str(clone), "-ov", "-format", "UDZO", str(target))
                images[label] = image(target, scratch, epoch)
                if label == "fixed":
                    again = image(target, scratch, epoch)
                    require(images[label]["sha256"] == again["sha256"])
                    result["fixed_export_repeat"] = again.get("logical", {}).get("sha256")
            require(verify_tree(clone, inv) == prepared)
        require(verify_tree(stage, inv) == source and file_hash(original) == ordinary["sha256"])
        result["verified"] = True
        return result
