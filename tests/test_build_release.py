"""Check release safeguards without running native tools or building the app."""

import io
import json
import platform
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

from scripts import build_release, licences


class RuntimeTests(unittest.TestCase):
    def test_interpreter_licence_and_supplementary_notices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "lib").mkdir()
            (root / "LICENSE.txt").write_text("Windows notices", encoding="utf-8")
            (root / "lib" / "LICENSE.txt").write_text("Mac notices", encoding="utf-8")
            for system, notice in (("win32", "Windows notices"), ("darwin", "Mac notices")):
                with (
                    self.subTest(system=system),
                    patch("sys.platform", system),
                    patch("sys.base_prefix", directory),
                    patch("sysconfig.get_path", return_value=str(root / "lib")),
                ):
                    text = licences._python_licence()
                    self.assertTrue(text.startswith(notice))
                    self.assertIn("OpenSSL", text)

    def test_frozen_python_must_match_build_python(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            report = {"ok": True, "version": "1.2.0"}

            def launch(args, **kwargs):
                path.write_text(json.dumps(report), encoding="utf-8")
                return subprocess.CompletedProcess(args, 0)

            with patch("subprocess.run", side_effect=launch), redirect_stdout(io.StringIO()):
                for version in (None, "0.0.1"):
                    report["python"] = version
                    with self.assertRaisesRegex(RuntimeError, "Frozen Python"):
                        build_release.verify_frozen_app(Path("app"), path, "1.2.0")
                report["python"] = platform.python_version()
                build_release.verify_frozen_app(Path("app"), path, "1.2.0")

    def test_minimum_includes_the_last_bundled_library(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory)
            (app / "Contents").mkdir()
            info = app / "Contents" / "Info.plist"
            info.write_bytes(plistlib.dumps({"LSMinimumSystemVersion": "12.0"}))
            targets = [("app", 11 << 16), ("Qt", 12 << 16)]
            with patch.object(build_release, "_macos_targets", return_value=targets), redirect_stdout(io.StringIO()):
                build_release.verify_macos_minimum(app)
                targets.append(("extension", (12 << 16) + 1))
                with self.assertRaisesRegex(RuntimeError, "extension requires macOS 12.0.1"):
                    build_release.verify_macos_minimum(app)
                targets.clear()
                with self.assertRaisesRegex(RuntimeError, "No macOS binaries"):
                    build_release.verify_macos_minimum(app)
                info.write_bytes(plistlib.dumps({"LSMinimumSystemVersion": "13.0"}))
                with self.assertRaisesRegex(RuntimeError, "declare macOS 12.0"):
                    build_release.verify_macos_minimum(app)


class RepositoryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "Git is needed to check the ignore rules")
    def test_finder_metadata_is_ignored_at_any_depth(self):
        # Use only the project's rules, even on a Mac with global exclusions.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(build_release.ROOT / ".gitignore", root / ".gitignore")
            subprocess.run(["git", "init", "-q"], check=True, cwd=root)
            paths = [".DS_Store", "pint_live/ui/.DS_Store"]
            ignored = subprocess.run(
                ["git", "-c", "core.excludesFile=", "check-ignore", "--no-index", *paths, "pint_live/ui/app.py"],
                cwd=root, text=True, capture_output=True,
            )
            self.assertEqual(ignored.returncode, 0, ignored.stderr)
            self.assertEqual(ignored.stdout.splitlines(), paths)


def _replies(*responses):
    """Return or raise as subprocess.run does for its check argument."""
    replies = iter(responses)

    def run(args, *, check=False, **kwargs):
        reply = next(replies)
        if check:
            reply.check_returncode()
        return reply

    return run


class DiskImageTests(unittest.TestCase):
    def test_busy_create_or_verify_retries_the_same_command_and_keeps_output(self):
        for action in ("create", "verify"):
            args = ("hdiutil", action, "PiNT Live.dmg")
            busy = f"hdiutil: {action} failed - Resource busy\n"
            replies = [
                subprocess.CompletedProcess(args, 1, "Starting\n", busy),
                subprocess.CompletedProcess(args, 0, "Done\n", ""),
            ]
            out, err = io.StringIO(), io.StringIO()
            with (
                self.subTest(action=action),
                patch("subprocess.run", side_effect=_replies(*replies)) as run,
                patch("time.sleep") as sleep,
                redirect_stdout(out), redirect_stderr(err),
            ):
                build_release.run(*args)
                self.assertEqual([c.args[0] for c in run.call_args_list], [args, args])
                sleep.assert_called_once_with(1)
                self.assertEqual(out.getvalue(), "Starting\nDone\n")
                self.assertIn(busy, err.getvalue())

    def test_persistent_busy_error_stops_after_three_attempts(self):
        args = ("hdiutil", "verify", "PiNT Live.dmg")
        busy = "hdiutil: verify failed - Resource busy\n"
        failure = subprocess.CompletedProcess(args, 16, busy, "")
        out = io.StringIO()
        with (
            patch("subprocess.run", side_effect=_replies(failure, failure, failure)) as run,
            patch("time.sleep") as sleep,
            redirect_stdout(out), redirect_stderr(io.StringIO()),
            self.assertRaises(subprocess.CalledProcessError) as caught,
        ):
            build_release.run(*args)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(1), call(2)])
        self.assertEqual(out.getvalue(), busy * 3)
        self.assertEqual(caught.exception.returncode, 16)
        self.assertEqual(caught.exception.stdout, busy)

    def test_unrelated_failure_is_reported_immediately(self):
        args = ("hdiutil", "create", "PiNT Live.dmg")
        error = "hdiutil: create failed - No space left on device\n"
        failure = subprocess.CompletedProcess(args, 28, "", error)
        err = io.StringIO()
        with (
            patch("subprocess.run", side_effect=_replies(failure)) as run,
            patch("time.sleep") as sleep,
            redirect_stderr(err),
            self.assertRaises(subprocess.CalledProcessError) as caught,
        ):
            build_release.run(*args)
        run.assert_called_once()
        sleep.assert_not_called()
        self.assertEqual(caught.exception.stderr, error)
        self.assertEqual(err.getvalue(), error)

    def test_other_commands_do_not_retry_even_if_busy(self):
        args = ("codesign", "--verify", "PiNT Live.app")
        failure = subprocess.CalledProcessError(1, args, stderr="Resource busy")
        with (
            patch("subprocess.run", side_effect=failure) as run,
            patch("time.sleep") as sleep,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            build_release.run(*args)
        run.assert_called_once_with(args, cwd=build_release.ROOT, check=True)
        sleep.assert_not_called()
