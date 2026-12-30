"""Measure the pre-packaging Intel extensions. Only selected evidence leaves the runner."""
from contextlib import contextmanager
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile

import trial_cargo
from trial_inputs import canonical, digest, get_source, pins, pip, require, wheel_build
from trial_native import _toolchain
from intel_macho import inspect_binary, compare_binaries
from intel_metadata import compare_wheels

HERE = Path(__file__).resolve().parent
REFERENCE = json.loads((HERE / "intel_inputs.json").read_bytes())
# The first and second coordinates select the Cargo and source locations.
CASES = {"base": ("a", "a"), "repeat": ("a", "a"), "cargo": ("b", "a"),
         "source": ("a", "b"), "both": ("b", "b")}
PRODUCT = "95c6fdce1f33978936f5edecbb7ee6feb1b3867c"


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def check_context():
    env = os.environ
    require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_REF"] == "refs/heads/codex/live-native-evidence-213"
            and env["GITHUB_REPOSITORY"].lower() == "reecerrg12/pint-live", "Wrong trial")
    require(sys.platform == "darwin" and platform.machine() == "x86_64"
            and platform.python_version() == "3.12.16", "Wrong host")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
            == env["GITHUB_SHA"], "Wrong checkout")
    runtime = REFERENCE["interpreter"]
    require(digest(Path(sys.executable)) == runtime["executable_sha256"]
            and digest(Path(env["RUNNER_TEMP"]) / "pint-runtime/runtime.tar.gz") == runtime["sha256"],
            "Unexpected runtime bytes")
    require(not env.get("RUSTC_WRAPPER") and not env.get("RUSTC_WORKSPACE_WRAPPER"),
            "An existing compiler wrapper would affect comparison")


def prepare_inputs(stash):
    """Fetch the exact source and isolated backend wheel hashes from the previous trial."""
    cache = stash / "downloads"
    cache.mkdir()
    saved = stash / "saved"
    saved.mkdir()
    with temporary_env(CARGO_HOME=str(saved)):
        for row in REFERENCE["sources"]:
            get_source(row, cache)
            require(digest(cache / row["file"]) == row["sha256"], "Source mismatch")
    wheels = stash / "wheels"
    wheels.mkdir()
    required = {}
    for backend in REFERENCE["backend"].values():
        for wheel in backend["inputs"]:
            require(required.setdefault(wheel["name"], wheel) == wheel, "Conflicting backend pin")
    lock = stash / "pins.txt"
    pins(lock, required.values())
    pip("download", "--no-deps", "--only-binary=:all:", "--require-hashes",
        "--dest", wheels, "-r", lock)
    require({p.name for p in wheels.iterdir()} == {v["file"] for v in required.values()},
            "Unexpected backend wheel set")
    for row in required.values():
        require(digest(wheels / row["file"]) == row["sha256"], "Backend wheel mismatch")
    # One observer at one fixed location, including when CARGO_HOME moves.
    observer = stash / "observe-rust"
    command = shlex.join([sys.executable, "-BIS", str(HERE / "trial_cargo.py"), "--observe"])
    with os.fdopen(os.open(observer, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700), "w") as script:
        script.write('#!/bin/sh\nexec ' + command + ' "$CARGO_HOME" "$@"\n')
    return observer


@contextmanager
def temporary_env(**updates):
    prior = {k: os.environ.get(k) for k in updates}
    try:
        os.environ.update(updates)
        yield
    finally:
        for k, old in prior.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old


def native_bytes(wheel):
    with zipfile.ZipFile(wheel) as archive:
        entry, = [v for v in archive.infolist() if v.filename.endswith(".so")]
        require(0 < entry.file_size < 64 * 1024**2, "Unexpected extension size")
        return archive.read(entry)


def paths_for(work, package, cargo, source, openssl):
    paths = dict(cargo=cargo, source=source, python=Path(sys.base_prefix), temp=work / "temp",
                 workspace=work, openssl=openssl, backend=work / ("build-" + package) / "venv")
    return {name: os.fsencode(path.resolve()) for name, path in paths.items()}


