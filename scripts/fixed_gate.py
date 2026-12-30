"""Compare only evidence from the other Intel job in this exact run and attempt."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
import zipfile

PRODUCT = "95c6fdce1f33978936f5edecbb7ee6feb1b3867c"
BRANCH = "refs/heads/codex/live-native-evidence-213"
REPO = "ReeceRRG12/PiNT-Live"
HOME = Path("/private/tmp/pint-live-213-fixed/cargo")
NATIVE = {"bcrypt": "bcrypt/_bcrypt.cpython-312-darwin.so",
          "cryptography": "cryptography/hazmat/bindings/_rust.abi3.so"}
# Fix the absolute interpreter path and the complete six-record evidence from
# job A of run 52827968891, including entry hashes and the opposite-path control.
RUNTIME_SLOT = "A"
RUNTIME_ROOT_SHA256 = "87d99b01d08e55727e578dc36164548b736840d82e02a9f8885441515ff79c25"
LAUNCHER_RECORDS_SHA256 = "e758d863ec2e15bbdf0a1e0a43a0400529901e46bd0247dcfc2c2cc2578068c0"
LAUNCHERS = ("cffi", "markdown-it-py", "netmiko", "pygments", "pyserial", "textfsm")
SHA = re.compile("[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def raw_hashes(r):
    info = r["fixed"]
    expected = digest(os.fsencode(HOME))
    require(info["empty_at_creation"] is True and info["home_sha256"] == expected
            and info["resolved_sha256"] == expected, "Unexpected Cargo home")
    require(set(info["extensions"]) == NATIVE.keys(), "Unexpected extension set")
    result = {}
    for name, path in NATIVE.items():
        v = info["extensions"][name]
        require(v["file"] == path and v["cargo_occurrences"] > 0 and v["record_verified"] is True,
                "Missing extension evidence")
        require(SHA.fullmatch(v["sha256"]) and v["sha256"] == v["installed_sha256"],
                "Wheel and installed extension differ")
        wheel = r["dependencies"]["built_wheels"][name]
        members = [m for m in wheel["members"] if m["file"].endswith(".so")]
        require(len(members) == 1 and members[0]["file"] == path and
                members[0]["sha256"] == v["sha256"] and members[0]["size"] == v["size"] > 0,
                "Invalid native wheel member")
        result[name] = v["sha256"]
    return result


def packaged_hashes(r):
    inv = r["ordinary"]["inventory"]
    require(inv["complete"] and not inv["gaps"] and inv["details"]["strict_verify"]
            and inv["details"]["ad_hoc"] and r["ordinary"]["smoke"]["ok"], "Incomplete package evidence")
    result = {}
    for name, path in NATIVE.items():
        key = "Contents/Frameworks/" + path
        h = inv["files"][key]
        require(SHA.fullmatch(h) and [k for k in inv["files"] if k.endswith("/" + path)] == [key],
                "Invalid packaged extension")
        require([v["sha256"] for v in r["ordinary"]["native"] if v["file"] == Path(path).name] == [h],
                "Inconsistent app inventory")
        result[name] = h
    return result


def launcher_records(r):
    evidence = r["differences"]
    doc = evidence["records"]
    require(evidence["source_run"] == 52827968891 and doc["label"] == r["label"]
            and doc["runtime_slot"] == RUNTIME_SLOT and doc["gaps"] == [], "Incomplete RECORD evidence")
    require(set(doc["records"]) == set(LAUNCHERS) | {"cryptography"}, "Wrong RECORD set")
    rows = {name: doc["records"][name] for name in LAUNCHERS}
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(digest(canonical) == LAUNCHER_RECORDS_SHA256, "Launcher evidence differs from the fixed control")
    for row in rows.values():
        path = row["file"]
        require(row["installed_sha256"] == row["sha256"] == evidence["staged"][path]
                == r["ordinary"]["inventory"]["files"][path], "Changed packaged RECORD")
    return {name: row["sha256"] for name, row in rows.items()}


def ordered_library(r):
    baseline = runpy.run_path(str(Path(__file__).with_name("ordered_library.py")))
    inv = r["ordinary"]["inventory"]
    path = "Contents/Resources/base_library.zip"
    prefix = path + "!/"
    rows = sorted((k[len(prefix):], h) for k, h in inv["files"].items() if k.startswith(prefix))
    inputs = r["differences"]["zip_input"]
    count = baseline["COUNT"]
    expected = baseline["SORTED_SHA"]
    require(len(rows) == count and inputs["baseline"] == baseline["BASELINE"]
            and inputs["manifest_sha256"] == baseline["manifest"](rows) == baseline["MEMBERS_SHA"]
            and r["source_sha256"]["PiNT_Live.spec"] == baseline["SPEC_SHA"], "Changed ZIP inputs")
    order = inputs["order"]
    ranks = list(range(count))
    require(len(order) == count and all(type(i) is int for i in order) and sorted(order) == ranks
            and inputs["order_sha256"] == digest("\n".join(rows[i][0] for i in order).encode())
            and inputs["exact_replay"] is True and SHA.fullmatch(inputs["sha256"])
            and (order == ranks) == (inputs["sha256"] == expected), "Incomplete source ZIP evidence")
    lib = r["differences"]["library"]
    require(lib["count"] == count and lib["size"] == baseline["SIZE"]
            and lib["exact_replay"] is True and lib["order"] == ranks
            and lib["order_sha256"] == inv["parts"]["base/order"] == baseline["ORDER_SHA"]
            and lib["sha256"] == lib["sorted_sha256"] == inputs["sorted_sha256"] == expected
            and inv["files"][path] == r["differences"]["staged"][path] == expected,
            "Library differs from the fixed-path sorted projection")
    return expected


# Raw file equality is measured separately from the evidence-preservation checks.
# These controls come from both Intel receipts of run 52838524337.
EPOCH = 1798649824
CRYPTO_SOURCE = HOME.parent / "crypto-source"
REFERENCE_GRAPH = "017cdab309a0cab665a09e8ab115868952294e4be5d26819cfcf86224bb15e77"
REFERENCE_DOCUMENT = "de21ad0801cc6c95d47a42dc356e08c8faaf12199606a605bbb62c802800de39"


def cyclonedx(r, stage):
    evidence = r["fixed"]["cyclonedx"]
    wheel = r["fixed"]["extensions"]["cryptography"]["sbom"]
    members = r["dependencies"]["built_wheels"]["cryptography"]["members"]
    doc, = [m for m in members if m["file"].endswith(".cyclonedx.json")]
    require(r["source_date_epoch_set"] is False and evidence["baseline"] == 52838524337
            and evidence["epoch"] == EPOCH
            and evidence["extraction_sha256"] == digest(os.fsencode(CRYPTO_SOURCE)),
            "Unexpected generator inputs")
    require(evidence["sha256"] == wheel["sha256"] == doc["sha256"]
            and evidence["size"] == doc["size"] and SHA.fullmatch(evidence["timestamp_sha256"]),
            "Unlinked wheel SBOM")
    require(evidence["comparison_sha256"] == REFERENCE_DOCUMENT
            and evidence["graph_sha256"] == REFERENCE_GRAPH
            and wheel["components"]["count"] == 40 and wheel["dependencies"]["count"] == 41
            and [evidence[k] for k in ("declarations", "rows", "targets", "provided")] == [42, 41, 86, 0],
            "Dependency evidence differs from the verified baseline")
    if stage == "after":
        delta = r["differences"]
        app = delta["sbom"]
        groups = app["groups"]
        path = "Contents/Resources/" + doc["file"]
        require(app["unresolved"] == 0 and app["graph_sha256"] == REFERENCE_GRAPH
                and all(app[k] == v for k, v in wheel.items() if k != "native_hash_present")
                and app["sha256"] == delta["staged"][path] == r["ordinary"]["inventory"]["files"][path]
                and groups["timestamp"]["values_sha256"] == [evidence["timestamp_sha256"]]
                and groups["serial"]["count"] == int(evidence["serial_present"]),
                "Packaged SBOM differs from the measured wheel")
    return evidence["sha256"]


def image_evidence(r):
    pkg = r["ordinary"]
    inv = pkg["inventory"]
    trial = r["differences"]["images"]
    def canonical(v):
        return digest(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    require(trial["baseline"] == 52842600073 and trial["epoch"] == EPOCH and trial["verified"] is True,
            "Incomplete image trial")
    require(canonical([inv["files"], inv["links"]]) ==
            "f1ca0393dcd64518921d546365b33a071229051da4466eadb4812c9996d03cc4", "App inventory drift")
    files = {k: v for k, v in inv["files"].items() if "!/" not in k}
    content = canonical([files, inv["links"]])
    for key in ("original", "control", "fixed"):
        tree = trial[key]
        times = tree["mtime"]
        require(tree["content"] == content and tree["layout"] == trial["original"]["layout"]
                and len(times["files"]) == len(files) and len(times["links"]) == len(inv["links"])
                and all(len(times[k]) == 1 for k in ("stage_root", "app_root", "shortcut"))
                and len(times["directories"]) > 0, "Staging data drift")
    require(trial["fixed"]["modes"] == trial["control"]["modes"]
            and all(t == EPOCH * 10**9 for group in trial["fixed"]["mtime"].values() for t in group),
            "Staging timestamp or mode mismatch")
    images = trial["images"]
    require(set(images) == {"ordinary", "control", "fixed", "repeat"}, "Missing image")
    original = images["ordinary"]
    require(original["sha256"] == pkg["sha256"] and original["size"] == pkg["size"] and
            all(original["parts"][k] == inv["parts"]["dmg/" + k] for k in ("before-plist", "plist", "trailer")),
            "Original image mismatch")
    for row in images.values():
        require(SHA.fullmatch(row["sha256"]) and 512 < row["size"] <= 96 * 1024**2
                and row["plist_start"] + row["plist_size"] + row["gap_size"] + 512 == row["size"]
                and all(SHA.fullmatch(v) for v in row["fields"].values()), "Image evidence mismatch")
        if "logical" in row:
            raw = row["logical"]
            require(raw["block_size"] == 524288 and 0 < raw["size"] <= 1024**3
                    and len(raw["blocks"]) == (raw["size"] + 524287) // 524288
                    and SHA.fullmatch(raw["sha256"]) and all(SHA.fullmatch(v) for v in raw["blocks"]),
                    "Raw export evidence mismatch")
        else:
            require(row["logical_unavailable"], "Unknown raw export status")
    return canonical(trial)


def compare(a, b, stage):
    require(stage in ("before", "after") and (a["label"], b["label"]) == ("A", "B"), "Wrong pair")
    require(a["product"] == PRODUCT and a["target"] == "macOS-Intel" and a["runner"] == "macos-15-intel",
            "Wrong product or runner")
    for key in ("trial", "product", "tree", "target", "runner", "image_version", "run_id", "attempt",
                "interpreter", "source_sha256", "rust"):
        require(a[key] == b[key], "Different " + key)
    for key in ("source_manifest", "isolated", "installed", "metadata_sha256", "pip", "active"):
        require(a["dependencies"][key] == b["dependencies"][key], "Different " + key)
    require(a["runtime"]["toolchain"] == b["runtime"]["toolchain"] and a["rust"]["status"] == "observed",
            "Incomplete or changed build inputs")
    require(a["fixed"]["runtime_root_sha256"] == b["fixed"]["runtime_root_sha256"]
            == RUNTIME_ROOT_SHA256, "Unexpected Python root")
    for key in ("checkout_sha256", "source_root_sha256"):
        x, y = a["fixed"][key], b["fixed"][key]
        require(SHA.fullmatch(x) and SHA.fullmatch(y) and x != y, "Missing independent paths")
    for r in (a, b):
        require(r["tests"]["result"] == "passed" and r["tests"]["count"] == 928 and
                r["tests"]["ssh_loopback"] == 5 and r["dependencies"]["pip_check"], "Incomplete tests")
        cyclonedx(r, stage)
    require(raw_hashes(a) == raw_hashes(b), "Raw native SHA-256 mismatch")
    if stage == "after":
        require(packaged_hashes(a) == packaged_hashes(b), "Packaged native SHA-256 mismatch")
        require(launcher_records(a) == launcher_records(b), "Launcher RECORD mismatch")
        require(ordered_library(a) == ordered_library(b), "Sorted library mismatch")
        for r in (a, b):
            image_evidence(r)


def api(route):
    return subprocess.check_output(["gh", "api", "--hostname", "github.com", "repos/" + REPO + route],
                                   timeout=35, stderr=subprocess.DEVNULL)


def fetch(run, attempt, sha, stage, label):
    name = f"fixed-{stage}-{label}-{attempt}"
    deadline = time.monotonic() + 660
    while time.monotonic() < deadline:
        try:
            listing = json.loads(api(f"/actions/runs/{run}/artifacts?per_page=100"))
        except (subprocess.SubprocessError, OSError):
            time.sleep(15)
            continue
        matches = [row for row in listing["artifacts"] if row["name"] == name]
        if not matches:
            time.sleep(15)
            continue
        require(len(matches) == 1, "Duplicate peer evidence")
        row = matches[0]
        origin = row["workflow_run"]
        require(origin["id"] == run and origin["head_sha"] == sha and not row["expired"]
                and 0 < row["size_in_bytes"] < 3500000, "Unexpected peer identity")
        try:
            data = api(f"/actions/artifacts/{int(row['id'])}/zip")
        except (subprocess.SubprocessError, OSError):
            time.sleep(15)
            continue
        require(len(data) == row["size_in_bytes"] and "sha256:" + digest(data) == row["digest"],
                "Unexpected peer ZIP")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            filename = f"{stage}-{label}.json"
            require(archive.namelist() == [filename] and archive.infolist()[0].file_size < 3000000,
                    "Unexpected peer file")
            return archive.read(filename)
    raise RuntimeError("Timed out waiting for peer evidence")


def main(stage):
    env = os.environ
    label = env["REPRO_PASS"]
    require(env["GITHUB_REPOSITORY"] == REPO and env["GITHUB_REF"] == BRANCH and
            env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and label in ("A", "B")
            and stage in ("before", "after"), "Wrong job")
    run, attempt, sha = int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"]
    peer = "B" if label == "A" else "A"
    local = Path("evidence") / f"{stage}-{label}.json"
    data = {label: local.read_bytes(), peer: fetch(run, attempt, sha, stage, peer)}
    rows = {k: json.loads(v) for k, v in data.items()}
    for k, r in rows.items():
        require((r["run_id"], r["attempt"], r["trial"], r["label"], r["stage"]) ==
                (run, attempt, sha, k, stage), "Stale or relabelled evidence")
    compare(rows["A"], rows["B"], stage)
    marker = local.parent / f"passed-{label}"
    if stage == "before":
        with marker.open("x") as out:
            json.dump({k: digest(data[k]) for k in ("A", "B")}, out)
    else:
        require(json.loads(marker.read_bytes()) == {k: r["before_sha256"] for k, r in rows.items()},
                "Packaged results do not match the approved pair")
        print("Six launcher records verified", LAUNCHER_RECORDS_SHA256, flush=True)
        print("Sorted library verified", ordered_library(rows["A"]), flush=True)
        print("DMG analysis SHA-256", *(image_evidence(rows[k]) for k in "AB"), flush=True)
    print("CycloneDX SHA-256", stage, *(rows[k]["fixed"]["cyclonedx"]["sha256"] for k in "AB"), flush=True)
    print("Intel pair verified", stage, digest(data["A"]), digest(data["B"]), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
