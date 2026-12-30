"""Trial branch only. Exercise synthetic files through the packaged window and real worker."""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys

from pint_live import __version__
from pint_live.core.workspace import Switch, Workspace
from pint_live.models import InterfaceEntry, MacEntry, ParsedSwitchData, Poll
from pint_live.saved_poll import poll_document
from pint_live.ui import app, dialogs, workspace_dialogs as forms
from pint_live.updates import desktop_target
from pint_live.workspace_codec import CannotUnlock, PREFIX, unlock
from pint_live.workspace_files import read_workspace

PLATFORMS = ("Windows-x64", "macOS-Apple-Silicon", "macOS-Intel")
CASES = ("poll", "targets", "both")
# Public by design, solely for these generated test records.
SYNTHETIC = "  PiNT synthetic only · café 日本語 🎛  "


def check(ok, code):
    if not ok:
        raise RuntimeError(code)


def sample(origin, case):
    index = 1 + PLATFORMS.index(origin)
    rows = [] if case == "poll" else [
        {"host": f"stage-{index}.example.invalid", "vendor": "Cisco IOS"},
        {"host": f"2001:db8::{index}", "vendor": "HP/Aruba"},
        {"host": f"stage-{index}.example.invalid", "vendor": "Ruckus"},
    ]
    poll = None
    if case != "targets":
        stamp = datetime.fromisoformat("2026-12-30T18:09:01.123456+05:30")
        switch = ParsedSwitchData(
            host=f"192.0.2.{index}", hostname=f"Studio-{index}", model=origin,
            polled_at=stamp, raw_outputs={"show": "excluded-raw-marker"},
            interfaces=[InterfaceEntry("1/1/1", "Up", "Forward", "Full", "1G", "No", "20",
                                       description="Café · 映像", voice_vlan=None)],
            mac_table=[MacEntry(f"0200.0000.000{index}", "1/1/1", "20", "Dynamic")])
        poll = Poll([switch], app_version="2.1.3" if case == "poll" else __version__)
    return poll, rows


def expected(poll, rows):
    return {"schema": 1, "writer": __version__, "targets": rows,
            "poll": poll_document(poll, preserve_offset=True) if poll else None}


def blocked(*args, **kwargs):
    raise RuntimeError("Unexpected action or prompt")


def verify_lock(window):
    window.workspaces.lock()
    check(not window.workspaces.protected and not window.space.switches and not window.space.results
          and not window.space.password and not window.space.addresses and not window._file, "lock")


def write(window, root, origin, case, path):
    poll, rows = sample(origin, case)
    contents = Workspace()
    if poll:
        contents.open(poll)
    contents.switches = [Switch(**row) for row in rows]
    check(window.replace_session(contents, "", protected=False), "setup")
    window.switches.password.setText("excluded-login-marker")
    window._save_as = lambda *args: path

    def select(parent, *, poll_count, targets):
        check(poll_count == int(poll is not None) and targets == rows, "selection")
        return bool(poll), bool(rows), SYNTHETIC, SYNTHETIC

    forms.ask_save = select
    window.workspaces.save()
    check(window.workspaces.protected and path.is_file(), "save")
    verify_lock(window)
    check(not path.is_symlink() and path.stat().st_nlink == 1, "file identity")
    if sys.platform == "darwin":
        check(stat.S_IMODE(path.stat().st_mode) == 0o600, "permissions")
    check(read_workspace(path, SYNTHETIC) == expected(poll, rows), "writer round trip")
    check(set(p.name for p in root.iterdir()) <= {f"{origin}-{c}.pintlive" for c in CASES}, "staging")


