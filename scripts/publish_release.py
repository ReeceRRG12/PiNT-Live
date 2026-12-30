"""Publish only a new release from the three builds of one pinned commit."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from scripts.build_release import ROOT, package_version


def _gh(*args):
    return subprocess.run(["gh", *args], text=True, check=True, stdout=subprocess.PIPE).stdout


def release_copy(tag):
    """Read exactly one reviewed section from the checked-out release notes."""
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    sections = [section.strip().partition("\n") for section in notes.split("\n---\n")
                if section.strip().startswith(f"## {tag} ")]
    if len(sections) != 1 or not sections[0][2].strip():
        raise ValueError("Missing or ambiguous reviewed release notes")
    heading, _, body = sections[0]
    if "local candidate" in heading.casefold():
        raise ValueError("Release notes are still marked local")
    base = f"https://github.com/ReeceRRG12/PiNT-Live/blob/{tag}/"
    body = re.sub(r"\]\((docs/|scripts/)", lambda m: "](" + base + m[1], body)
    return "PiNT Live " + heading[3:], body.strip()


def _check_checkout(commit):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if head != commit:
        raise ValueError("Publisher checkout differs from the tested commit")
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "scripts", "RELEASE_NOTES.md"],
                   cwd=ROOT, check=True)


def _publication_request(tag, commit):
    """Bind the existing tag push or explicit dispatch to this first run."""
    env = os.environ
    ref = env.get("GITHUB_REF", "")
    if (env.get("GITHUB_SHA") != commit or env.get("GITHUB_RUN_ATTEMPT") != "1"
            or env.get("RELEASE_TAG") != tag
            or not env.get("GH_REPO") or env["GH_REPO"] != env.get("GITHUB_REPOSITORY")):
        raise ValueError("Publication needs a fresh request for this repository and commit")
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if event.get("repository", {}).get("full_name") != env["GH_REPO"]:
        raise ValueError("Publication event is for a different repository")
    if env.get("GITHUB_EVENT_NAME") == "push":
        if (ref == event.get("ref") == f"refs/tags/{tag}" and event.get("created") is True
                and event.get("deleted") is False and event.get("forced") is False
                and re.fullmatch(r"[a-f0-9]{40}", event.get("after", ""))):
            return ref, event["after"]
    elif env.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        inputs = event.get("inputs") or {}
        if ((ref == f"refs/tags/{tag}" or ref.startswith("refs/heads/"))
                and event.get("ref") in (ref, ref.split("/", 2)[2])
                and inputs.get("tag") == tag and inputs.get("ref", "") == ""
                and (inputs.get("publish") is True or inputs.get("publish") == "true")):
            return ref, None
    raise ValueError("Expected a new tag or an explicit non-trial publication request")


def _check_refs(tag, commit, request):
    """Record the tag object as well as its peeled commit across both reads."""
    def resolve(ref):
        path = quote(ref.removeprefix("refs/"), safe="/")
        result = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/git/ref/{path}"))
        if result.get("ref") != ref:
            raise ValueError("Unexpected GitHub ref")
        return result["object"]

    workflow_ref, pushed_sha = request
    if workflow_ref.startswith("refs/heads/"):
        branch = resolve(workflow_ref)
        if branch["type"] != "commit" or branch["sha"] != commit:
            raise ValueError("Dispatch branch differs from the tested commit")
    target = resolve(f"refs/tags/{tag}")
    tag_sha = target["sha"]
    if target["type"] == "tag":
        if not re.fullmatch(r"[a-f0-9]{40}", tag_sha):
            raise ValueError("Invalid annotated tag object")
        annotated = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/git/tags/{tag_sha}"))
        if annotated["sha"] != tag_sha or annotated["tag"] != tag:
            raise ValueError("Unexpected annotated tag")
        target = annotated["object"]
    if target["type"] != "commit" or target["sha"] != commit:
        raise ValueError("Release tag differs from the tested commit")
    if pushed_sha not in (None, tag_sha, commit):
        raise ValueError("Pushed ref differs from the release tag")
    return tag_sha


def _manifest(tag, folder):
    packages = [f"PiNT-Live-{tag}-{suffix}" for suffix in
                ("Windows-x64.exe", "macOS-Intel.dmg", "macOS-Apple-Silicon.dmg")]
    checksums = {name.rsplit(".", 1)[0] + ".sha256.txt": name for name in packages}
    files = sorted(folder.iterdir())
    expected_names = set(packages).union(checksums)
    if (folder.is_symlink() or {f.name for f in files} != expected_names
            or any(f.is_symlink() or not f.is_file() or not f.stat().st_size for f in files)):
        raise ValueError("Unexpected release assets")

    # Bind each sidecar to its own package, then include the sidecar bytes too.
    manifest = {}
    for name in packages:
        file = folder / name
        digest = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        manifest[name] = (file.stat().st_size, "sha256:" + digest.hexdigest())
    for name, package in checksums.items():
        checksum = manifest[package][1].removeprefix("sha256:")
        expected = f"{checksum}  {package}\n".encode("ascii")
        file = folder / name
        if file.stat().st_size != len(expected) or file.read_bytes() != expected:
            raise ValueError(f"Invalid package checksum file: {name}")
        manifest[name] = (len(expected), "sha256:" + hashlib.sha256(expected).hexdigest())
    return manifest


def _matches(tag):
    # Inconclusive discovery must never be mistaken for an unused release tag.
    pages = json.loads(_gh("api", "--paginate", "--slurp", "repos/{owner}/{repo}/releases?per_page=100"))
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise ValueError("Could not verify release list")
    matches = []
    for page in pages:
        for record in page:
            if not isinstance(record, dict) or not isinstance(record.get("tag_name"), str):
                raise ValueError("Invalid release record")
            if record["tag_name"] == tag:
                matches.append(record)
    return matches


def _check_draft(draft, *, tag, commit, url, title, notes, manifest):
    """Return immutable GitHub identities only after verifying every upload."""
    def valid_id(value):
        return type(value) is int and value > 0

    if (not isinstance(draft, dict) or not valid_id(draft.get("id")) or draft.get("draft") is not True
            or draft.get("prerelease") is not ("-" in tag) or draft.get("published_at", False) is not None
            or draft.get("tag_name") != tag or draft.get("target_commitish") != commit
            or draft.get("html_url") != url
            or draft.get("name") != title or draft.get("body") != notes):
        raise ValueError("Draft release metadata differs from the reviewed release")
    assets = draft.get("assets")
    if not isinstance(assets, list) or len(assets) != len(manifest):
        raise ValueError("Incomplete or unexpected draft uploads")
    ids = {}
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError("Invalid draft asset")
        name = asset.get("name")
        if (name not in manifest or name in ids or not valid_id(asset.get("id"))
                or asset["id"] in ids.values() or asset.get("state") != "uploaded"
                or type(asset.get("size")) is not int
                or (asset["size"], asset.get("digest")) != manifest[name]):
            raise ValueError("Invalid draft asset or SHA-256 digest")
        ids[name] = asset["id"]
    return draft["id"], ids


def publish(tag, commit, folder):
    package_version(tag)
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Missing or invalid source commit")
    manifest = _manifest(tag, folder)
    request = _publication_request(tag, commit)
    _check_checkout(commit)
    title, notes = release_copy(tag)
    original_tag = _check_refs(tag, commit, request)
    if _matches(tag):
        raise ValueError("Never reuse an existing release or draft")

    # Attach files during creation. Never replace an upload or resume a draft.
    flags = ["--prerelease"] if "-" in tag else []
    url = _gh("release", "create", tag, "--verify-tag", "--draft", "--target", commit,
              "--title", title, "--notes", notes, *flags,
              *(str(folder / name) for name in sorted(manifest))).strip()
    if not url.startswith(f"https://github.com/{os.environ['GH_REPO']}/releases/") or "\n" in url:
        raise ValueError("Could not identify the newly created GitHub draft")
    expected = dict(tag=tag, commit=commit, url=url, title=title, notes=notes, manifest=manifest)
    draft, = _matches(tag)
    identity = _check_draft(draft, **expected)
    path = f"repos/{{owner}}/{{repo}}/releases/{identity[0]}"

    # Compare with the original inputs, never with data derived from the draft.
    _check_checkout(commit)
    if (_publication_request(tag, commit) != request
            or _check_refs(tag, commit, request) != original_tag):
        raise ValueError("Publication request or release ref changed")
    current = json.loads(_gh("api", path))
    if _check_draft(current, **expected) != identity:
        raise ValueError("Draft or uploads were replaced")
    _gh("api", "--method", "PATCH", path, "-F", "draft=false", "-f",
        "make_latest=false" if flags else "make_latest=true")


if __name__ == "__main__":
    publish(sys.argv[1], sys.argv[2], Path("release"))
