import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from pint_live.ui import assets
from pint_live.ui.scale_manager import initial_window


class _Screen:
    def __init__(self, width, height, scale=1):
        self.width, self.height, self.scale = width, height, scale

    def winfo_screenwidth(self):
        return self.width

    def winfo_screenheight(self):
        return self.height

    def _reverse_window_scaling(self, value):
        return int(value / self.scale)

    def _apply_window_scaling(self, value):
        return int(value * self.scale)


class WindowSizingTests(unittest.TestCase):
    def _on_windows(self, usable, scale):
        """Open on a Windows screen with this usable area, in real pixels."""
        def report(action, _, area, __):
            self.assertEqual(action, 0x30)
            area._obj.left, area._obj.top, area._obj.right, area._obj.bottom = usable

        user32 = Mock()
        user32.SystemParametersInfoW.side_effect = report
        tk_screen = _Screen(int(1920 / scale), int(1080 / scale), scale)    # what Tk says, already scaled
        with patch.object(sys, "platform", "win32"), \
                patch.object(ctypes, "windll", Mock(user32=user32), create=True):
            return initial_window(tk_screen)

    def test_mac_window_fits_the_screen_and_macos_places_it(self):
        for screen, expected in (
            ((1920, 1080), (1570, 820, "")),
            ((1512, 982), (1448, 820, "")),
            ((1280, 800), (1216, 704, "")),
        ):
            with self.subTest(screen), patch.object(sys, "platform", "darwin"):
                self.assertEqual(initial_window(_Screen(*screen)), expected)

    def test_windows_scaling_is_applied_once_and_the_window_stays_on_screen(self):
        for usable, scale, expected in (
            ((0, 0, 1920, 1032), 1, (1570, 820, "+175+90")),
            ((0, 0, 3840, 2064), 2, (1570, 820, "+350+180")),   # the same screen at 200%
            ((0, 0, 1920, 1020), 1.25, (1472, 768, "+40+10")),
            ((0, 0, 1920, 1008), 1.5, (1216, 624, "+48+12")),
            ((0, 48, 1920, 1080), 1, (1570, 820, "+175+138")),  # taskbar at the top
            ((62, 0, 1920, 1080), 1, (1570, 820, "+206+114")),  # taskbar on the left
        ):
            with self.subTest(usable=usable, scale=scale):
                self.assertEqual(self._on_windows(usable, scale), expected)


class AssetTests(unittest.TestCase):
    def test_shipped_logo_is_available_without_freezing(self):
        self.assertTrue(assets.asset_path("PiNT_InAppLogo.png").is_file())
        self.assertIsNotNone(assets.load_image_fit_width("PiNT_InAppLogo.png", 240))

    def test_retina_image_keeps_source_pixels_and_logical_aspect_ratio(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "assets"
            folder.mkdir()
            Image.new("RGBA", (600, 240)).save(folder / "logo.png")
            with patch.object(assets, "base_path", return_value=directory):
                fit = assets.load_image_fit_width("logo.png", 150)
                exact = assets.load_image("logo.png", (100, 40))
        self.assertEqual(fit.cget("size"), (150, 60))
        self.assertEqual(exact.cget("size"), (100, 40))
        for image in (fit, exact):
            self.assertEqual(image.cget("light_image").size, (600, 240))
            self.assertEqual(image.cget("dark_image").size, (600, 240))

    def test_current_bundle_preferred_and_legacy_layout_still_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            package = bundle / "pint_live" / "ui"
            for folder in (package / "assets", bundle / "assets"):
                folder.mkdir(parents=True)
                Image.new("RGBA", (12, 8)).save(folder / "logo.png")
            with (
                patch.object(assets, "__file__", str(package / "assets.py")),
                patch.object(sys, "_MEIPASS", directory, create=True),
            ):
                self.assertEqual(assets.asset_path("logo.png"), (package / "assets" / "logo.png").resolve())
                (package / "assets" / "logo.png").unlink()
                self.assertEqual(assets.asset_path("logo.png"), bundle / "assets" / "logo.png")
                self.assertIsNotNone(assets.load_image_fit_width("logo.png", 6))

    def test_missing_and_invalid_images_allow_text_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "assets"
            folder.mkdir()
            (folder / "invalid.png").write_text("not an image")
            with patch.object(assets, "base_path", return_value=directory):
                self.assertIsNone(assets.load_image("missing.png", (20, 20)))
                self.assertIsNone(assets.load_image_fit_width("invalid.png", 20))


if __name__ == "__main__":
    unittest.main()