def run_case(case, parent, observer, openssl, retained):
    cargo_id, src_id = CASES[case]
    print("Starting clean case", case, flush=True)
    record = dict(started=timestamp(), cargo_slot=cargo_id, source_slot=src_id, extensions={})
    work = parent / "work"
    # A different temporary cleanup directory is never passed to the build.
    with tempfile.TemporaryDirectory(dir=parent) as cleanup:
        work.mkdir()
        temp = work / "temp"
        temp.mkdir()
        wheel_dir = work / "wheels"
        wheel_dir.mkdir()
        cargo_base = work / ("cache-" + cargo_id)
        home = cargo_base / "cargo"
        shutil.copytree(parent / "saved", home)
        require({p.name for p in home.iterdir()} == {"pint-sdists"}, "Expected a fresh Cargo home")
        source = work / ("src-" + src_id)
        isolated, members = {}, {}
        with temporary_env(CARGO_HOME=str(home), RUSTC_WRAPPER=str(observer), TMPDIR=str(temp),
                           TRIAL_BACKEND_WHEELS=str(parent / "wheels")):
            for row in REFERENCE["sources"]:
                name = row["name"]
                archive = parent / "downloads" / row["file"]
                require(digest(archive) == row["sha256"], "Changed source")
                target = work / ("target-" + name)
                require(not target.exists(), "Unexpected Cargo target reuse")
                build_env = dict(os.environ, CARGO_TARGET_DIR=str(target))
                if name == "cryptography":
                    build_env.update(MACOSX_DEPLOYMENT_TARGET="12.0", OPENSSL_STATIC="1",
                                     OPENSSL_DIR=str(openssl))
                wheel = wheel_build(archive, wheel_dir, name, row["version"], isolated, members,
                                    env=build_env, extraction=source / name)
                require(isolated[name] == REFERENCE["backend"][name], "Isolated backend drift")
                path = wheel_dir / wheel["file"]
                raw = native_bytes(path)
                roots = paths_for(work, name, home, source, openssl)
                identity = inspect_binary(raw, roots)
                require(identity["sha256"] == hashlib.sha256(raw).hexdigest(), "Member mismatch")
                native, = [m for m in members[name]["members"] if m["file"].endswith(".so")]
                require(native["sha256"] == identity["sha256"], "Extension changed")
                # Keep the original wheel and member bytes on this runner only.
                keep = parent / (case + "-" + name + ".whl")
                shutil.copyfile(path, keep)
                require(digest(keep) == wheel["sha256"], "Wheel changed")
                retained[case, name] = (keep, roots)
                record["extensions"][name] = dict(binary=identity, wheel=wheel,
                    member_digest=members[name]["content_sha256"],
                    timestamp_digest=members[name]["timestamps_sha256"],
                    isolated_digest=isolated[name]["digest"], target_created=target.is_dir())
                print("Measured", case, name, identity["sha256"], flush=True)
            record["cargo"] = trial_cargo.capture(cargo_base)
            record["cargo_digest"] = canonical(record["cargo"])
            record["matches_prior_cargo"] = record["cargo_digest"] == REFERENCE["cargo"]
        work.rename(Path(cleanup) / "built")
    record["finished"] = timestamp()
    return record


def compare(retained):
    result = {}
    for left, right in [("base", "repeat"), ("base", "cargo"), ("base", "source"),
                        ("base", "both"), ("cargo", "both"), ("source", "both")]:
        pair = result[left + "_" + right] = {}
        for name in REFERENCE["backend"]:
            a, roots_a = retained[left, name]
            b, roots_b = retained[right, name]
            changed = sorted(k for k in roots_a if roots_a[k] != roots_b[k])
            expected = [label for label, i in (("cargo", 0), ("source", 1))
                        if CASES[left][i] != CASES[right][i]]
            require(changed == expected and all(len(roots_a[k]) == len(roots_b[k]) for k in roots_a),
                    "Confounded path change")
            binary = compare_binaries(native_bytes(a), native_bytes(b), roots_a, roots_b)
            wheel = compare_wheels(a, b)
            pair[name] = dict(varied=changed, binary=binary, wheel=wheel)
    return result


def main():
    check_context()
    env = os.environ
    openssl = Path(subprocess.check_output(["brew", "--prefix", "openssl@3"], text=True).strip())
    tools = _toolchain()
    report = dict(schema=1, product=PRODUCT, reference_run=52817417528, trial=env["GITHUB_SHA"],
                  run_id=int(env["GITHUB_RUN_ID"]), attempt=int(env["GITHUB_RUN_ATTEMPT"]),
                  image_version=env.get("ImageVersion"), arch=platform.machine(), started=timestamp(),
                  inputs=REFERENCE, toolchain=tools, same_prior_tools=tools == REFERENCE["toolchain"],
                  cases={})
    with tempfile.TemporaryDirectory(prefix="pint-intel-") as scratch:
        parent = Path(scratch).resolve()
        observer = prepare_inputs(parent)
        retained = {}
        for case in CASES:
            report["cases"][case] = run_case(case, parent, observer, openssl, retained)
        report["comparisons"] = compare(retained)
    require(tools == _toolchain(), "Toolchain changed")
    report["finished"] = timestamp()
    text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    require(len(text) < 3000000 and not re.search(
        r"(?i)(?:[/\\](?:users|home|private|var|tmp|runner|opt|usr|work)[/\\]|[a-z]:[/\\]|"
        r"(?:https?|file)://|github_pat_|gh[pousr]_|-----BEGIN )", text), "Non-portable receipt")
    output = Path("evidence")
    output.mkdir()
    path = output / "intel.json"
    path.write_bytes(text.encode("utf-8"))
    print("Verified Intel investigation SHA-256", digest(path), flush=True)


if __name__ == "__main__":
    main()
