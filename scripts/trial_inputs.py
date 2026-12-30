"""One-off native trial. Measure the files installed, keeping raw pip reports private."""
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import ssl
import tarfile
import tempfile
import tomllib
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
import zipfile

# Expected PyPI SHA-256 values for filenames from the v2.1.3 build logs.
# These are download checks for this trial, not hashes measured on the earlier runners.
DOWNLOADS = """
win,arm,intel altgraph-0.17.5-py2.py3-none-any.whl f3a22400bce1b0c701683820ac4f3b159cd301acab067c51c653e06961600597
arm bcrypt-5.1.0-cp39-abi3-macosx_11_0_arm64.whl 124a9bdaad305f845432112ed085e97ade92e37903b3e6e2ed5588290034eec9
win bcrypt-5.1.0-cp39-abi3-win_amd64.whl d9e79c79748f58817e1b74dcf9b6d838b6079e4b6a5065bb8a2dd8dcc4e62629
intel bcrypt-5.1.0.tar.gz 2af663381d5f8846b05b05b375ec6f86f6d483990f4b902e95cf287ed86a8e77
intel cffi-2.1.1-cp312-cp312-macosx_10_15_x86_64.whl c8c69575568085ba0b1b10c0249d779a214aea6f6522e949a0fc9fb0fcb449d0
arm cffi-2.1.1-cp312-cp312-macosx_11_0_arm64.whl f81b3b8f3d4e343550fa4baa0e479bba9f2d29ce9c2e9b51d1ce1718d7442fcf
win cffi-2.1.1-cp312-cp312-win_amd64.whl f53e442b08449d42821fa4a4fba000095af9f62742a500f978a9f557ec44339a
arm cryptography-51.0.1-cp311-abi3-macosx_11_0_arm64.whl bd30acaa76c9f3a0037cb2a9250558bf207b98b9fc97dc1322654986f8a789c2
win cryptography-51.0.1-cp311-abi3-win_amd64.whl 4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854
intel cryptography-51.0.1.tar.gz 1f763c5bcb70bd3edcf94ba085ea576de3e1f8ca77703b7c06838a67762d7483
win,arm,intel et_xmlfile-2.0.0-py3-none-any.whl 7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa
arm,intel macholib-1.16.4-py2.py3-none-any.whl da1a3fa8266e30f0ce7e97c6a54eefaae8edd1e5f86f3eb8b95457cae90265ea
win,arm,intel markdown_it_py-4.4.0-py3-none-any.whl 54aabf22be5c222fb6267aa11bed4c616658c7cee1ba0dc9bd87a1e3258395ad
win,arm,intel mdurl-0.1.2-py3-none-any.whl 84008a41e51615a49fc9966191ff91509e3c40b939176e643fd50a5c2196b8f8
win,arm,intel netmiko-4.8.0-py3-none-any.whl b4875b36604bcc7a72339f3b4d3091ce545ce0b4629f77f7844413b1c380d0e6
win,arm,intel ntc_templates-9.4.1-py3-none-any.whl 318b48a3f5a5f1e6079209d84384669d0514ccf19761aea43aba08fc20a41d9a
win,arm,intel openpyxl-3.1.5-py2.py3-none-any.whl 5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2
win,arm,intel packaging-26.4-py3-none-any.whl 81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2
win,arm,intel paramiko-3.5.1-py3-none-any.whl 43b9a0501fc2b5e70680388d9346cf252cfb7d00b0667c39e80eb43a408b8f61
win pefile-2024.8.26-py3-none-any.whl 76f8b485dcd3b1bb8166f1128d395fa3d87af26360c2358fb75b80019b957c6f
win,arm,intel pycparser-3.12-py3-none-any.whl a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e
win,arm,intel pygments-2.21.1-py3-none-any.whl 25abec17e464ad42ce80606a0f2f9d9097c59868e168ec41f28620c1d74f15e6
arm,intel pyinstaller-6.22.3-py3-none-macosx_10_13_universal2.whl 052f4a1cd4f81092ccb7a18fe8ebc9ecf832a5917317e39fb3775af4e959b253
win pyinstaller-6.22.3-py3-none-win_amd64.whl 500bd58c7bf7e584a8435adccbd763a0b918d5c12b08d74ff50fd79b2915458b
win,arm,intel pyinstaller_hooks_contrib-2026.11-py3-none-any.whl 20709535dc4e30d19b1767097ce622f40e12c3112b88d084a1289d01f1183f1b
arm,intel pynacl-1.6.2-cp38-abi3-macosx_10_10_universal2.whl c949ea47e4206af7c8f604b8278093b674f7c79ed0d4719cc836902bf4517465
win pynacl-1.6.2-cp38-abi3-win_amd64.whl 62985f233210dee6548c223301b6c25440852e13d59a8b81490203c3227c5ba0
win,arm,intel pyserial-3.5-py2.py3-none-any.whl c4451db6ba391ca6ca299fb3ec7bae67a5c55dde170964c7a14ceefec02f2cf0
arm,intel pyside6_essentials-6.9.3-cp39-abi3-macosx_12_0_universal2.whl ad3664ff0ced9f92ed7872e512c86328894d29f262e6c3400400232a36dda357
win pyside6_essentials-6.9.3-cp39-abi3-win_amd64.whl 21f98077c135864473089e59a6a0bd828e64c6644b3dd7267b102da4a2ee8f21
win pywin32_ctypes-0.2.3-py3-none-any.whl 8a1513379d709975552d202d942d9837758905c8d01eb82b8bcc30918929e7b8
intel pyyaml-6.0.5-cp312-cp312-macosx_10_15_x86_64.whl 0fffddba0026fe4ef2b98b7a6f0066e70b83dff1cf0fb51749d779c139cf6872
arm pyyaml-6.0.5-cp312-cp312-macosx_11_0_arm64.whl 33484b3c959ab405a3b120f664b0d8eb6aeae302b4e3fe3eab0e558d9eac7b5c
win pyyaml-6.0.5-cp312-cp312-win_amd64.whl f570b8a68c24563f835c398a63114daabc93edac6d96500018bf944ebe6b3e17
win,arm,intel rich-15.0.0-py3-none-any.whl 33bd4ef74232fb73fe9279a257718407f169c09b78a87ad3d296f548e27de0bb
win,arm,intel scp-0.16.2-py2.py3-none-any.whl 98d2e9ecdbe09e6bd41c22d6b69a93f203589a6590624685373e81f8bfdc60fd
win,arm,intel setuptools-84.2.1-py3-none-any.whl ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2
arm,intel shiboken6-6.9.3-cp39-abi3-macosx_12_0_universal2.whl e9b240828790b8e21a50e66449a5aa8b99f9b8a538c80c1a325fa04f8364985e
win shiboken6-6.9.3-cp39-abi3-win_amd64.whl f1498176d2d5bcade7d662e1fc5143980fb008b6c78b966289d29a4ae86cd0c6
win,arm,intel textfsm-2.1.2-py2.py3-none-any.whl 0039e9a831691d1606270eca25648b9f7f803e65f4efdd7b08e7c5632a940481
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def pip(*args, env=None, python=None):
    # No raw report, index URLs, paths or build output in the public evidence.
    target = ["--python", python] if python else []
    process = subprocess.run(
        [sys.executable, "-m", "pip", *target, "--isolated", "--no-cache-dir",
         "--disable-pip-version-check", "--no-input", *args],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=780,
    )
    require(process.returncode == 0, f"pip {args[0]} failed with status {process.returncode}")


def pins(path, rows):
    path.write_text("".join(
        f"{row['name']}=={row['version']} --hash=sha256:{row['sha256']}\n"
        for row in rows
    ), encoding="ascii")



def canonical(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def get_source(row, wheels):
    # Do not let pip prepare an sdist inside an unobserved PEP 517 environment.
    print("Fetching pinned source for", row["name"], flush=True)
    index = f"https://pypi.org/pypi/{row['name']}/{row['version']}/json"
    context = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    for attempt in range(3):
        try:
            with urlopen(index, context=context, timeout=45) as response:
                files = json.loads(response.read(4 * 1024**2))["urls"]
            item, = [v for v in files if v["filename"] == row["file"]]
            origin = urlsplit(item["url"])
            require((origin.scheme, origin.netloc, item["digests"]["sha256"]) ==
                    ("https", "files.pythonhosted.org", row["sha256"]), "Wrong source origin")
            with urlopen(item["url"], context=context, timeout=60) as response:
                raw = response.read(32 * 1024**2)
            require(len(raw) == item["size"] and hashlib.sha256(raw).hexdigest() == row["sha256"],
                    "Wrong source archive")
            break
        except OSError:
            if attempt == 2:
                raise RuntimeError(f"Source download failed for {row['name']}") from None
    (wheels / row["file"]).write_bytes(raw)
    kept = Path(os.environ["CARGO_HOME"]) / "pint-sdists"
    kept.mkdir(exist_ok=True)
    with (kept / row["file"]).open("xb") as stream:
        stream.write(raw)


def isolated_install(python, base, requirements, previous):
    """Resolve binary files first. Hash and install only that resolution."""
    base.mkdir()
    downloads = base / "downloads"
    downloads.mkdir()
    constraints = []
    if previous:
        fixed = base / "fixed.txt"
        fixed.write_text("".join(f"{r['name']}=={r['version']}\n" for r in previous), encoding="ascii")
        constraints = ["-c", fixed]
    local = os.environ.get("TRIAL_BACKEND_WHEELS")
    options = ["--no-index", "--find-links", local] if local else []
    pip("download", "--only-binary=:all:", "--dest", downloads, *options, *constraints, *requirements,
        python=python)
    rows = []
    for path in sorted(downloads.iterdir()):
        require(re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", path.name), "Unexpected backend wheel")
        name, version = path.name.split("-")[:2]
        rows.append(dict(name=normal(name), version=version, file=path.name,
                         size=path.stat().st_size, sha256=digest(path), kind="wheel"))
    require(rows and all(row in rows for row in previous), "Backend inputs changed during resolution")
    additional = [row for row in rows if row not in previous]
    if additional:
        lock = base / "pins.txt"
        report = base / "report.json"
        pins(lock, additional)
        pip("install", "--no-index", "--no-deps", "--only-binary=:all:", "--require-hashes",
            "--find-links", downloads, "--report", report, "-r", lock, python=python)
        seen = {}
        for item in json.loads(report.read_bytes())["install"]:
            info = item["download_info"]
            url = urlsplit(info["url"])
            file = unquote(url.path).split("/")[-1]
            require(url.scheme == "file" and not url.netloc and file not in seen, "Invalid backend origin")
            seen[file] = (normal(item["metadata"]["name"]), item["metadata"]["version"],
                          info["archive_info"]["hashes"]["sha256"])
        require(seen == {r["file"]: (r["name"], r["version"], r["sha256"]) for r in additional},
                "Backend installation report mismatch")
    pip("check", python=python)
    return rows


HOOK = """
from importlib import import_module, metadata
from pathlib import Path
import json, sys
action, backend, destination, output = sys.argv[1:]
if action == 'inventory':
    result = [[d.name, d.version] for d in metadata.distributions()]
