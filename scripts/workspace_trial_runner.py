"""Trial-only native package verifier. No tag, release or upload capability."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "trial-output"
TARGETS = ("Windows-x64", "macOS-Apple-Silicon", "macOS-Intel")
CASES = ("poll", "targets", "both")
TARGET = os.environ["TRIAL_TARGET"]
SHA = os.environ["GITHUB_SHA"]
VERSION = "2.2.0"


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tests():
    def flatten(group):
        for case in group:
            if isinstance(case, unittest.TestSuite):
                yield from flatten(case)
            else:
                yield case

    def offline(event, args):
        if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname", "urllib.Request"):
            attempted.append(event)
            raise RuntimeError("Unexpected network activity")

    attempted = []
    sys.addaudithook(offline)
    suite = list(flatten(unittest.defaultTestLoader.discover("tests")))
    held = [t for t in suite if t.id().startswith("test_session.OlderSwitchTests.")]
    check(len(suite) == 982 and len(held) == 5, "unexpected suite or loopback count")
    selected = unittest.TestSuite(t for t in suite if t not in held)
    print("Excluded five SSH loopbacks", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(selected)
    skip = [t.id() for t, _ in result.skipped]
    expected_skip = (["test_workspace_files.WorkspaceFiles.test_reject_parent_links_leaf_links_dangling_links_and_pipes"]
                     if os.name == "nt" else [])
    check(result.wasSuccessful() and result.testsRun == 977 and skip == expected_skip and not attempted,
          "offline regressions")
    print("Synthetic regression passed", result.testsRun - len(skip), "skipped", skip, flush=True)


@contextmanager
def package(asset, temp):
    if os.name == "nt":
        yield asset
        return
    mount = temp / "mounted"
    mount.mkdir()
    subprocess.run(["hdiutil", "verify", str(asset)], check=True, timeout=120)
    subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(asset)],
                   check=True, timeout=90)
    try:
        app = mount / "PiNT Live.app"
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True, timeout=60)
        exe = app / "Contents/MacOS/PiNT Live"
        arch = subprocess.check_output(["lipo", "-archs", str(exe)], text=True, timeout=10).strip()
        check(arch == platform.machine() == ("arm64" if TARGET.endswith("Silicon") else "x86_64"), "architecture")
        yield exe
    finally:
        subprocess.run(["hdiutil", "detach", str(mount)], check=True, timeout=60)


def verify_windows_permissions(files):
    # Inspect the newly created files before upload. Archive extraction does not preserve the DACL.
    script = r"""
    $ErrorActionPreference = 'Stop'
    $files = @(Get-ChildItem -LiteralPath . -Filter '*.pintlive' -File)
    if ($files.Count -ne 3) { throw 'file count' }
    foreach ($f in $files) {
      $acl = Get-Acl -LiteralPath $f.FullName
      $rules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
      if (!$acl.AreAccessRulesProtected -or $rules.Count -ne 1 -or $rules[0].IsInherited -or
          $rules[0].IdentityReference.Value -ne 'S-1-3-4' -or $rules[0].AccessControlType -ne 'Allow' -or
          $rules[0].FileSystemRights -ne 'FullControl') { throw 'unexpected owner-only ACL' }
    }
    """
    subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script], cwd=files, check=True, timeout=30)


def file_names(origins):
    return {f"{source}-{case}.pintlive" for source in origins for case in CASES}


def inputs(files):
    incoming = ROOT / "incoming"
    for source in TARGETS:
        directory = incoming / f"fixtures-{source}"
        meta = json.loads((directory / "write.json").read_bytes())
        check(meta["commit"] == SHA and meta["origin"] == source and meta["ok"]
              and meta["version"] == VERSION and meta["mode"] == "write", "writer evidence")
        check({item["file"] for item in meta["cases"]} == file_names([source])
              and len(meta["cases"]) == 3, "case identity")
        for item in meta["cases"]:
            name = item["file"]
            source_file = directory / name
            check(not source_file.is_symlink() and source_file.stat().st_size == item["bytes"] < 65536
                  and digest(source_file) == item["sha256"], "fixture digest or size")
            shutil.copyfile(source_file, files / name)


def exchange(mode):
    write = mode == "write"
    package_dir = ROOT / ("dist/release" if write else "package")
    stem = f"PiNT-Live-v{VERSION}-{TARGET}"
    asset = package_dir / (stem + (".exe" if os.name == "nt" else ".dmg"))
    receipt = package_dir / (stem + ".sha256.txt")
    check(set(package_dir.iterdir()) == {asset, receipt}, "package files")
    sha = digest(asset)
    check(receipt.read_text(encoding="ascii").strip() == f"{sha}  {asset.name}", "package digest")
    check(not OUT.exists(), "stale trial output")
    origins = (TARGET,) if write else TARGETS
    with tempfile.TemporaryDirectory(dir=None if os.name == "nt" else "/private/tmp") as scratch:
        temp = Path(scratch).resolve()
        files = temp / "files"
        files.mkdir()
        if not write:
            inputs(files)
            own = json.loads((ROOT / "incoming" / f"fixtures-{TARGET}" / "write.json").read_bytes())
            check(own["package_sha256"] == sha, "different package than writer")
        with package(asset, temp) as exe:
            if not write:
                # Smoke the actual package on a second clean native runner.
                smoke = temp / "smoke.json"
                subprocess.run([str(exe), "--smoke-test", str(smoke)], cwd=temp, timeout=120, check=True)
                gui = json.loads(smoke.read_bytes())
                check(gui["ok"] and not gui["errors"] and gui["version"] == VERSION and gui["counter_reader"]
                      and gui["update_target"] == TARGET + asset.suffix, "native package smoke")
            process = subprocess.run([str(exe), "--workspace-trial", mode], cwd=temp, timeout=180)
            report = json.loads((temp / "result.json").read_bytes())
            print(json.dumps(report, sort_keys=True), flush=True)
            process.check_returncode()
        check(report["ok"] and not report["blocked"] and report["commit"] == SHA and report["origin"] == TARGET
              and report["mode"] == mode and report["version"] == VERSION and report["python"] == "3.12.16"
              and report["crypto"] == "51.0.1" and report["qt"] == ("windows" if os.name == "nt" else "cocoa"),
              "runtime validation")
        check({p.name for p in files.iterdir()} == file_names(origins) ==
              {case["file"] for case in report["cases"]} and len(report["cases"]) == len(origins)*3,
              "case coverage")
        for entry in report["cases"]:
            item = files / entry["file"]
            check(item.stat().st_size == entry["bytes"] and digest(item) == entry["sha256"], "fixture changed")
        if write and os.name == "nt":
            verify_windows_permissions(files)
        report["package_sha256"] = sha
        report["package_bytes"] = asset.stat().st_size
        report["runner"] = platform.platform()
        OUT.mkdir()
        if write:
            report["permissions"] = "protected owner-only DACL" if os.name == "nt" else "0600"
            for name in file_names(origins):
                shutil.copyfile(files / name, OUT / name)
        else:
            report["smoke"] = gui
            report["rejected"] = {"wrong_passphrase": 9, "tampered": 9}
        (OUT / f"{mode}.json").write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")


if __name__ == "__main__":
    check(TARGET in TARGETS and SHA == subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
          "wrong target or checkout")
    check(shutil.disk_usage(ROOT).free > 1024**3, "low disk")
    operation, = sys.argv[1:]
    if operation == "test":
        tests()
    elif operation in ("write", "read"):
        exchange(operation)
    else:
        raise ValueError("unknown operation")
