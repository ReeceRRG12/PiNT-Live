"""Read the installed app without executing or rewriting its contents."""
import hashlib
import io
from pathlib import Path
import zipfile

LIBRARY = "Contents/Resources/base_library.zip"
RUST = "Contents/Resources/cryptography-51.0.1.dist-info/sboms/cryptography-rust.cyclonedx.json"
MAIN = "Contents/MacOS/PiNT Live"
SEAL = "Contents/_CodeSignature/CodeResources"
RECORDS = ("cffi-2.1.1", "cryptography-51.0.1", "markdown_it_py-4.4.0", "netmiko-4.8.0",
           "pygments-2.21.1", "pyserial-3.5", "textfsm-2.1.2")
FOCUS = (LIBRARY, RUST, MAIN, SEAL) + tuple(
    f"Contents/Resources/{n}.dist-info/RECORD" for n in RECORDS)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("Unverified library or staged app layout")


def library(raw, files):
    """Repeat the pinned ZIP writer with the observed order and then sorted order.

    Require exact reconstruction, including all headers, before attributing a
    whole-file difference to ordering. Never import or unmarshal the bytecode.
    """
    require(len(raw) <= 16 * 1024**2 and sha(raw) == files[LIBRARY])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        require(0 < len(infos) < 1000 and sum(i.file_size for i in infos) <= 16 * 1024**2)
        data = {}
        for i in infos:
            name = i.filename
            require(name.endswith(".pyc") and name not in data and 0 < len(name) < 1024)
            data[name] = z.read(i)
            require(sha(data[name]) == files[LIBRARY + "!/" + name])
        require(len(data) == sum(key.startswith(LIBRARY + "!/") for key in files))

    def rewrite(order):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in order:
                z.writestr(zipfile.ZipInfo(name), data[name])
        return buf.getvalue()

    names = sorted(data)
    rank = {name: i for i, name in enumerate(names)}
    return dict(sha256=sha(raw), size=len(raw), count=len(data),
                order_sha256=sha("\n".join(data).encode()), order=[rank[k] for k in data],
                exact_replay=rewrite(data) == raw, sorted_sha256=sha(rewrite(names)))


def capture(root: Path, label: str, inventory: dict):
    from fixed_gate import RUNTIME_SLOT
    import delta_records
    import delta_sbom
    import delta_signing

    files = inventory["files"]
    app = root / "dist/PiNT Live.app"
    staged = root / "build/dmg-staging/PiNT Live.app"
    matched = {}
    for key in FOCUS:
        for base in (app, staged):
            path = base / key
            require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 96 * 1024**2)
            with path.open("rb") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == files[key])
        matched[key] = files[key]
    result = dict(staged=matched, source_run=52827968891)
    checks = {
        "library": lambda: library((app / LIBRARY).read_bytes(), files),
        "records": lambda: delta_records.collect(app, label, runtime_slot=RUNTIME_SLOT),
        "sbom": lambda: delta_sbom.collect(app),
        "signing": lambda: delta_signing.collect(app, files),
    }
    for name, check in checks.items():
        try:
            result[name] = check()
        except (LookupError, ValueError, RuntimeError, OSError, TypeError, zipfile.BadZipFile) as exc:
            # Preserve all other measurements. Never claim coverage for a failed check.
            result[name] = {"unavailable": type(exc).__name__}
    return result
