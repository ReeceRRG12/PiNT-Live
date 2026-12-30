"""A simulated publisher verifies immutable releases without network access."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import publish_release


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.tag = "v1.6.0"
        self.commit = "a" * 40
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("Windows-x64.exe", "macOS-Intel.dmg", "macOS-Apple-Silicon.dmg"):
            path = self.root / f"PiNT-Live-{self.tag}-{name}"
            path.write_bytes(b"test")
            path.with_suffix(".sha256.txt").write_bytes(b"checksum")
        self.draft = dict(id=23, tag_name=self.tag, draft=True,
                          assets=[dict(name=p.name, size=p.stat().st_size) for p in self.root.iterdir()])
        self.ref = json.dumps({"object": {"type": "commit", "sha": self.commit}})
        self.gh = self.enterContext(patch.object(publish_release, "_gh"))

    def run_publish(self, *responses):
        self.gh.reset_mock()
        self.gh.side_effect = responses
        publish_release.publish(self.tag, self.commit, self.root)

    def test_existing_public_release_draft_or_inconclusive_lookup_never_writes(self):
        for result in (json.dumps([[], [self.draft]]), json.dumps([[dict(self.draft, draft=False)]]),
                       "[]", "null", "invalid", subprocess.CalledProcessError(1, "gh")):
            with self.subTest(result=result), self.assertRaises((ValueError, subprocess.CalledProcessError)):
                self.run_publish(self.ref, result)
            self.assertEqual(self.gh.call_count, 2)
            self.assertTrue(all(c.args[0] == "api" and "--method" not in c.args for c in self.gh.call_args_list))

    def test_wrong_commit_before_or_after_creation_and_changed_draft_never_publish(self):
        wrong = self.ref.replace(self.commit, "b" * 40)
        created = self.ref, "[[]]", "created"
        listed = json.dumps([[self.draft]])
        for responses in ((wrong,), (*created, json.dumps([[dict(self.draft, assets=[])]])),
                          (*created, json.dumps([[dict(self.draft, draft=False)]])),
                          (*created, listed, wrong), (*created, listed, self.ref,
                                                       json.dumps(dict(self.draft, draft=False)))):
            with self.assertRaises(ValueError):
                self.run_publish(*responses)
            self.assertFalse(any("PATCH" in c.args for c in self.gh.call_args_list))

    def test_only_verified_new_draft_can_be_published(self):
        annotated = json.dumps({"object": {"type": "tag", "sha": "f" * 40}})
        self.run_publish(annotated, self.ref, "[[]]", "created", json.dumps([[self.draft]]),
                         annotated, self.ref, json.dumps(self.draft), "published")
        writes = [c.args for c in self.gh.call_args_list if c.args[0] == "release" or "PATCH" in c.args]
        create, publish = writes
        self.assertEqual(create[:3], ("release", "create", self.tag))
        self.assertIn("--draft", create)
        self.assertIn("Fibre health", create[create.index("--title") + 1])
        notes = create[create.index("--notes") + 1]
        self.assertIn("/blob/v1.6.0/docs/fibre.md", notes)
        self.assertNotIn("## v1.5.0", notes)
        self.assertIn("--verify-tag", create)
        self.assertNotIn("--clobber", create)
        self.assertIn("repos/{owner}/{repo}/releases/23", publish)
        self.assertIn("draft=false", publish)

    def test_extra_file_rejected_before_lookup(self):
        (self.root / "unexpected").write_text("extra")
        with self.assertRaises(ValueError):
            self.run_publish()
        self.gh.assert_not_called()
