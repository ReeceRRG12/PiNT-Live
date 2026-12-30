"""Intel-only preparation. Inspect the actual unmodified wheel members before use."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import sysconfig
import zipfile

from fixed_gate import HOME, NATIVE, digest, raw_hashes, require
from intel_metadata import _wheel
from trial_cargo import prepare, capture
from trial_inputs import canonical, install_and_capture, pins, pip

HERE = Path(__file__).resolve().parent
REFERENCE = json.loads((HERE / "intel_inputs.json").read_bytes())


def measure(path, name):
    files, _, _, _, sha, sbom = _wheel(path)
    member = NATIVE[name]
    require(files[member][0] == sha, "Unexpected wheel path")
    with zipfile.ZipFile(path) as archive:
        raw = archive.read(member)
    count = raw.count(os.fsencode(HOME))
    require(count > 0 and digest(raw) == sha, "Cargo root missing in native member")
    return dict(sha256=sha, file=member, size=len(raw), cargo_occurrences=count,
                record_verified=True, sbom=sbom[0] if sbom else None)


def backends(base):
    expected = dict(REFERENCE["backend"])
    expected["pint-live"] = json.loads((HERE / "fixed_app_backend.json").read_bytes())
    rows = {}
    for meta in expected.values():
        require(canonical(meta["inputs"]) == meta["digest"], "Invalid backend reference")
        for row in meta["inputs"]:
            require(rows.setdefault(row["name"], row) == row, "Conflicting backend wheels")
    lock = base / "build-pins.txt"
    directory = base / "backend-wheels"
    directory.mkdir()
    pins(lock, rows.values())
    pip("download", "--only-binary=:all:", "--no-deps", "--require-hashes",
        "--dest", directory, "-r", lock)
    require({p.name for p in directory.iterdir()} == {v["file"] for v in rows.values()},
            "Unexpected backend files")
    for row in rows.values():
        require(digest((directory / row["file"]).read_bytes()) == row["sha256"], "Backend drift")
    os.environ["TRIAL_BACKEND_WHEELS"] = str(directory)
    return expected


def installed(receipt, initial=False):
    site = Path(sysconfig.get_path("platlib")).resolve(strict=True)
    require(site.is_relative_to(Path(sys.prefix).resolve()), "Unexpected installation")
    for name, member in NATIVE.items():
        path = site / member
        require(path.resolve(strict=True) == path and path.is_file(), "Unexpected extension origin")
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        row = receipt["fixed"]["extensions"][name]
        if initial:
            row["installed_sha256"] = sha
        require(row["installed_sha256"] == sha == row["sha256"], "Changed installed extension")
    return raw_hashes(receipt)


def provision(receipt, root, base):
    require(receipt["interpreter"] == REFERENCE["interpreter"], "Runtime drift")
    require(not any(os.environ.get(k) for k in ("CARGO_TARGET_DIR", "RUSTC_WRAPPER",
            "RUSTC_WORKSPACE_WRAPPER", "TRIAL_BACKEND_WHEELS")), "Inherited build overrides")
    require(HOME.parent.parent.resolve(strict=True) == HOME.parent.parent, "Aliased parent")
    HOME.parent.mkdir(mode=0o700, exist_ok=False)
    previous = os.environ.get("CARGO_HOME")
    try:
        os.environ["CARGO_HOME"] = str(HOME)
        # prepare creates an empty directory exclusively, checks it, then adds the observer.
        prepare(HOME.parent)
        require(HOME.resolve(strict=True) == HOME and {p.name for p in HOME.iterdir()} == {"pint-rustc"},
                "Cargo home is not fresh")
        fixed = receipt["fixed"] = dict(
            empty_at_creation=True, home_sha256=digest(os.fsencode(os.environ["CARGO_HOME"])),
            resolved_sha256=digest(os.fsencode(HOME.resolve(strict=True))),
            checkout_sha256=digest(os.fsencode(root.resolve())),
            runtime_root_sha256=digest(os.fsencode(Path(sys.prefix).resolve())), extensions={})
        expected = backends(base)
        dep = receipt["dependencies"] = install_and_capture(fixed)
        rust = receipt["rust"] = capture(HOME.parent)
        require(rust["status"] == "observed" and canonical(rust) == REFERENCE["cargo"],
                "Unexpected lockfile or Cargo input observations")
        require(dep["isolated"] == expected and
                [s for s in dep["inputs"] if s["kind"] == "sdist"] == REFERENCE["sources"],
                "Build inputs changed")
        installed(receipt, initial=True)
    finally:
        os.environ.pop("TRIAL_BACKEND_WHEELS", None)
        os.environ.pop("RUSTC_WRAPPER", None)
        if previous is None:
            os.environ.pop("CARGO_HOME", None)
        else:
            os.environ["CARGO_HOME"] = previous
        # Only our exclusively created private directory on this ephemeral runner.
        shutil.rmtree(HOME.parent)
