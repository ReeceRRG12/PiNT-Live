"""Stable desktop releases from PiNT Live's public GitHub repository."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import ssl
import sys
import sysconfig
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPResponse
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit

from pint_live import __version__
from pint_live.update_origin import mark_download

_REPO = "ReeceRRG12/PiNT-Live"
_RELEASES = f"https://api.github.com/repos/{_REPO}/releases?per_page=100"
_DOWNLOAD = f"https://github.com/{_REPO}/releases/download/"
_VERSION = r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})"
_MISMATCH = "The update failed its size or SHA-256 check. No file was saved."


class UpdateError(Exception):
    """Message suitable for the update UI. Do not show raw network errors."""


class Cancelled(Exception):
    """The user stopped a download before publication."""


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    filename: str
    size: int
    digest: str | None

    @property
    def url(self) -> str:
        return f"{_DOWNLOAD}v{self.version}/{self.filename}"


def _translated_mac() -> bool:
    """An Intel build running under Rosetta can upgrade to native arm64."""
    translated = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(translated))
    result = ctypes.CDLL(None).sysctlbyname(
        b"sysctl.proc_translated", ctypes.byref(translated), ctypes.byref(size), None, 0,
    )
    return result == 0 and translated.value == 1


def desktop_target() -> str:
    machine = platform.machine().lower()
    system = platform.system()
    # Windows may report the host CPU or the emulated CPU. Match the
    # running interpreter's binary format, which also determines the frozen EXE.
    if system == "Windows" and sysconfig.get_platform() == "win-amd64":
        return "Windows-x64.exe"
    if system == "Darwin":
        if machine in {"arm64", "aarch64"} or (machine == "x86_64" and _translated_mac()):
            return "macOS-Apple-Silicon.dmg"
        if machine == "x86_64":
            return "macOS-Intel.dmg"
    raise UpdateError("No desktop update is available for this operating system and processor.")


def _asset(assets: list, tag: str, name: str) -> dict:
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    if len(matches) == 1:
        asset = matches[0]
        if (asset.get("state") == "uploaded"
                and asset.get("browser_download_url") == f"{_DOWNLOAD}{tag}/{name}"):
            return asset
    raise UpdateError("The release is missing a trusted package or checksum for this computer.")


def select_release(releases: list, installed: str, target: str) -> Release | None:
    # Older beta tags have been marked as full releases on GitHub. Never rely
    # on /latest alone. Compare numerically, including the build script's PEP 440 suffixes.
    local = re.fullmatch(_VERSION + r"((?:a|b|rc)[0-9]+)?", installed)
    if not local:
        raise UpdateError("Unable to determine the installed version.")
    current = tuple(map(int, local.groups()[:3]))
    candidates = {}
    for item in releases:
        if not isinstance(item, dict) or item.get("draft") is not False or item.get("prerelease") is not False:
            continue
        match = re.fullmatch("v" + _VERSION, str(item.get("tag_name")))
        if match:
            candidates[tuple(map(int, match.groups()))] = item
    if not candidates:
        return None
    newest = max(candidates)
    if newest < current or (newest == current and not local[4]):
        return None

    item = candidates[newest]
    tag = item["tag_name"]
    assets = item.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("GitHub returned incomplete release details.")
    filename = f"PiNT-Live-{tag}-{target}"
    binary = _asset(assets, tag, filename)
    _asset(assets, tag, Path(filename).with_suffix(".sha256.txt").name)
    size, digest = binary.get("size"), binary.get("digest")
    if type(size) is not int or not 0 < size <= 512 * 1024 * 1024:
        raise UpdateError("The published update size is invalid.")
    if digest is not None and not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", str(digest)):
        raise UpdateError("The published update digest is invalid.")
    notes = item.get("body")
    notes = notes.encode("utf-8", "replace").decode().replace("\x00", "") if isinstance(notes, str) else ""
    return Release(tag[1:], notes, filename, size, digest[7:].lower() if digest else None)


def _tls_context() -> ssl.SSLContext:
    # A frozen Mac may not have the Python build host's OpenSSL CA directory.
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    return ssl.create_default_context()


@contextmanager
def _get(url: str) -> Iterator[HTTPResponse]:
    """Use HTTPS only. Permit one GitHub asset redirect, never an API redirect."""
    if url != _RELEASES and not url.startswith(_DOWNLOAD):
        raise UpdateError("Untrusted update address.")
    context = _tls_context()
    for attempt in range(2):
        parts = urlsplit(url)
        if attempt and (parts.scheme != "https" or parts.netloc != "release-assets.githubusercontent.com"):
            raise UpdateError("GitHub redirected the download to an untrusted address.")
        conn = HTTPSConnection(parts.netloc, timeout=10, context=context)
        try:
            path = parts.path + ("?" + parts.query if parts.query else "")
            conn.request("GET", path, headers={"User-Agent": "PiNT-Live-Updater"})
            with conn.getresponse() as response:
                if response.status == 200:
                    yield response
                    return
                if not attempt and url.startswith(_DOWNLOAD) and response.status in {301, 302, 303, 307, 308}:
                    url = response.getheader("Location", "")
                    continue
                if response.status in {403, 429}:
                    raise UpdateError("GitHub refused the request. Please try again later.")
                raise UpdateError("GitHub could not provide the requested update information.")
        finally:
            conn.close()


def check_for_updates(installed: str = __version__) -> Release | None:
    target = desktop_target()
    with _get(_RELEASES) as response:
        limit = 4 * 1024 * 1024
        raw = response.read(limit + 1)
    if len(raw) > limit:
        raise UpdateError("The release list is too large to verify.")
    releases = json.loads(raw)
    if not isinstance(releases, list):
        raise UpdateError("GitHub returned an invalid release list.")
    return select_release(releases, installed, target)


def _expected_digest(release: Release) -> str:
    with _get(release.url.rsplit(".", 1)[0] + ".sha256.txt") as response:
        checksum = response.read(1025)
    match = re.fullmatch(rb"([a-fA-F0-9]{64})  " + re.escape(release.filename.encode()) + rb"\r?\n?", checksum)
    if not match:
        raise UpdateError("The published SHA-256 file is invalid for this update.")
    expected = match[1].decode().lower()
    if release.digest and expected != release.digest:
        raise UpdateError(_MISMATCH)
    return expected


def download_update(
    release: Release, folder: Path, stop: Event, progress: Callable[[int], None],
) -> Path:
    """Stage, verify and mark in the selected folder. Never overwrite or open a package."""
    def check_cancelled() -> None:
        if stop.is_set():
            raise Cancelled

    destination = folder / release.filename
    check_cancelled()
    if destination.exists():
        raise FileExistsError
    expected = _expected_digest(release)
    check_cancelled()
    with tempfile.TemporaryDirectory(prefix=".pint-", dir=folder) as directory:
        staged = Path(directory) / "download.part"
        received = 0
        with _get(release.url) as response, staged.open("xb") as stream:
            while True:
                check_cancelled()
                chunk = response.read1(128 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > release.size:
                    raise UpdateError(_MISMATCH)
                stream.write(chunk)
                progress(received)

        check_cancelled()
        if staged.stat().st_size != release.size:
            raise UpdateError(_MISMATCH)
        digest = hashlib.sha256()
        with staged.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                check_cancelled()
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise UpdateError(_MISMATCH)
        try:
            mark_download(staged, release.url)
        except OSError as error:
            raise UpdateError("Cannot apply OS download protection. Choose a local folder.") from error
        check_cancelled()
        # An atomic hard link retains OS metadata and fails if the name is taken.
        os.link(staged, destination)
    return destination
