"""Synthetic workspace files, races and failures. No network or real switch records."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch

from pint_live import workspace_codec as codec
from pint_live import workspace_files as files
from pint_live.workspace_files import (
    SaveUncertain, WorkspaceCancelled, WorkspaceError, ensure_plain_destination,
    read_workspace, write_workspace,
)


_PASSWORD = "Synthetic only, 日本語 and spaces "
_TARGETS = [{"host": "edge.example.invalid", "vendor": "Ruckus"}]
# Used only when both cryptographic operations are mocked to isolate file handling.
_FAKE = codec.MAGIC + b"\x98" * 96


class WorkspaceFiles(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.path = self.folder / "site.pintlive"

    def save(self, **options):
        return write_workspace(self.path, _PASSWORD, _PASSWORD, targets=_TARGETS, **options)

    def mock_codec(self):
        seal = patch.object(codec, "seal", return_value=_FAKE)
        unlock = patch.object(codec, "unlock", return_value={"targets": _TARGETS})
        self.addCleanup(seal.stop)
        self.addCleanup(unlock.stop)
        return seal.start(), unlock.start()

    def test_authenticated_copy_and_independent_restore(self):
        real_link = os.link
        staged = []

        def observe(*args, **kwargs):
            stage, = self.folder.iterdir()
            self.assertNotEqual(stage, self.path)
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(stage.stat().st_mode), 0o600)
            staged.append(stage.read_bytes())
            real_link(*args, **kwargs)

        with patch.object(os, "link", side_effect=observe):
            self.assertEqual(self.save(), self.path)
        self.assertEqual(staged, [self.path.read_bytes()])
        self.assertTrue(staged[0].startswith(codec.MAGIC))
        for text in (_PASSWORD, _TARGETS[0]["host"], '"targets"'):
            self.assertNotIn(text.encode(), staged[0])
        self.assertEqual(list(self.folder.iterdir()), [self.path])
        self.assertEqual(self.path.stat().st_nlink, 1)
        restored = self.folder / "independent.pintlive"
        shutil.copyfile(self.path, restored)
        self.assertEqual(read_workspace(restored, _PASSWORD)["targets"], _TARGETS)
        with self.assertRaises(codec.CannotUnlock):
            read_workspace(restored, _PASSWORD.strip())
        restored.write_bytes(staged[0][:-1] + bytes([staged[0][-1] ^ 1]))
        with self.assertRaises(codec.CannotUnlock):
            read_workspace(restored, _PASSWORD)
        self.assertEqual(self.path.read_bytes(), staged[0])

    def test_reject_bad_suffix_existing_and_nonlocal_names_before_sealing(self):
        self.path.write_bytes(b"keep")
        seal, _ = self.mock_codec()
        for path in (self.path, self.folder / "test.json", self.folder / ".." / "bad.pintlive",
                     Path("//remote.invalid/share/site.pintlive")):
            with self.subTest(path=path), self.assertRaises(WorkspaceError):
                write_workspace(path, _PASSWORD, _PASSWORD, targets=_TARGETS)
        seal.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"keep")

    def test_competing_save_wins_without_being_replaced(self):
        self.mock_codec()
        real_link = os.link

        def competing(*args, **kwargs):
            self.path.write_bytes(b"winner")
            real_link(*args, **kwargs)

        with patch.object(os, "link", side_effect=competing), self.assertRaises(WorkspaceError):
            self.save()
        self.assertEqual(self.path.read_bytes(), b"winner")
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_failure_before_publication_cleans_only_our_file(self):
        self.mock_codec()
        other = self.folder / "other.pintlive"
        other.write_bytes(b"keep")
        for operation, failure in (
            ("fsync", OSError(errno.ENOSPC, "private detail")),
            ("link", PermissionError("private detail")),
            ("link", OSError(errno.ENOTSUP, "private detail")),
        ):
            with self.subTest(operation=operation), patch.object(os, operation, side_effect=failure):
                with self.assertRaises(WorkspaceError) as caught:
                    self.save()
                self.assertNotIn("private detail", str(caught.exception))
                self.assertNotIsInstance(caught.exception, SaveUncertain)
                self.assertEqual(list(self.folder.iterdir()), [other])
        self.assertEqual(other.read_bytes(), b"keep")

    def test_damaged_bytes_and_failed_authentication_do_not_publish(self):
        _, unlock = self.mock_codec()
        real_sync = os.fsync

        def damage(fd):
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, b"\x00")
            real_sync(fd)

        with patch.object(os, "fsync", side_effect=damage), self.assertRaises(WorkspaceError):
            self.save()
        unlock.assert_not_called()
        unlock.side_effect = codec.CannotUnlock("Synthetic refusal.")
        with self.assertRaises(codec.CannotUnlock):
            self.save()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_cancel_before_sealing_after_sealing_and_after_verification(self):
        seal, unlock = self.mock_codec()
        with self.assertRaises(WorkspaceCancelled):
            self.save(cancelled=lambda: True)
        seal.assert_not_called()
        with self.assertRaises(WorkspaceCancelled):
            self.save(cancelled=lambda: seal.called)
        unlock.assert_not_called()
        with self.assertRaises(WorkspaceCancelled):
            self.save(cancelled=lambda: unlock.called)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_no_cancelled_result_after_atomic_link(self):
        self.mock_codec()
        self.assertEqual(self.save(cancelled=self.path.exists), self.path)
        self.assertEqual(self.path.read_bytes(), _FAKE)

    def test_staging_name_replaced_during_authentication_is_never_unlinked(self):
        _, unlock = self.mock_codec()
        moved = self.folder / "moved"
        replacement = []

        def interfere(*args):
            stage, = self.folder.iterdir()
            stage.rename(moved)
            stage.write_bytes(b"other")
            replacement.append(stage)

        unlock.side_effect = interfere
        with self.assertRaises(SaveUncertain):
            self.save()
        self.assertFalse(self.path.exists())
        self.assertEqual(moved.read_bytes(), _FAKE)
        self.assertEqual(replacement[0].read_bytes(), b"other")

    def test_cleanup_or_sync_after_link_reports_uncertainty(self):
        self.mock_codec()
        with patch.object(files, "_sync_folder", side_effect=OSError), self.assertRaises(SaveUncertain):
            self.save()
        self.assertEqual(self.path.read_bytes(), _FAKE)
        self.path = self.folder / "second.pintlive"
        with patch.object(os, "unlink", side_effect=PermissionError), self.assertRaises(SaveUncertain):
            self.save()
        self.assertEqual(self.path.read_bytes(), _FAKE)
        self.assertEqual(self.path.stat().st_nlink, 2)
        # The copy is complete. Only Live's own staging name was left behind.
        self.assertEqual(read_workspace(self.path, _PASSWORD), {"targets": _TARGETS})
        os.link(self.path, self.folder / "third.pintlive")
        with self.assertRaises(WorkspaceError):
            read_workspace(self.path, _PASSWORD)

    def test_a_leftover_staging_name_must_be_the_same_file(self):
        self.mock_codec()
        self.path.write_bytes(_FAKE)
        os.link(self.path, self.folder / "alias.pintlive")
        (self.folder / (".pint-" + "0" * 32 + ".tmp")).write_bytes(_FAKE)
        with self.assertRaises(WorkspaceError):
            read_workspace(self.path, _PASSWORD)

    def test_size_limits_checked_before_open_or_derivation(self):
        _, unlock = self.mock_codec()
        with patch.object(files, "_MAXIMUM", len(_FAKE) - 1), patch.object(files, "_open") as opened:
            for content in (b"", _FAKE[:codec.HEADER + codec.TAG], _FAKE):
                self.path.write_bytes(content)
                with self.assertRaises(WorkspaceError):
                    read_workspace(self.path, _PASSWORD)
            opened.assert_not_called()
        unlock.assert_not_called()

    def test_reject_replaced_input_before_authentication(self):
        _, unlock = self.mock_codec()
        self.path.write_bytes(_FAKE)
        original = files._open

        @contextmanager
        def replace_after_read(*args):
            with original(*args) as stream:
                yield stream
            self.path.rename(self.folder / "initial")
            self.path.write_bytes(_FAKE)

        with patch.object(files, "_open", replace_after_read), self.assertRaises(WorkspaceError):
            read_workspace(self.path, _PASSWORD)
        unlock.assert_not_called()

    def test_reject_changed_parent_after_sealing(self):
        seal, _ = self.mock_codec()
        selected, moved = self.folder / "chosen", self.folder / "moved"
        selected.mkdir()
        self.path = selected / "copy.pintlive"

        def redirect(*args, **kwargs):
            selected.rename(moved)
            selected.mkdir()
            return _FAKE

        seal.side_effect = redirect
        with self.assertRaises(WorkspaceError):
            self.save()
        self.assertFalse(list(moved.iterdir()))
        self.assertFalse(list(selected.iterdir()))

    def test_cancel_after_authentication_discards_open_result(self):
        _, unlock = self.mock_codec()
        self.path.write_bytes(_FAKE)
        with self.assertRaises(WorkspaceCancelled):
            read_workspace(self.path, _PASSWORD, cancelled=lambda: unlock.called)
        unlock.assert_called_once_with(_FAKE, _PASSWORD)

    def test_plaintext_guard_recognises_renames_and_existing_ordinary_outputs(self):
        for name in ("site.PINTLIVE", ".pintlive", "site.pintlive. "):
            with self.assertRaises(WorkspaceError):
                ensure_plain_destination(self.folder / name)
        for name in ("poll.json", "export.xlsx"):
            path = self.folder / name
            ensure_plain_destination(path)
            path.write_bytes(b"ordinary")
            ensure_plain_destination(path)
            path.write_bytes(_FAKE)
            with self.assertRaises(WorkspaceError):
                ensure_plain_destination(path)
            self.assertEqual(path.read_bytes(), _FAKE)

    def test_reject_both_names_of_a_hard_link(self):
        self.path.write_bytes(b"ordinary")
        alias = self.folder / "alias.json"
        os.link(self.path, alias)
        for path in (self.path, alias):
            with self.assertRaises(WorkspaceError):
                read_workspace(path, _PASSWORD)
        with self.assertRaisesRegex(WorkspaceError, "link to another file. Choose a new filename"):
            ensure_plain_destination(alias)

    @unittest.skipIf(os.name == "nt", "Creating Windows symlinks can require privileges.")
    def test_reject_parent_links_leaf_links_dangling_links_and_pipes(self):
        self.path.write_bytes(_FAKE)
        alias = self.folder / "alias.json"
        alias.symlink_to(self.path)
        parent = self.folder / "alias-folder"
        parent.symlink_to(self.folder, target_is_directory=True)
        dangling = self.folder / "missing.json"
        dangling.symlink_to(self.folder / "absent")
        pipe = self.folder / "pipe"
        os.mkfifo(pipe)
        with patch.object(files, "_open") as opened:
            for path in (alias, parent / self.path.name, dangling, pipe, self.folder):
                with self.subTest(path=path):
                    with self.assertRaises(WorkspaceError):
                        read_workspace(path, _PASSWORD)
                    with self.assertRaises(WorkspaceError):
                        ensure_plain_destination(path)
            opened.assert_not_called()
            for path in (alias, dangling):
                with self.assertRaisesRegex(WorkspaceError, "link to another file. Choose a new filename"):
                    ensure_plain_destination(path)

    def test_plain_exports_do_not_require_workspace_storage_support(self):
        from pint_live.output import pending_output

        target = self.folder / "ordinary.json"
        with patch.object(files, "_folder", side_effect=WorkspaceError("No hard links")):
            for value in (b"first", b"next"):
                with pending_output(target) as stream:
                    stream.write(value)
                self.assertEqual(target.read_bytes(), value)
            with self.assertRaises(WorkspaceError):
                with pending_output(target) as stream:
                    stream.write(b"plain")
                    target.write_bytes(_FAKE)
        self.assertEqual(target.read_bytes(), _FAKE)
        self.assertEqual(list(self.folder.iterdir()), [target])
