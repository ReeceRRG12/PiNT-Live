import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pint_live.update_origin import mark_download


URL = "https://github.com/ReeceRRG12/PiNT-Live/releases/download/v1.0.0/update.exe"
ZONE = f"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl={URL}\r\n".encode("ascii")


class DownloadOriginTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "update.part"
        self.path.write_bytes(b"test data")

    @patch("sys.platform", "win32")
    def test_windows_zone_and_source_are_verified(self):
        with patch("pint_live.update_origin.Path") as path:
            zone = path.return_value
            zone.read_bytes.return_value = ZONE
            mark_download(self.path, URL)
            path.assert_called_once_with(f"{self.path}:Zone.Identifier")
            zone.open.assert_called_once_with("xb")
            zone.open.return_value.__enter__.return_value.write.assert_called_once_with(ZONE)
            zone.read_bytes.return_value = b""
            with self.assertRaises(OSError):
                mark_download(self.path, URL)
            zone.open.side_effect = PermissionError()
            with self.assertRaises(OSError):
                mark_download(self.path, URL)

    @patch("sys.platform", "win32")
    def test_source_cannot_insert_another_zone(self):
        with self.assertRaises(OSError):
            mark_download(self.path, URL + "\r\nZoneId=0")

    @unittest.skipUnless(sys.platform in {"darwin", "win32"}, "Requires a desktop release OS")
    def test_native_mark_survives_publication_without_altering_payload(self):
        mark_download(self.path, URL)
        published = self.path.with_suffix(".dmg" if sys.platform == "darwin" else ".exe")
        os.link(self.path, published)
        self.path.unlink()
        self.assertEqual(published.read_bytes(), b"test data")
        with self.assertRaises(OSError):
            mark_download(published, URL)  # Existing metadata must be preserved.
        if sys.platform == "darwin":
            buf = ctypes.create_string_buffer(256)
            size = ctypes.CDLL(None).getxattr(
                os.fsencode(published), b"com.apple.quarantine", buf, len(buf), 0, 0,
            )
            self.assertGreater(size, 0)
            self.assertRegex(buf.value, rb"^0081;[0-9a-f]+;PiNT Live;$")
        else:
            self.assertEqual(Path(f"{published}:Zone.Identifier").read_bytes(), ZONE)

    @patch("sys.platform", "linux")
    def test_unsupported_platform_fails_closed(self):
        with self.assertRaises(OSError):
            mark_download(self.path, URL)


if __name__ == "__main__":
    unittest.main()
