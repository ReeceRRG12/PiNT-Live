"""Exercise release selection and download staging offline, without Tk."""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import call, patch

from pint_live import updates


TARGET = "Windows-x64.exe"
BASE = "https://github.com/ReeceRRG12/PiNT-Live/releases/download"
PAYLOAD = b"binary fixture" * 12000
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()


def _release(tag="v0.10.0", **fields):
    assets = []
    for target in (TARGET, "macOS-Apple-Silicon.dmg", "macOS-Intel.dmg"):
        name = f"PiNT-Live-{tag}-{target}"
        for filename in (name, Path(name).with_suffix(".sha256.txt").name):
            assets.append({
                "name": filename, "state": "uploaded",
                "browser_download_url": f"{BASE}/{tag}/{filename}",
            })
        assets[-2].update(size=len(PAYLOAD), digest=f"sha256:{SHA256}")
    return {
        "tag_name": tag, "draft": False, "prerelease": False,
        "body": "Release notes", "assets": assets, **fields,
    }


class ReleaseTests(unittest.TestCase):
    def test_numeric_order_and_strict_stable_tags_even_when_beta_is_marked_latest(self):
        releases = [
            _release("v1.0.0-beta.1"), _release("v2.0.0", draft=True),
            _release("v3.0.0", prerelease=True), _release("v4.0.0", draft=None),
            _release("v5.0.0-rc.1"), _release("v6.0.0-alpha.1"),
            _release(), _release("v0.9.9"),
        ]
        result = updates.select_release(releases, "0.9.0", TARGET)
        self.assertEqual((result.version, result.notes), ("0.10.0", "Release notes"))
        for installed in ("0.10.0", "0.10.1", "0.11.0b2"):
            self.assertIsNone(updates.select_release(releases, installed, TARGET))
        for installed in ("0.10.0a1", "0.10.0b5", "0.10.0rc2"):
            self.assertEqual(updates.select_release(releases, installed, TARGET), result)
        with self.assertRaises(updates.UpdateError):
            updates.select_release(releases, "unknown", TARGET)

    def test_platform_selects_exact_release_package(self):
        for system, machine, translated, target in (
            ("Windows", "AMD64", False, TARGET),
            ("Windows", "x86_64", False, TARGET),
            ("Windows", "ARM64", False, TARGET),  # An emulated x64 process
            ("Darwin", "arm64", False, "macOS-Apple-Silicon.dmg"),
            ("Darwin", "x86_64", True, "macOS-Apple-Silicon.dmg"),
            ("Darwin", "x86_64", False, "macOS-Intel.dmg"),
        ):
            with (
                self.subTest(system=system, machine=machine, translated=translated),
                patch("platform.system", return_value=system),
                patch("platform.machine", return_value=machine),
                patch("sysconfig.get_platform", return_value="win-amd64"),
                patch.object(updates, "_translated_mac", return_value=translated),
                patch.object(updates, "_get", return_value=io.BytesIO(json.dumps([_release()]).encode())),
            ):
                release = updates.check_for_updates("0.7.0")
                self.assertEqual(release.url, f"{BASE}/v0.10.0/PiNT-Live-v0.10.0-{target}")

    def test_unsupported_targets_make_no_request(self):
        for system, machine in (("Linux", "x86_64"), ("Windows", "ARM64"), ("Darwin", "i386")):
            with (
                patch("platform.system", return_value=system),
                patch("platform.machine", return_value=machine),
                patch("sysconfig.get_platform", return_value="win-arm64"),
                patch.object(updates, "_get") as request,
                self.assertRaises(updates.UpdateError),
            ):
                updates.check_for_updates()
            request.assert_not_called()

    def test_missing_duplicate_wrong_or_untrusted_assets_fail_closed(self):
        binary, checksum, *_ = _release()["assets"]
        for assets in (
            [binary], [checksum], [binary, checksum, binary], [binary, checksum, checksum],
            [dict(binary, state="new"), checksum],
            [dict(binary, browser_download_url="https://github.com/other/repo"), checksum],
            [binary, dict(checksum, browser_download_url="http://example.org")],
            [dict(binary, digest="sha256:bad"), checksum],
            [dict(binary, size=False), checksum], [dict(binary, size=-1), checksum],
            [dict(binary, size=2**40), checksum],
        ):
            with self.subTest(assets=assets), self.assertRaises(updates.UpdateError):
                updates.select_release([_release(assets=assets)], "0.7.0", TARGET)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.release = updates.select_release([_release()], "0.7.0", TARGET)
        self.final = self.folder / self.release.filename
        self.checksum = f"{SHA256}  {self.final.name}\n".encode()
        self.stop = Event()
        self.progress = []
        marker = patch.object(updates, "mark_download")
        self.mark = marker.start()
        self.addCleanup(marker.stop)

    def _download(self, data=PAYLOAD, checksum=None, progress=None):
        responses = [io.BytesIO(self.checksum if checksum is None else checksum), io.BytesIO(data)]
        with patch.object(updates, "_get", side_effect=responses) as self.request:
            return updates.download_update(
                self.release, self.folder, self.stop, progress or self.progress.append,
            )

    def test_success_verifies_and_marks_before_exposing_the_file(self):
        def mark(path, url):
            self.assertFalse(self.final.exists())
            self.assertEqual(path.read_bytes(), PAYLOAD)
            self.assertEqual(url, self.release.url)

        self.mark.side_effect = mark
        self.assertEqual(self._download(), self.final)
        self.mark.assert_called_once()
        self.assertEqual(self.request.call_args_list, [
            call(f"{BASE}/v0.10.0/PiNT-Live-v0.10.0-Windows-x64.sha256.txt"),
            call(self.release.url),
        ])
        self.assertGreater(len(self.progress), 1)
        self.assertEqual(self.progress, sorted(set(self.progress)))
        self.assertEqual(self.progress[-1], len(PAYLOAD))
        self.assertEqual(list(self.folder.iterdir()), [self.final])
        self.assertEqual(self.final.read_bytes(), PAYLOAD)

    def test_bad_checksum_filename_extra_lines_or_github_disagreement_stop_before_binary(self):
        for checksum in (
            b"", self.checksum.replace(b".exe", b".dmg"), self.checksum * 2,
            self.checksum.replace(SHA256.encode(), b"0" * 64),
        ):
            with self.subTest(checksum=checksum), self.assertRaises(updates.UpdateError):
                self._download(checksum=checksum)
            self.request.assert_called_once()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_truncated_oversized_and_same_size_corrupt_downloads_leave_no_files(self):
        for data in (PAYLOAD[:-1], PAYLOAD + b"!", b"!" + PAYLOAD[1:]):
            with self.assertRaises(updates.UpdateError):
                self._download(data=data)
            self.mark.assert_not_called()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_published_checksum_is_enforced_when_github_digest_is_absent(self):
        item = _release()
        del item["assets"][0]["digest"]
        self.release = updates.select_release([item], "0.7.0", TARGET)
        with self.assertRaises(updates.UpdateError):
            self._download(data=b"!" + PAYLOAD[1:])
        self.mark.assert_not_called()
        self.assertEqual(self._download(checksum=self.checksum.rstrip() + b"\r\n"), self.final)

    def test_cancel_before_network_mid_transfer_and_before_publication(self):
        self.stop.set()
        with self.assertRaises(updates.Cancelled):
            self._download()
        self.request.assert_not_called()
        self.stop.clear()
        with self.assertRaises(updates.Cancelled):
            self._download(progress=lambda received: self.stop.set())
        self.mark.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.stop.clear()
        self.mark.side_effect = lambda path, url: self.stop.set()
        with self.assertRaises(updates.Cancelled):
            self._download()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_failure_to_apply_os_protections_prevents_publication(self):
        self.mark.side_effect = OSError("metadata unavailable")
        with self.assertRaises(updates.UpdateError):
            self._download()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_name_taken_during_or_before_transfer_preserves_existing_data(self):
        self.mark.side_effect = lambda path, url: self.final.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self._download()
        with self.assertRaises(FileExistsError):
            self._download()
        self.request.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [self.final])
        self.assertEqual(self.final.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
