"""One-off hosted trial. Run from the pinned, unmodified product checkout."""
import datetime
import hashlib
import inspect
import json
import os
from pathlib import Path, PureWindowsPath
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

PRODUCT = "95c6fdce1f33978936f5edecbb7ee6feb1b3867c"
BRANCH = "refs/heads/codex/live-native-evidence-213"
TARGETS = {
    "Windows-x64": ("Windows", "amd64", "windows-2022"),
    "macOS-Apple-Silicon": ("Darwin", "arm64", "macos-15"),
    "macOS-Intel": ("Darwin", "x86_64", "macos-15-intel"),
}


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, timeout=60).strip()


def run(root, label, *args):
    print(label, flush=True)
    result = subprocess.run([sys.executable, *args], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=780)
    log = result.stdout.decode("utf-8", errors="replace")
    if result.returncode:
        # Only expose bounded diagnostics. No pip reports, paths or arbitrary program logs.
        failures = re.findall(r"^(?:FAIL|ERROR): (test_\w+)", log, re.M)
        errors = re.findall(r"^([A-Za-z_]+(?:Error|Exception)):", log, re.M)
        print("Failing tests", failures[:12], "error classes", errors[-12:])
        raise RuntimeError(f"{label} returned {result.returncode}")
    return log


def tests(root):
    log = run(root, "Run product tests", "-m", "unittest", "discover", "-s", "tests", "-v")
    match = re.search(r"^Ran (\d+) tests in ([0-9.]+)s", log, re.M)
    require(match and int(match[1]) == 928 and re.search(r"^OK\s*$", log, re.M),
            "Incomplete product suite")
    loopbacks = len(set(re.findall(r"^\s*(test_\w+) \(test_session\.OlderSwitchTests[.)]", log, re.M)))
    require(loopbacks == 5, "Missing hosted SSH fixtures")
    return dict(count=int(match[1]), seconds=float(match[2]), ssh_loopback=loopbacks,
                connection_reset_messages=log.count("ConnectionResetError:"), result="passed")


def relevant(name):
    # Select the small set of Python, cryptography and OpenSSL native files.
    return re.match(r"^(?:_ssl[.]|_hashlib[.]|_rust[.]|libpython3|python3(?:12)?[.]dll|"
                    r"lib(?:ssl|crypto)[._-])", name.lower())


def native_hashes(root, package):
    records = []
    if sys.platform == "win32":
        from PyInstaller.archive.readers import CArchiveReader
        archive = CArchiveReader(str(package))
        for key in archive.toc:
            name = PureWindowsPath(key).name
            if relevant(name):
                records.append(dict(file=name, sha256=hashlib.sha256(archive.extract(key)).hexdigest()))
    else:
        app = root / "dist/PiNT Live.app"
        for p in app.rglob("*"):
            if not p.is_symlink() and p.is_file() and relevant(p.name):
                records.append(dict(file=p.name, sha256=digest(p)))
    require(any(r["file"].startswith("_rust.") for r in records), "Missing cryptography module")
    return sorted(records, key=lambda r: (r["file"], r["sha256"]))


def build(root, target, probe=False):
    log = run(root, "Build separate probe" if probe else "Build ordinary package",
              "scripts/build_release.py", "--tag", "v2.1.3")
    stem = "PiNT-Live-v2.1.3-" + target
    smoke = json.loads((root / "build" / (stem + "-smoke.json")).read_text(encoding="utf-8"))
    require(smoke["ok"] and not smoke["errors"] and smoke["counter_reader"]
            and smoke["version"] == "2.1.3" and smoke["python"] == "3.12.16"
            and smoke["qt"] == "6.9.3" and smoke["paramiko"] == "3.5.1"
            and ("probe" in smoke) == probe, "Smoke failed")
    windows = target == "Windows-x64"
    package = root / "dist/release" / (stem + (".exe" if windows else ".dmg"))
    checksum = package.with_suffix(".sha256.txt")
    actual = digest(package)
    require(checksum.read_bytes() == f"{actual}  {package.name}\n".encode(), "Checksum mismatch")
    info = dict(file=package.name, sha256=actual, size=package.stat().st_size,
                checksum_sha256=digest(checksum), native=native_hashes(root, package),
                smoke={k: smoke[k] for k in ("ok", "architecture", "counter_reader", "paramiko",
                                             "platform", "python", "qt", "version", "update_target")},
                qt_messages=len(smoke["qt_messages"]), entrypoint_sha256=digest(root / "scripts/desktop_entrypoint.py"))
    if not windows:
        info["macos_12_slices"] = int(re.search(r"Checked (\d+) Mach-O slices for macOS 12.0", log)[1])
    return info, smoke.get("probe")


