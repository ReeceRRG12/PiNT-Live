"""Intel-only trial. Separate rustc invocations, cached crates and source lockfiles."""

import hashlib
import os
from pathlib import Path
import platform
import re
import shlex
import sys
import tarfile
import tomllib


SOURCES = {
    "bcrypt": ("bcrypt-5.1.0.tar.gz", "2af663381d5f8846b05b05b375ec6f86f6d483990f4b902e95cf287ed86a8e77"),
    "cryptography": ("cryptography-51.0.1.tar.gz", "1f763c5bcb70bd3edcf94ba085ea576de3e1f8ca77703b7c06838a67762d7483"),
}
NAME = r"[A-Za-z0-9_-]{1,100}"
VERSION = r"\d{1,10}\.\d{1,10}\.\d{1,10}(?:-[A-Za-z0-9.-]{1,100})?(?:\+[A-Za-z0-9.-]{1,100})?"


def _intel():
    return sys.platform == "darwin" and platform.machine() == "x86_64"


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _record(home, build):
    """Record package identity only. Do not persist arguments, paths or environment."""
    name = os.environ.get("CARGO_PKG_NAME", "")
    version = os.environ.get("CARGO_PKG_VERSION", "")
    if not (re.fullmatch(NAME, name) and re.fullmatch(VERSION, version)):
        raise ValueError("Missing or unsupported Cargo package identity")
    source = Path(os.environ["CARGO_MANIFEST_DIR"]).resolve()
    registry = source.is_relative_to(home / "registry" / "src") and source.name == f"{name}-{version}"
    line = f"{build} {int(registry)} {name}@{version}\n".encode("ascii")
    with (home / "pint-rustc.log").open("ab", buffering=0) as stream:
        if os.fstat(stream.fileno()).st_size > 1024**2 or stream.write(line) != len(line):
            raise ValueError("Unexpected Cargo observer log size")


def prepare(root: Path):
    """Use only the caller's fresh, isolated Cargo home for this pass."""
    if not _intel():
        return
    home = Path(os.environ["CARGO_HOME"]).resolve()
    if home != (root / "cargo").resolve():
        raise RuntimeError("Expected the pass-specific Cargo home")
    home.mkdir(parents=True, exist_ok=True)
    if any(home.iterdir()) or os.environ.get("RUSTC_WRAPPER"):
        raise RuntimeError("Expected a fresh Cargo home and no compiler wrapper")
    # A short shebang avoids the macOS interpreter path length limit.
    command = shlex.join([sys.executable, "-BIS", str(Path(__file__).resolve()), "--observe", str(home)])
    wrapper = home / "pint-rustc"
    with os.fdopen(os.open(wrapper, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w") as stream:
        stream.write('#!/bin/sh\nexec ' + command + ' "$@"\n')
    os.environ["RUSTC_WRAPPER"] = str(wrapper)


def _locks(path, expected):
    """Read lock bytes directly without extracting any sdist files."""
    if not path.is_file():
        return None, [], {}
    if path.is_symlink() or path.stat().st_size > 64 * 1024**2 or _digest(path) != expected:
        raise ValueError("Cargo source archive mismatch")
    digests, checksums = [], {}
    with tarfile.open(path, "r|gz") as archive:
        for n, member in enumerate(archive):
            if n >= 20000 or member.offset_data + member.size > 256 * 1024**2:
                raise ValueError("Unexpected source archive contents")
            if not member.isfile() or Path(member.name).name != "Cargo.lock":
                continue
            if len(digests) >= 16 or member.size > 2 * 1024**2:
                raise ValueError("Unexpected Cargo.lock size or count")
            raw = archive.extractfile(member).read()
            digests.append(hashlib.sha256(raw).hexdigest())
            for item in tomllib.loads(raw.decode("utf-8")).get("package", []):
                if not item.get("source", "").startswith("registry+") or not item.get("checksum"):
                    continue
                key = f"{item['name']}@{item['version']}"
                if checksums.setdefault(key, item["checksum"]) != item["checksum"]:
                    raise ValueError("Conflicting Cargo.lock checksums")
    return expected, sorted(digests), checksums


def _archives(home):
    rows = {}
    total = 0
    cache = home / "registry" / "cache"
    for path in cache.glob("*/*.crate"):
        m = re.fullmatch(f"({NAME})-({VERSION})[.]crate", path.name)
        if not m or not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Unexpected registry archive")
        key = "@".join(m.groups())
        size = path.stat().st_size
        total += size
        if key in rows or len(rows) >= 2048 or total > 1024**3:
            raise ValueError("Duplicate or oversized Cargo cache")
        rows[key] = dict(sha256=_digest(path), size=size, rustc_for=[], lock_matches=[])
    return dict(sorted(rows.items()))


def capture(root: Path):
    """A matching package identity does not establish final linkage."""
    if not _intel():
        return {"status": "not-applicable"}
    home = Path(os.environ["CARGO_HOME"]).resolve()
    if home != (root / "cargo").resolve():
        raise RuntimeError("Cargo home changed during build")
    if os.environ.get("RUSTC_WRAPPER") == str(home / "pint-rustc"):
        del os.environ["RUSTC_WRAPPER"]
    observed = {name: {"0": set(), "1": set()} for name in SOURCES}
    log = home / "pint-rustc.log"
    if log.exists():
        if log.is_symlink() or log.stat().st_size > 2 * 1024**2:
            raise ValueError("Unexpected Cargo observation file")
        for line in log.read_text(encoding="ascii").splitlines():
            build, registry, key = line.split()
            if not re.fullmatch(f"{NAME}@{VERSION}", key):
                raise ValueError("Invalid Cargo identity")
            observed[build][registry].add(key)
    archives = _archives(home)
    targets = {}
    status = "observed"
    for build, (file, expected) in SOURCES.items():
        source, locks, checksums = _locks(home / "pint-sdists" / file, expected)
        registry = observed[build]["1"]
        for key, row in archives.items():
            if key in registry:
                row["rustc_for"].append(build)
            if key in checksums:
                if row["sha256"] != checksums[key]:
                    raise ValueError("Crate archive differs from the source lockfile")
                row["lock_matches"].append(build)
        missing = sorted(registry - archives.keys())
        unlocked = sorted(registry - checksums.keys())
        if not registry or not locks or missing or unlocked:
            status = "partial"
        targets[build] = dict(source_sha256=source, lock_sha256=locks,
                              registry_observed=len(registry), missing_archive=missing,
                              without_lock_match=unlocked, non_registry=sorted(observed[build]["0"]))
    if not any(x["1"] for x in observed.values()):
        status = "unobserved"
    return dict(status=status, archives=archives, targets=targets)


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "--observe":
        raise SystemExit("This helper is only for the trial Cargo wrapper")
    target = os.environ.get("PINT_RUST_TARGET")
    # Cargo also probes rustc with --crate-name ___ --print=... before compiling.
    if (target in SOURCES and "--crate-name" in sys.argv[4:] and os.environ.get("CARGO_PKG_NAME")
            and not any(arg.startswith("--print") for arg in sys.argv[4:])):
        _record(Path(sys.argv[2]), target)
    os.execvp(sys.argv[3], sys.argv[3:])
