"""Intel trial only. Sort the PyInstaller scratch library before collection and signing."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

# Both fixed-path builds in run 52830860208 yielded this sorted projection.
BASELINE = 52830860208
SPEC_SHA = "d73375f9fe989e31c0fc7ed165c0334f92d749b2e5474a19994762bfe632e6c8"
SORTED_SHA = "a199f03a0fcf489f30631dfbd7e2cf7f5ef02b8bad7b78409b321ff64e2cc575"
MEMBERS_SHA = "c788bef5491d4371a07789dc6e059bd6b1225a8c146e69bfce0241018fb24082"
ORDER_SHA = "f73c19705e7702a5432bbe5d7047bef5da3b65031462599a542ae3c6fc0e11e0"
COUNT = 155
SIZE = 1333525
NAME = "base_library.zip"
TRIAL_SPEC = "PiNT_Live_ordered.spec"


def check(ok):
    if not ok:
        raise ValueError("Unexpected trial library or packaging inputs")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def manifest(rows):
    return sha(json.dumps(sorted(rows), separators=(",", ":")).encode())


def render(names, payloads):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name in names:
            archive.writestr(zipfile.ZipInfo(name), payloads[name])
    return buf.getvalue()


def ordered(raw):
    check(len(raw) == SIZE)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        rows = archive.infolist()
        check(len(rows) == COUNT and sum(i.file_size for i in rows) <= SIZE)
        data = {}
        for i in rows:
            name = i.filename
            check(name.endswith(".pyc") and name not in data and 0 < len(name) < 1024
                  and i.compress_type == zipfile.ZIP_STORED and i.file_size == i.compress_size)
            data[name] = archive.read(i)
    members = manifest((k, sha(v)) for k, v in data.items())
    # Reject metadata drift. An exact replay proves that only order needs changing.
    check(members == MEMBERS_SHA and render(data, data) == raw)
    names = sorted(data)
    result = render(names, data)
    check(sha(result) == SORTED_SHA and len(result) == SIZE)
    index = {name: n for n, name in enumerate(names)}
    return result, dict(baseline=BASELINE, sha256=sha(raw), manifest_sha256=members,
                        order=[index[k] for k in data], order_sha256=sha("\n".join(data).encode()),
                        exact_replay=True, sorted_sha256=sha(result))


def prepare(datas, root):
    # Operate on a single new Analysis output, never on a signed app or installed runtime.
    (entry,) = [item for item in datas if item[0] == NAME]
    path = Path(entry[1])
    build = root / "build"
    check(entry[2] == "DATA" and path == build / Path(TRIAL_SPEC).stem / NAME
          and path.resolve(strict=True) == path and path.is_file()
          and path.stat().st_size == SIZE and path.stat().st_nlink == 1)
    check(shutil.disk_usage(build).free > 128 * 1024**2)
    raw = path.read_bytes()
    result, evidence = ordered(raw)
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        temp = Path(work) / NAME
        temp.write_bytes(result)
        check(path.read_bytes() == raw and temp.read_bytes() == result)
        os.replace(temp, path)
    check(sha(path.read_bytes()) == SORTED_SHA)
    with (build / "zip-input.json").open("x", encoding="ascii") as f:
        json.dump(evidence, f, sort_keys=True)


def trial_spec(source):
    check(sha(source) == SPEC_SHA)
    anchor = b"pyz = PYZ(a.pure)"
    check(source.count(anchor) == 1)
    insert = b'runpy.run_path(str(root.parent / "trial/scripts/ordered_library.py"))["prepare"](a.datas, root)\n'
    return source.replace(anchor, insert + anchor)


def build():
    root = Path.cwd()
    check(root.name in ("product-A", "product-B")
          and Path(__file__).resolve() == root.parent / "trial/scripts/ordered_library.py")
    spec = importlib.util.spec_from_file_location("product_build", root / "scripts/build_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original = module.run
    calls = []

    def run(*args):
        if args != (sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", "PiNT_Live.spec"):
            return original(*args)
        check(not calls)
        calls.append(True)
        variant = root / TRIAL_SPEC
        data = trial_spec((root / "PiNT_Live.spec").read_bytes())
        with variant.open("xb") as f:
            f.write(data)
        try:
            original(*args[:-1], TRIAL_SPEC)
        finally:
            check(variant.read_bytes() == data)
            variant.unlink()

    module.run = run
    module.build("v2.1.3")
    check(len(calls) == 1 and (root / "build/zip-input.json").is_file())


if __name__ == "__main__":
    build()
