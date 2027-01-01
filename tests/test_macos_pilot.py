"""Offline pilot checks. No Keychain access, Apple calls or real signing."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import plistlib
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import macos_pilot as pilot
from pint_live import __version__, updates


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(pilot, "run"))
        self.work = Path(self.enterContext(TemporaryDirectory()))
        self.conf = dict.fromkeys(pilot.KEYS, "fixture")

    def test_workflow(self):
        workflow = Path(".github/workflows/macos-signing-pilot.yml").read_text()
        self.assertEqual(workflow.split("on:\n", 1)[1].splitlines()[0], "  workflow_dispatch:")
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("github.run_attempt == '1'", workflow)
        self.assertNotIn("write", workflow)
        build, sign = workflow.split("\n  sign:")
        self.assertNotIn("secrets.", build)
        self.assertIn("environment: macos-signing-live", sign)
        self.assertEqual(set(re.findall(r"secrets\.(\w+)", sign)), set(pilot.KEYS))
        for action in re.findall(r"uses: (\S+)", workflow):
            self.assertRegex(action, r"^actions/[\w-]+@[a-f0-9]{40}$")

    def test_release_binds_both_architectures_to_one_reviewed_commit(self):
        workflow = Path(".github/workflows/macos-signing-pilot.yml").read_text()
        self.assertIn("inputs.release_sha == github.sha", workflow)
        build, sign = workflow.split("\n  sign:")
        self.assertIn("needs: build", sign)
        self.assertIn("architecture: [arm64, x64]", sign)
        native = Path(".github/workflows/desktop-release.yml").read_text()
        for arch in ("arm64", "x64"):
            self.assertIn(f"architecture: {arch}", build)
        for value in re.findall(r"^ +(?:archive|sha256): (.+)$", build, re.M):
            self.assertIn(value, native)
        for job in (build, sign):
            self.assertIn("name: unsigned-candidate-${{ matrix.architecture }}", job)
            self.assertIn("ref: ${{ github.sha }}", job)
        self.assertIn("PILOT_ARCH: ${{ matrix.architecture }}", sign)
        self.assertIn("path: private-pilot.dmg", sign)
        self.assertNotIn("gh release", workflow)

    def test_codesign_diagnostics_never_echo_raw_values(self):
        for message, reason in ((b"unable to build chain to self-signed root", "certificate chain"),
                                (b"errSecInternalComponent", "internal security error"),
                                (b"unrecognized response", "unknown")):
            args = ("codesign", "--sign", "private", "/private/path.so")
            self.assertEqual(pilot.codesign_failure(args, b"private " + message),
                             f"codesign sign failed for extension ({reason})")

    def test_interrupted_import_deletes_keychain_and_export(self):
        def fail(*args):
            if args[1] == "list-keychains":
                return '"/original chain"'
            if args[1] == "create-keychain":
                args[-1].touch()
            elif args[1] == "import":
                raise SystemExit("fixture")

        self.run.side_effect = fail
        self.conf[pilot.KEYS[0]] = "YWJj"
        with self.assertRaises(SystemExit), pilot.identity(self.work, self.conf):
            self.fail()
        changes = [c.args[5:] for c in self.run.call_args_list
                   if c.args[1] == "list-keychains" and "-s" in c.args]
        self.assertEqual(changes, [(self.work / "pilot.keychain-db", "/original chain"),
                                   ("/original chain",)])
        self.assertEqual(self.run.call_args.args[1], "delete-keychain")
        self.assertFalse((self.work / "import.p12").exists())

    def test_notary_must_accept(self):
        for status in ("Invalid", "In Progress", "Rejected", None):
            self.run.return_value = json.dumps(dict(id="example", status=status))
            with self.assertRaises(SystemExit):
                pilot.notarize("a.zip", "a.app", self.conf)
        self.assertTrue(all(c.args[1] == "notarytool" for c in self.run.call_args_list))

    def test_reject_missing_runtime_team_or_timestamp(self):
        lines = ["Authority=Developer ID Application: Fixture", "TeamIdentifier=fixture",
                 "Timestamp=fixture", "flags=0x10000(runtime)"]
        for missing in lines:
            self.run.return_value = "\n".join(x for x in lines if x != missing)
            with self.assertRaises(SystemExit):
                pilot.verify("path", "fixture")

    @unittest.skipIf(os.name == "nt", "Needs POSIX symlinks")
    def test_packaging_order_and_updater(self):
        def respond(*args, **kwargs):
            if args[1:3] == ("notarytool", "submit"):
                return json.dumps(dict(id="fixture", status="Accepted"))
            if args[1] == "isencrypted":
                return plistlib.dumps({"encrypted": True, "passphrase-count": 1}).decode()
            return ""

        self.run.side_effect = respond
        self.enterContext(patch("builtins.print"))
        for name in ("verify", "check_app"):
            self.enterContext(patch.object(pilot, name))
        self.enterContext(patch.object(pilot, "identity", return_value=nullcontext(())))
        self.enterContext(patch.object(os, "readlink", return_value="/Applications"))
        self.enterContext(patch.object(Path, "read_bytes", return_value=b"fixture"))
        version = __version__
        for machine, arch in (("arm64", "arm64"), ("x86_64", "x64")):
            self.run.reset_mock()
            folder = self.work / arch
            folder.mkdir()
            with patch.object(pilot.platform, "machine", return_value=machine), \
                    patch.dict(os.environ, PILOT_ARCH=arch, GITHUB_SHA="fixture"):
                pilot.package(folder, self.conf, version, [pilot.APP])
            calls = [c.args for c in self.run.call_args_list]
            with patch.object(updates.platform, "system", return_value="Darwin"), \
                    patch.object(updates.platform, "machine", return_value=machine), \
                    patch.object(updates, "_translated_mac", return_value=False):
                target = updates.desktop_target()
            dmg = folder / "assets" / f"PiNT-Live-v{version}-{target}"
            positions = [next(i for i, c in enumerate(calls) if c[0] == cmd and c[-1] == path)
                         for cmd, path in (("ditto", folder / "submission.zip"),
                                           ("xcrun", pilot.APP), ("ditto", folder / "dmg-staging" / pilot.APP.name),
                                           ("codesign", dmg), ("xcrun", dmg),
                                           ("hdiutil", folder / "sealed.dmg"),
                                           ("cp", Path("private-pilot.dmg")),
                                           ("hdiutil", Path("private-pilot.dmg")))]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual([c[3] for c in calls if c[1:3] == ("notarytool", "submit")],
                             [folder / "submission.zip", dmg])
            checksum = dmg.with_suffix(".sha256.txt")
            self.assertTrue(checksum.is_file())
            self.assertIn(("shasum", "-a", "256", "-c", checksum.name), calls)
            tag = f"v{version}"
            assets = [dict(name=p.name, state="uploaded", size=1048576,
                           browser_download_url=f"{updates._DOWNLOAD}{tag}/{p.name}")
                      for p in (dmg, checksum)]
            release = dict(draft=False, prerelease=False, tag_name=tag, assets=assets)
            self.assertIsNone(updates.select_release([release], version, target))
            self.assertEqual(updates.select_release([release], "1.0.0", target).filename, dmg.name)

    def test_no_signing_from_local_or_untrusted_runs(self):
        env = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                   GITHUB_REPOSITORY="ReeceRRG12/PiNT-Live", GITHUB_ACTOR="ReeceRRG12",
                   GITHUB_TRIGGERING_ACTOR="ReeceRRG12", RUNNER_ENVIRONMENT="github-hosted",
                   GITHUB_RUN_ATTEMPT="1")
        for key in env:
            with patch.dict(os.environ, {**env, key: "invalid"}, clear=True), \
                    patch.object(os, "umask"), self.assertRaisesRegex(SystemExit, "Hosted dispatch"):
                pilot.main("sign")
        self.run.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Needs POSIX symlinks")
    def test_external_link_rejected(self):
        app = self.work / "fixture.app"
        app.mkdir()
        (app / "outside").symlink_to("../")
        with self.assertRaisesRegex(SystemExit, "Unsafe symlink"):
            pilot.inventory(app)