else:
    module, _, suffix = backend.partition(':')
    obj = import_module(module)
    if suffix:
        for key in suffix.split('.'):
            obj = getattr(obj, key)
    if action == 'requires':
        hook = getattr(obj, 'get_requires_for_build_wheel', None)
        result = hook(None) if hook else None
    else:
        result = obj.build_wheel(destination, None)
Path(output).write_text(json.dumps(result), encoding='utf-8')
"""


def members(wheel):
    entries = []
    with zipfile.ZipFile(wheel) as archive:
        for item in archive.infolist():
            name = item.filename
            require(re.fullmatch(r"[A-Za-z0-9_.+/-]+", name) and not name.startswith("/")
                    and ".." not in name.split("/"), "Unexpected wheel member")
            if item.is_dir():
                continue
            with archive.open(item) as data:
                sha = hashlib.file_digest(data, "sha256").hexdigest()
            entries.append(dict(file=name, sha256=sha, size=item.file_size,
                                timestamp="%04d-%02d-%02dT%02d:%02d:%02d" % item.date_time))
    entries.sort(key=lambda entry: entry["file"])
    require(entries and len({e["file"] for e in entries}) == len(entries), "Duplicate wheel member")
    return dict(file=wheel.name, sha256=digest(wheel), members=entries,
                content_sha256=canonical([[e["file"], e["sha256"]] for e in entries]),
                timestamps_sha256=canonical([[e["file"], e["timestamp"]] for e in entries]))


def wheel_build(source, directory, name, version, isolated, built_wheels, env=None, extraction=None):
    print(f"Creating isolated backend for {name}", flush=True)
    work = directory.parent / ("build-" + name)
    work.mkdir()
    build_env = (env or os.environ).copy()
    if source.is_file():
        if extraction is None:
            extraction = work
        else:
            extraction.mkdir(parents=True, exist_ok=False)
        with tarfile.open(source, "r:gz") as archive:
            archive.extractall(extraction, filter="data")
        source, = extraction.iterdir()
        build_env["PINT_RUST_TARGET"] = name
    system = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))["build-system"]
    backend = system["build-backend"]
    require(not system.get("backend-path") and re.fullmatch(r"[\w.:]+", backend), "Unexpected backend")
    venv = work / "venv"
    result = subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", venv],
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=60)
    require(result.returncode == 0, f"Virtual environment failed for {name}")
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    build_env.update(VIRTUAL_ENV=str(venv), PATH=str(python.parent) + os.pathsep + build_env["PATH"],
                     PIP_NO_INDEX="1", PYTHONNOUSERSITE="1")

    def invoke(action):
        output = work / f"{action}.json"
        result = subprocess.run([python, "-BI", "-c", HOOK, action, backend, directory, output],
                                cwd=source, env=build_env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.STDOUT, timeout=780)
        require(result.returncode == 0 and output.is_file(), f"{name} backend failed at {action}")
        return json.loads(output.read_bytes())

    def checked(requirements):
        require(isinstance(requirements, list) and all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+*;,!<>=~\[\]()'\" -]*", r.strip())
            for r in requirements), f"Unexpected backend requirements for {name}")
        return [r.strip() for r in requirements]

    static = checked(system["requires"])
    print(f"Resolving static requirements for {name}", flush=True)
    rows = isolated_install(python, work / "static", static, [])
    requested = invoke("requires")
    dynamic = checked(requested or [])
    if dynamic:
        print(f"Resolving hook requirements for {name}", flush=True)
        rows = isolated_install(python, work / "dynamic", static + dynamic, rows)
    observed = invoke("inventory")
    installed = {normal(k): v for k, v in observed}
    require(len(observed) == len(rows) and installed == {r["name"]: r["version"] for r in rows},
            f"Unexpected isolated installation for {name}")
    isolated[name] = dict(backend=backend, static=static, dynamic=dynamic,
                          hook_available=requested is not None, installed=installed, inputs=rows,
                          digest=canonical(rows), pip_check=True)
    print(f"Building and measuring {name}", flush=True)
    filename = invoke("wheel")
    require(re.fullmatch(r"[a-zA-Z0-9_.+-]+\.whl", filename)
            and normal(filename.split("-")[0]) == name
            and filename.split("-")[1] == version, "Unexpected built wheel")
    wheel = directory / filename
    built_wheels[name] = members(wheel)
    return dict(file=filename, name=name, version=version, kind="built-wheel",
                sha256=digest(wheel), size=wheel.stat().st_size)


def verify_install(report, wheels, rows):
    from packaging.requirements import Requirement

    records = json.loads(report.read_bytes())["install"]
    installed = {}
    metadata_hashes = {}
    active = []
    inactive = 0
    for item in records:
        name = normal(item["metadata"]["name"])
        require(name in rows and name not in installed, "Unexpected or duplicate install")
        wheel = rows[name]
        info = item["download_info"]
        url = urlsplit(info["url"])
        require(url.scheme == "file" and not url.netloc and
                unquote(url.path).split("/")[-1] == wheel["file"], "Unexpected install origin")
        archive = wheels / wheel["file"]
        require(info["archive_info"]["hashes"]["sha256"] == wheel["sha256"] == digest(archive),
                "Installation receipt mismatch")
        dist = metadata.distribution(name)
        require(dist.version == item["metadata"]["version"] == wheel["version"],
                "Installed version mismatch")
        installed[name] = dist.version
        entry, = [p for p in dist.files if len(p.parts) == 2 and
                  p.name == "METADATA" and p.parent.name.endswith(".dist-info")]
        with zipfile.ZipFile(archive) as zipped:
            payload = zipped.read(entry.as_posix())
        require(payload == entry.read_binary(), "Installed metadata differs from the wheel")
        metadata_hashes[name] = hashlib.sha256(payload).hexdigest()
        for raw in dist.requires or []:
            dep = Requirement(raw)
            if dep.marker and not dep.marker.evaluate({"extra": ""}):
                inactive += 1
                continue
            require(not dep.url and not dep.extras, "Unexpected requirement origin or extras")
            active.append(dict(parent=name, child=normal(dep.name), requires=str(dep.specifier),
                               marker=str(dep.marker or "")))
    require(installed.keys() == rows.keys(), "Incomplete installation report")
    for edge in active:
        dep = Requirement(edge["child"] + edge["requires"])
        require(dep.specifier.contains(installed[edge["child"]], prereleases=True),
                "Unmet dependency")
    return dict(installed=installed, metadata_sha256=metadata_hashes,
                active=sorted(active, key=lambda r: (r["parent"], r["child"])), inactive_count=inactive)


def install_and_capture(native_evidence):
    machine = platform.machine().lower()
    if sys.platform == "win32" and machine in {"amd64", "x86_64"}:
        target = "win"
    else:
        require(sys.platform == "darwin" and machine in {"arm64", "x86_64"}, "Wrong target")
        target = "arm" if machine == "arm64" else "intel"

    constraints = Path("scripts/build-constraints.txt").read_text(encoding="utf-8")
    required = {normal(k): v for k, v in re.findall(r"^([\w.-]+)==([\w.]+)$", constraints, re.M)}
    for other in (["macholib"] if target == "win" else ["pefile", "pywin32-ctypes"]):
        del required[other]
    rows = []
    for line in DOWNLOADS.strip().splitlines():
        hosts, filename, sha256 = line.split()
        if target in hosts.split(","):
            name, version = filename.removesuffix(".tar.gz").split("-")[:2]
            rows.append(dict(name=normal(name), version=version, file=filename, sha256=sha256,
                             kind="wheel" if filename.endswith(".whl") else "sdist"))
    require({r["name"]: r["version"] for r in rows} == required and len(rows) == len(required),
            "Hash list does not cover the platform constraints")
    env = os.environ.copy()
    isolated = {}
    built_wheels = {}
    if target == "intel":
        openssl = subprocess.check_output(["brew", "--prefix", "openssl@3"], text=True).strip()
        env.update(MACOSX_DEPLOYMENT_TARGET="12.0", OPENSSL_STATIC="1", OPENSSL_DIR=openssl)

    with tempfile.TemporaryDirectory(prefix="pint-trial-") as temporary:
        root = Path(temporary).resolve()
        native_evidence["source_root_sha256"] = hashlib.sha256(os.fsencode(root)).hexdigest()
        wheels = root / "wheels"
        wheels.mkdir()
        lock = root / "pins.txt"
        pins(lock, [r for r in rows if r["kind"] == "wheel"])
        print(f"Checking {len(rows)} platform downloads", flush=True)
        pip("download", "--no-deps", "--require-hashes", "--only-binary=:all:", "--dest", wheels,
            "-r", lock)
        for row in rows:
            if row["kind"] == "sdist":
                get_source(row, wheels)
        require({p.name for p in wheels.iterdir()} == {r["file"] for r in rows},
                "Unexpected download set")
        for row in rows:
            path = wheels / row["file"]
            require(digest(path) == row["sha256"], "Downloaded hash mismatch")
            row["size"] = path.stat().st_size
        for row in [r for r in rows if r["kind"] == "sdist"]:
            build_env = (env if row["name"] == "cryptography" else os.environ).copy()
            target_dir = root / ("target-" + row["name"])
            require(not target_dir.exists(), "Unexpected Cargo output directory")
            build_env["CARGO_TARGET_DIR"] = str(target_dir)
            path = wheels / row["file"]
            # Cargo uses package IDs in its references. Keep the local source location
            # fixed across hosts, inside this job's fresh private build directory.
            extraction = None
            if row["name"] == "cryptography":
                from fixed_gate import EPOCH, CRYPTO_SOURCE, HOME
                require(Path(build_env["CARGO_HOME"]) == HOME and HOME.is_dir()
                        and HOME.parent.resolve(strict=True) == HOME.parent
                        and not CRYPTO_SOURCE.exists() and not CRYPTO_SOURCE.is_symlink(),
                        "Unexpected cryptography workspace")
                require(shutil.disk_usage(HOME.parent).free > 1024**3, "Insufficient scratch space")
                extraction = CRYPTO_SOURCE
                build_env["SOURCE_DATE_EPOCH"] = str(EPOCH)
            built = wheel_build(path, wheels, row["name"], row["version"], isolated, built_wheels,
                                build_env, extraction=extraction)
            from fixed_build import measure
            require(target_dir.is_dir() and not target_dir.is_symlink(), "Missing independent Cargo build")
            native_evidence["extensions"][row["name"]] = measure(wheels / built["file"], row["name"])
            if extraction is not None:
                from delta_sbom import read_wheel
                require(extraction.resolve(strict=True) == extraction and "SOURCE_DATE_EPOCH" not in os.environ,
                        "Changed extraction path or leaked epoch")
                native_evidence["cyclonedx"] = read_wheel(wheels / built["file"], extraction, EPOCH)
            require(digest(path) == row["sha256"], "Changed source archive")
            built["source_sha256"] = row["sha256"]
            rows.append(built)

        source = root / "application"
        source.mkdir()
        tracked = subprocess.check_output([
            "git", "ls-files", "-z", "--", "pyproject.toml", "README.md", "LICENSE", "pint_live",
        ]).decode("utf-8").rstrip("\0").split("\0")
        manifest = {}
        for rel in tracked:
            path = Path(rel)
            require(path.is_file() and not path.is_symlink(), "Unexpected application input")
            (source / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, source / path)
            manifest[rel] = digest(source / path)
        project = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))
        app = wheel_build(source, wheels, "pint-live", project["project"]["version"],
                          isolated, built_wheels)
        app["source_manifest_sha256"] = hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        rows.append(app)

        report = root / "install.json"
        ready = {r["name"]: r for r in rows if r["kind"] != "sdist"}
        pins(lock, ready.values())
        print(f"Installing {len(ready)} measured wheels without an index", flush=True)
        pip("install", "--ignore-installed", "--no-index", "--only-binary=:all:", "--require-hashes",
            "--report", report, "--find-links", wheels, "-r", lock)
        pip("check")
        evidence = verify_install(report, wheels, ready)
        return dict(**evidence, inputs=rows, pip=metadata.version("pip"), pip_check=True,
                    source_manifest=manifest, build_system=project["build-system"],
                    isolated=isolated, built_wheels=built_wheels,
                    scope="Application wheels, packaging tools and isolated PEP 517 backend wheels.")
