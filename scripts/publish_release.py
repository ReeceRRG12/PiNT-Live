"""Publish only a new release from the three builds of one pinned commit."""

import json
import re
import subprocess
import sys
from pathlib import Path

from scripts.build_release import package_version


def _gh(*args):
    return subprocess.run(["gh", *args], text=True, check=True, stdout=subprocess.PIPE).stdout


def release_copy(tag):
    """Publish the reviewed section of the tagged release notes with the new draft."""
    notes = (Path(__file__).resolve().parents[1] / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    for section in notes.split("\n---\n"):
        heading, _, body = section.strip().partition("\n")
        if heading.startswith(f"## {tag} ") and body.strip():
            if "Local candidate" in heading:
                raise ValueError("Release notes are still marked local")
            base = f"https://github.com/ReeceRRG12/PiNT-Live/blob/{tag}/"
            body = re.sub(r"\]\((docs/|scripts/)", lambda m: "](" + base + m[1], body)
            return "PiNT Live " + heading[3:], body.strip()
    raise ValueError("Missing reviewed release notes")


def publish(tag, commit, folder):
    package_version(tag)
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Missing or invalid source commit")
    expected = {f"PiNT-Live-{tag}-{target}.{ext}"
                for target, suffix in (("Windows-x64", "exe"), ("macOS-Intel", "dmg"),
                                       ("macOS-Apple-Silicon", "dmg"))
                for ext in (suffix, "sha256.txt")}
    files = sorted(folder.iterdir())
    if {f.name for f in files} != expected or not all(f.is_file() and not f.is_symlink() for f in files):
        raise ValueError("Unexpected release assets")

    def check_tag():
        ref = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/git/ref/tags/{tag}"))["object"]
        if ref["type"] == "tag":
            ref = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/git/tags/{ref['sha']}"))["object"]
        if ref["type"] != "commit" or ref["sha"] != commit:
            raise ValueError("Release tag differs from the tested commit")

    # A failed list or tag lookup must stop publication, never imply absence.
    def matches():
        pages = json.loads(_gh("api", "--paginate", "--slurp", "repos/{owner}/{repo}/releases?per_page=100"))
        if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
            raise ValueError("Could not verify release list")
        return [record for page in pages for record in page if record["tag_name"] == tag]

    check_tag()
    if matches():
        raise ValueError("Never reuse an existing release or draft")

    # Attaching the files during creation avoids any independent overwrite path.
    flags = ["--prerelease"] if "-" in tag else []
    title, notes = release_copy(tag)
    _gh("release", "create", tag, "--verify-tag", "--draft", "--target", commit,
        "--title", title, "--notes", notes, *flags, *(str(f) for f in files))
    draft, = matches()
    assets = draft["assets"]
    if (draft["draft"] is not True or len(assets) != len(expected)
            or {a["name"]: a["size"] for a in assets} != {f.name: f.stat().st_size for f in files}):
        raise ValueError("Incomplete or unexpected draft. Publication stopped")
    check_tag()
    release_id = int(draft["id"])
    path = f"repos/{{owner}}/{{repo}}/releases/{release_id}"
    current = json.loads(_gh("api", path))
    if current["draft"] is not True or current["tag_name"] != tag:
        raise ValueError("Draft changed. Publication stopped")
    _gh("api", "--method", "PATCH", path, "-F", "draft=false", "-f",
        "make_latest=false" if flags else "make_latest=true")


if __name__ == "__main__":
    publish(sys.argv[1], sys.argv[2], Path("release"))