def paired_build(root, target):
    from trial_native import collect, observe
    before = observe()
    ordinary, _ = build(root, target)
    with tempfile.TemporaryDirectory(prefix="pint-probe-") as tmp:
        other = Path(tmp)
        for folder in ("scripts", "pint_live"):
            shutil.copytree(root / folder, other / folder, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("PiNT_Live.spec", "pyproject.toml", "README.md", "LICENSE"):
            shutil.copyfile(root / name, other / name)
        entry = other / "scripts/desktop_entrypoint.py"
        anchor = '        report["version"] = __version__\n'
        src = entry.read_text(encoding="utf-8")
        require(src.count(anchor) == 1, "Unexpected entry point")
        addition = textwrap.indent(inspect.getsource(observe), " " * 8)
        entry.write_text(src.replace(anchor, anchor + addition + '\n        report["probe"] = observe()\n'),
                         encoding="utf-8")
        probe, after = build(other, target, True)
    native = collect(before, after)
    identities = dict(after["native"], libpython=after["libpython"])
    identities.update({k: v for k, v in after["loaded_openssl_dlls"].items() if v})
    for record in (ordinary, probe):
        hashes = {row["sha256"] for row in record["native"]}
        record["matches_probe"] = {k: v.get("sha256") in hashes for k, v in identities.items()}
    require(all(probe["matches_probe"].values()), "Probe native file identity mismatch")
    return dict(ordinary=ordinary, probe=probe, runtime=native)


def main():
    env = os.environ
    root = Path.cwd()
    trial = Path(__file__).resolve().parents[1]
    target = env["TRIAL_TARGET"]
    system, arch, runner = TARGETS[target]
    require(env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["GITHUB_REF"] == BRANCH
            and env["GITHUB_REPOSITORY"].lower() == "reecerrg12/pint-live", "Wrong execution context")
    require(git(root, "rev-parse", "HEAD") == PRODUCT and git(trial, "rev-parse", "HEAD") == env["GITHUB_SHA"],
            "Unexpected checkout")
    require(not git(root, "status", "--porcelain"), "Dirty product checkout")
    require(platform.python_version() == "3.12.16" and platform.system() == system
            and platform.machine().lower() == arch, "Wrong host")
    archive = Path(env["RUNNER_TEMP"]) / "pint-runtime/runtime.tar.gz"
    require(digest(archive) == env["TRIAL_SHA256"], "Interpreter hash mismatch")
    receipt = dict(schema=1, started=now(), target=target, runner=runner, os_version=platform.release(),
                   image=env.get("ImageOS"), image_version=env.get("ImageVersion"),
                   product=PRODUCT, tree=git(root, "rev-parse", "HEAD^{tree}"),
                   trial=env["GITHUB_SHA"], run_id=int(env["GITHUB_RUN_ID"]), attempt=int(env["GITHUB_RUN_ATTEMPT"]),
                   interpreter=dict(file=env["TRIAL_ARCHIVE"], sha256=env["TRIAL_SHA256"],
                                    executable_sha256=digest(Path(sys.executable))),
                   source_sha256={name: digest(root / name) for name in
                                  ("scripts/build-constraints.txt", "scripts/build_release.py",
                                   "scripts/desktop_entrypoint.py", "PiNT_Live.spec", "pyproject.toml")})
    print("Resolve selected inputs for", target, flush=True)
    from trial_inputs import install_and_capture
    receipt["dependencies"] = install_and_capture()
    receipt["tests"] = tests(root)
    receipt.update(paired_build(root, target))
    require(not git(root, "status", "--porcelain", "--untracked-files=no"), "Tracked product changes")
    receipt["finished"] = now()
    text = json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False) + "\n"
    require(len(text) < 250000 and not re.search(
        r"(?i)(?:[/\\](?:users|home|private|var|tmp|runner|opt|usr|work)[/\\]|[a-z]:[/\\]|"
        r"(?:https?|file)://|github_pat_|gh[pousr]_|-----BEGIN )", text), "Non-portable receipt")
    output = root.parent / "evidence"
    output.mkdir()
    path = output / (target + ".json")
    path.write_bytes(text.encode("utf-8"))
    print("Verified", target, "evidence SHA-256", digest(path), flush=True)


if __name__ == "__main__":
    main()