def read(window, origin, case, path):
    poll, rows = sample(origin, case)
    envelope = path.read_bytes()
    for data, password in ((envelope, SYNTHETIC.strip()),
                           (envelope[:-1] + bytes([envelope[-1] ^ 1]), SYNTHETIC)):
        try:
            unlock(data, password)
        except CannotUnlock:
            continue
        raise RuntimeError("authentication")
    check(read_workspace(path, SYNTHETIC) == expected(poll, rows), "document")
    reviewed = []

    def review(parent, targets):
        reviewed.append(targets)
        return targets == rows

    window.choose_workspace = lambda: path
    forms.ask_unlock = lambda parent: SYNTHETIC
    forms.review_targets = review
    window.workspaces.open()
    check(window.workspaces.protected, "open")
    check(reviewed == ([rows] if rows else []), "review")
    check(window.workspaces.targets() == rows, "targets")
    session = window.space
    check(not (session.password or session.username or session.enable_password or session.addresses
               or session.port_baseline or session.failed or session.stop_counter_check), "session")
    check(all(not session.has_login(s) for s in session.switches), "credentials")
    check(len({s.row_id for s in session.switches}) == len(rows), "row identity")
    check(session.protocol == "SSH" and not window.polling, "no connection")
    check(not any(s.raw_outputs for s in session.results), "raw")
    check(expected(session.poll if session.results else None, window.workspaces.targets())
          == expected(poll, rows), "restored content or timestamp")
    check(not window.grab().isNull(), "render")
    verify_lock(window)


def exercise(mode, target, root, report):
    from cryptography import __version__ as crypto
    from cryptography.hazmat.backends.openssl.backend import backend

    report.update(python=platform.python_version(), architecture=platform.machine(),
                  version=__version__, crypto=crypto, openssl=backend.openssl_version_text(),
                  origin=target, mode=mode, cases=[])
    violations = []

    def audit(event, args):
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
                     "urllib.Request", "subprocess.Popen", "os.system", "os.posix_spawn"}:
            violations.append(event)
            blocked()

    sys.addaudithook(audit)
    app.open_session = app.save_approved = app.run_poll = blocked
    dialogs.ask = dialogs.tell = blocked
    qt, window = app.start(allow_launch_check=False)
    report["qt"] = qt.platformName()
    try:
        origins = (target,) if mode == "write" else PLATFORMS
        for origin in origins:
            for case in CASES:
                report["stage"] = [origin, case]
                filename = f"{origin}-{case}.pintlive"
                path = root / filename
                if mode == "write":
                    write(window, root, origin, case, path)
                else:
                    check(not path.is_symlink() and 54 < path.stat().st_size < 65536, "size")
                    read(window, origin, case, path)
                blob = path.read_bytes()
                check(blob.startswith(PREFIX) and SYNTHETIC.encode() not in blob, "envelope")
                report["cases"].append({"file": filename, "sha256": hashlib.sha256(blob).hexdigest(),
                                        "bytes": len(blob)})
                qt.processEvents()
        check(not violations, "external activity")
        report.pop("stage")
        report["blocked"] = violations
    finally:
        window._sure = True
        window.close()


def run(mode):
    # This entry point only accepts the fixed, synthetic trial protocol in Actions.
    target = os.environ.get("TRIAL_TARGET")
    commit = os.environ.get("GITHUB_SHA", "")
    if not (os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == "ReeceRRG12/PiNT-Live"
            and os.environ.get("GITHUB_REF") == "refs/heads/codex/live-workspace-220"
            and re.fullmatch("[0-9a-f]{40}", commit) and mode in ("write", "read") and target in PLATFORMS
            and getattr(sys, "frozen", False) and desktop_target().rsplit(".", 1)[0] == target):
        return 2
    report = {"ok": False, "commit": commit}
    try:
        exercise(mode, target, Path.cwd().resolve() / "files", report)
        report["ok"] = True
    except Exception as exc:
        # No passphrases, payloads, user paths or unrestricted exception text.
        import traceback
        report["error"] = type(exc).__name__
        report["trace"] = [(Path(frame.filename).name, frame.name, frame.lineno)
                           for frame in traceback.extract_tb(exc.__traceback__)]
    with open("result.json", "x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True)
    return 0 if report["ok"] else 1
