"""Frozen desktop entry point, including an offline release smoke check."""

from __future__ import annotations

import json
import platform
import socket
import sys
import traceback
from pathlib import Path


def smoke_test(report_path: Path) -> int:
    """Exercise the actual bundled GUI and data without contacting switches."""
    report = {
        "ok": False, "architecture": platform.machine(), "python": platform.python_version(),
        "errors": [], "qt_messages": [],
    }
    try:
        import ntc_templates
        import paramiko
        from PySide6.QtCore import QTimer, qInstallMessageHandler, qVersion

        from pint_live import __version__
        from pint_live.counter_smoke import check_counter_reader
        from pint_live.ui import app, icons, theme
        from pint_live.updates import _tls_context, desktop_target

        report["version"] = __version__
        report["counter_reader"] = check_counter_reader()
        templates = Path(ntc_templates.__file__).parent / "templates"
        if not (templates / "index").is_file():
            raise RuntimeError("Bundled TextFSM template index is missing")

        # A newer Paramiko starts normally but cannot log in to older switches.
        report["paramiko"] = paramiko.__version__
        with socket.socket() as unconnected:
            offered = paramiko.Transport(unconnected).get_security_options()
        missing = {
            "diffie-hellman-group-exchange-sha1", "diffie-hellman-group14-sha1",
            "diffie-hellman-group1-sha1", "ssh-rsa", "ssh-dss",
        } - {*offered.kex, *offered.key_types}
        if missing:
            raise RuntimeError(f"Bundled SSH library lacks {', '.join(sorted(missing))}")

        # Qt carries on after an error in a handler, so note each one before the window opens.
        report["qt"] = qVersion()
        sys.excepthook = lambda *error: report["errors"].append("".join(traceback.format_exception(*error)))
        qInstallMessageHandler(lambda kind, context, text: report["qt_messages"].append(text))

        # Never inherit a developer's opt-in or contact GitHub in the offline check.
        qt, window = app.start(allow_launch_check=False)
        report["platform"] = qt.platformName()
        report["update_target"] = desktop_target()
        _tls_context()  # Exercise the bundled SSL module and local CA store.
        for asset in ("pint-live.png", "licences.txt"):
            if not Path(app.asset(asset)).stat().st_size:
                raise RuntimeError(f"Bundled {asset} is empty")
        picture = icons.icon("switches", "text", 32).pixmap(32, 32).toImage()
        if not any(picture.pixelColor(x, y).alpha() for x in range(32) for y in range(32)):
            raise RuntimeError("Icons are not being drawn")

        def look_round() -> None:
            for choice in (theme.DAYLIGHT, theme.MIDNIGHT):
                theme.apply(choice)
                for page in window.pages:
                    window.go(page)
                    if window.grab().isNull():
                        raise RuntimeError(f"The {page} page was not drawn")
            window.close()

        QTimer.singleShot(750, look_round)
        QTimer.singleShot(30_000, qt.quit)      # look_round closes the window, unless it failed
        qt.exec()
        report["ok"] = not report["errors"] and not window.isVisible()
    except Exception:
        report["errors"].append(traceback.format_exc())
    finally:
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    # Route a spawned counter reader before importing or starting the GUI.
    from multiprocessing import freeze_support

    freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "--workspace-trial":
        from pint_live.workspace_trial import run
        raise SystemExit(run(sys.argv[2]))
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        raise SystemExit(smoke_test(Path(sys.argv[2]).resolve()))
    from pint_live.ui.app import main

    raise SystemExit(main())
