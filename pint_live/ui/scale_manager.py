"""Choose where and how large the app opens, leaving native DPI handling to CTk.

CustomTkinter automatically scales windows and widgets on Windows and macOS.
Passing the system DPI to its custom scaling setters would apply it twice.
All application window dimensions should therefore use logical pixels.
"""

import ctypes
import sys

import customtkinter as ctk


def _usable_screen(window: ctk.CTk) -> tuple[int, int, int, int]:
    """Return the left, top, width and height available, in the pixels Tk uses for positions."""
    if sys.platform != "win32":
        return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()
    # Tk measures the screen before CTk makes the app DPI aware, so its size is already
    # scaled. Windows gives the real pixels, and leaves out the taskbar.
    from ctypes import wintypes
    area = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # SPI_GETWORKAREA
    return area.left, area.top, area.right - area.left, area.bottom - area.top


def initial_window(
    window: ctk.CTk,
    # Shows every results column, and long switch names in a comparison.
    preferred: tuple[int, int] = (1570, 820),
) -> tuple[int, int, str]:
    """Fit the initial logical size to the screen, and say where to put the window.

    The position is blank except on Windows, which starts each new window further
    from the corner, so a wide one could open partly off the screen.
    Call after constructing the CTk root, before setting its geometry.
    """
    on_windows = sys.platform == "win32"
    left, top, *available = _usable_screen(window)
    margin = (64, 48 if on_windows else 96)     # room for the title bar, and for a Mac's menu bar
    width, height = (
        max(1, min(target, window._reverse_window_scaling(pixels) - inset))
        for target, pixels, inset in zip(preferred, available, margin)
    )
    if not on_windows:
        return width, height, ""
    x = left + (available[0] - window._apply_window_scaling(width)) // 2
    y = top + (available[1] - window._apply_window_scaling(height + 32)) // 2   # 32 for the title bar
    return width, height, f"+{x}+{y}"
