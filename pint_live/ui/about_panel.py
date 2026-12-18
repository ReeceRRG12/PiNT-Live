"""
PiNT Live — About panel.

Shown when the user clicks the About nav button in the sidebar.
"""

import webbrowser
import customtkinter as ctk

from pint_live.ui import theme
from pint_live.ui import assets


class AboutPanel(ctk.CTkFrame):
    """
    Centred about screen with version, update controls and project links.
    """

    def __init__(self, master, **kwargs):
        kwargs.setdefault("fg_color", theme.BG)
        super().__init__(master, **kwargs)
        self.on_check = lambda: None
        self.on_auto_change = lambda enabled: None
        self._build()

    def _build(self) -> None:
        # Centre everything in the frame
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.place(relx=0.5, rely=0.5, anchor="center")

        self._add_logo(container)
        self._add_title(container)
        self._add_version(container)
        self._add_updates(container)
        self._add_description(container)
        theme.separator(container, padx=20, pady=10)
        self._add_credits(container)
        self._add_footer(container)

    def _add_logo(self, parent) -> None:
        logo = assets.load_image_fit_width("PiNT_InAppLogo.png", width=210)
        if logo:
            ctk.CTkLabel(
                parent, image=logo, text="", fg_color="transparent"
            ).pack(pady=(0, 10))
        else:
            # Fallback text if the image file hasn't been added yet
            ctk.CTkLabel(
                parent,
                text="PiNT Live",
                fg_color="transparent",
                text_color=theme.ACCENT,
                font=theme.font_heading(22),
            ).pack(pady=(0, 10))

    def _add_title(self, parent) -> None:
        ctk.CTkLabel(
            parent,
            text="PiNT Live — Pi Network Tools, Live",
            fg_color="transparent",
            text_color=theme.ACCENT,
            font=theme.font_heading(16),
        ).pack()

    def _add_version(self, parent) -> None:
        from pint_live import __version__
        ctk.CTkLabel(
            parent,
            text=f"Installed version {__version__}",
            fg_color="transparent",
            text_color=theme.TEXT_MUTED,
            font=theme.font_body(12),
        ).pack(pady=(3, 0))

    def _add_updates(self, parent) -> None:
        panel = ctk.CTkFrame(parent, fg_color=theme.PANEL_BG, corner_radius=theme.CORNER_R)
        panel.pack(fill="x", pady=(10, 16))
        controls = ctk.CTkFrame(panel, fg_color="transparent")
        controls.pack(padx=18, pady=(14, 4))
        self._check_button = ctk.CTkButton(
            controls, text="Check for updates", height=36, width=158,
            font=theme.font_bold(13), fg_color=theme.POLL_BTN_BG,
            hover_color=theme.POLL_BTN_HOVER, command=lambda: self.on_check(),
        )
        self._check_button.pack(side="left", padx=(0, 22))
        self._automatic = ctk.CTkCheckBox(
            controls, text="Check automatically on launch", font=theme.font_body(13),
            text_color=theme.TEXT_PRIMARY, fg_color=theme.POLL_BTN_BG,
            hover_color=theme.POLL_BTN_HOVER, checkbox_width=20, checkbox_height=20,
            command=lambda: self.on_auto_change(bool(self._automatic.get())),
        )
        self._automatic.pack(side="left")
        self._check_status = ctk.CTkLabel(
            panel, text="", width=450, wraplength=440, text_color=theme.TEXT_MUTED,
            font=theme.font_body(12),
        )
        self._check_status.pack(padx=12, pady=(0, 8))
        self.set_check_status("", False)

    def set_automatic(self, enabled: bool) -> None:
        if enabled:
            self._automatic.select()
        else:
            self._automatic.deselect()

    def set_check_status(self, message: str, busy: bool) -> None:
        self._check_button.configure(state="disabled" if busy else "normal")
        self._check_status.configure(text=message or "Stable releases from GitHub. Downloads are optional.")

    def _add_description(self, parent) -> None:
        ctk.CTkLabel(
            parent,
            text=(
                "Network documentation for Ruckus, Cisco IOS, and HP/Aruba switches.\n"
                "Connect to your devices and export clear Excel workbooks\n"
                "with VLAN assignments, MAC addresses, and port states."
            ),
            fg_color="transparent",
            text_color=theme.TEXT_PRIMARY,
            font=theme.font_body(13),
            wraplength=510,
            justify="center",
        ).pack()

    def _add_credits(self, parent) -> None:
        ctk.CTkLabel(
            parent,
            text="Built by Reece Rainer",
            fg_color="transparent",
            text_color=theme.TEXT_MUTED,
            font=theme.font_body(12),
        ).pack()

        links = [
            ("reece@pinetworktools.com",       "mailto:reece@pinetworktools.com"),
            ("github.com/ReeceRRG12/PiNT-Live","https://github.com/ReeceRRG12/PiNT-Live"),
        ]
        for text, url in links:
            lbl = ctk.CTkLabel(
                parent,
                text=text,
                fg_color="transparent",
                text_color=theme.ACCENT,
                font=theme.font_link(12),
                cursor="hand2",
            )
            lbl.pack(pady=3)
            lbl.bind("<Button-1>", lambda _, u=url: webbrowser.open(u))

    def _add_footer(self, parent) -> None:
        ctk.CTkLabel(
            parent,
            text="Fully Open Source — Built with ❤️ for the networking community",
            fg_color="transparent",
            text_color=theme.TEXT_DIM,
            font=theme.font_body(11),
        ).pack(pady=(14, 0))
