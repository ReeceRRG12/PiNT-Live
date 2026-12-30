"""Exercise the real publication decision with synthetic files and mocked git/gh."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from scripts import publish_release as publisher
from scripts.build_release import checksum


class PublicationTests(unittest.TestCase):
    tag = "v1.6.0"
    commit = "a" * 40
    other = "b" * 40
    url = "https://github.com/example/live/releases/tag/untagged-example"
    path = "repos/{owner}/{repo}/releases/23"

    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = temp / "release"
        self.folder.mkdir()
        self.event = temp / "event.json"
        self.gh = self.enterContext(patch.object(publisher, "_gh"))
        self.head = self.enterContext(patch("subprocess.check_output", return_value=self.commit + "\n"))
        self.diff = self.enterContext(patch("subprocess.run"))
        self.enterContext(patch.dict(os.environ, GITHUB_REPOSITORY="example/live", GH_REPO="example/live",
                                     GITHUB_EVENT_PATH=str(self.event), GITHUB_RUN_ATTEMPT="1",
                                     GITHUB_SHA=self.commit))
        self.prepare(self.tag)

    def prepare(self, tag):
        self.tag = tag
        ref = f"refs/tags/{tag}"
        os.environ.update(GITHUB_EVENT_NAME="push", GITHUB_REF=ref, RELEASE_TAG=tag)
        self.push = dict(ref=ref, created=True, deleted=False, forced=False, after=self.commit,
                         repository={"full_name": "example/live"})
        self.event.write_text(json.dumps(self.push))
        self.ref = dict(ref=ref, object=dict(type="commit", sha=self.commit))
        assets = []
        for name in ("Windows-x64.exe", "macOS-Intel.dmg", "macOS-Apple-Silicon.dmg"):
            path = self.folder / f"PiNT-Live-{tag}-{name}"
            path.write_bytes(name.encode())
            for file in (path, checksum(path)):
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                assets.append(dict(name=file.name, size=file.stat().st_size, id=100 + len(assets),
                                   state="uploaded", digest="sha256:" + digest))
        title, notes = publisher.release_copy(tag)
        self.draft = dict(id=23, tag_name=tag, target_commitish=self.commit, name=title, body=notes,
                          html_url=self.url, draft=True, prerelease="-" in tag, published_at=None,
                          assets=assets)

    def dispatch(self, **overrides):
        os.environ.update(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main")
        inputs = dict(tag=self.tag, ref="", publish="true")
        inputs.update(overrides)
        self.event.write_text(json.dumps(dict(ref="refs/heads/main", inputs=inputs,
                                              repository={"full_name": "example/live"})))
        return dict(ref="refs/heads/main", object=dict(type="commit", sha=self.commit))

    def publish(self, *responses):
        self.gh.reset_mock()
        self.gh.side_effect = [r if isinstance(r, (str, Exception)) else json.dumps(r) for r in responses]
        publisher.publish(self.tag, self.commit, self.folder)

    def rejected(self, *responses):
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            self.publish(*responses)
        self.assertFalse(any("PATCH" in c.args for c in self.gh.call_args_list))
        self.assertTrue(all(c.args[0] == "api" or c.args[:2] == ("release", "create")
                            for c in self.gh.call_args_list))

    def reject_draft(self, draft):
        for stage in ("listed", "final"):
            with self.subTest(stage=stage):
                if stage == "listed":
                    self.rejected(self.ref, [[]], self.url, [[draft]])
                else:
                    self.rejected(self.ref, [[]], self.url, [[self.draft]], self.ref, draft)

    def test_only_verified_new_draft_can_be_published(self):
        sha = "f" * 40
        ref = dict(self.ref, object=dict(type="tag", sha=sha))
        annotated = dict(sha=sha, tag=self.tag, object=self.ref["object"])
        reordered = dict(self.draft, assets=self.draft["assets"][::-1])
        self.publish(ref, annotated, [[]], self.url + "\n", [[self.draft]],
                     ref, annotated, reordered, "published")
        calls = [c.args for c in self.gh.call_args_list]
        create, publish = [args for args in calls if args[0] == "release" or "--method" in args]
        self.assertEqual(create[:3], ("release", "create", self.tag))
        self.assertIn("--draft", create)
        self.assertIn("--verify-tag", create)
        self.assertNotIn("--clobber", create)
        self.assertEqual(create[create.index("--target") + 1], self.commit)
        self.assertIn("Fibre health", create[create.index("--title") + 1])
        notes = create[create.index("--notes") + 1]
        self.assertIn("/blob/v1.6.0/docs/fibre.md", notes)
        self.assertNotIn("## v1.5.0", notes)
        self.assertEqual(set(create[-6:]), {str(file) for file in self.folder.iterdir()})
        self.assertEqual(calls[-2], ("api", self.path))
        self.assertEqual(publish, ("api", "--method", "PATCH", self.path, "-F", "draft=false",
                                   "-f", "make_latest=true"))
        self.assertEqual(self.head.call_count, 2)
        self.assertEqual(self.diff.call_count, 2)

    def test_manual_publish_checks_branch_twice_and_prerelease_never_becomes_latest(self):
        self.folder = self.folder.parent / "beta"
        self.folder.mkdir()
        self.prepare("v0.7.0-beta.4")
        branch = self.dispatch()
        self.publish(branch, self.ref, [[]], self.url, [[self.draft]], branch, self.ref,
                     self.draft, "published")
        calls = [c.args for c in self.gh.call_args_list]
        self.assertEqual(calls.count(("api", "repos/{owner}/{repo}/git/ref/heads/main")), 2)
        self.assertIn("--prerelease", calls[3])
        self.assertIn("make_latest=false", calls[-1])

    def test_existing_public_release_draft_or_inconclusive_lookup_never_writes(self):
        for response in ([[], [self.draft]], [[dict(self.draft, draft=False)]], [], "null",
                         "invalid", [[{}]], [None], subprocess.CalledProcessError(1, "gh")):
            with self.subTest(response=type(response).__name__):
                self.rejected(self.ref, response)
                self.assertEqual(self.gh.call_count, 2)
                self.assertTrue(all(c.args[0] == "api" and "--method" not in c.args
                                    for c in self.gh.call_args_list))

    def test_no_missing_ambiguous_or_unrelated_creation(self):
        for listed in ([[]], [[self.draft, self.draft]], [[dict(self.draft, html_url="other")]]):
            self.rejected(self.ref, [[]], self.url, listed)
        self.rejected(self.ref, [[]], subprocess.CalledProcessError(1, "gh"))

    def test_stale_requests_and_wrong_repository_fail_before_lookup(self):
        for key, value in (("GITHUB_SHA", self.other), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("GITHUB_RUN_ATTEMPT", ""), ("GITHUB_EVENT_NAME", "pull_request"),
                           ("GITHUB_REF", "refs/heads/main"), ("RELEASE_TAG", "v0.1.0"),
                           ("GH_REPO", "other/repo")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                self.rejected()
                self.gh.assert_not_called()

    def test_only_new_unforced_tag_push(self):
        for change in (dict(created=False), dict(deleted=True), dict(forced=True),
                       dict(ref="refs/tags/v0.1.0"), dict(after="")):
            with self.subTest(change=change):
                self.event.write_text(json.dumps(dict(self.push, **change)))
                self.rejected()
                self.gh.assert_not_called()
        self.event.write_text(json.dumps(dict(self.push, after=self.other)))
        self.rejected(self.ref)
        self.assertEqual(self.gh.call_count, 1)

    def test_trial_or_unapproved_dispatch_never_publishes(self):
        for change in (dict(publish=False), dict(publish="false"), dict(publish=1),
                       dict(tag="v0.1.0"), dict(ref="trial"), dict(ref=" ")):
            with self.subTest(change=change):
                self.dispatch(**change)
                self.rejected()
                self.gh.assert_not_called()

    def test_manual_dispatch_branch_must_still_point_at_the_tested_commit(self):
        branch = self.dispatch(publish=True)
        moved = dict(branch, object=dict(type="commit", sha=self.other))
        self.rejected(moved)
        self.rejected(branch, self.ref, [[]], self.url, [[self.draft]], moved)

    def test_conflicting_dispatch_ref_or_repository_stops_before_lookup(self):
        self.dispatch()
        event = json.loads(self.event.read_text())
        for change in (dict(ref="refs/heads/moved"), dict(repository={"full_name": "other/repo"}),
                       dict(inputs=None)):
            self.event.write_text(json.dumps(dict(event, **change)))
            self.rejected()
            self.gh.assert_not_called()

    def test_dispatch_for_exact_tag_and_short_ref_is_valid(self):
        self.dispatch()
        event = json.loads(self.event.read_text())
        os.environ["GITHUB_REF"] = self.ref["ref"]
        self.event.write_text(json.dumps(dict(event, ref=self.tag)))
        self.publish(self.ref, [[]], self.url, [[self.draft]], self.ref, self.draft, "published")
        self.assertIn("PATCH", self.gh.call_args_list[-1].args)

    def test_wrong_checkout_or_dirty_notes_stop_before_create_and_before_publish(self):
        self.head.return_value = self.other
        self.rejected()
        self.gh.assert_not_called()
        self.head.side_effect = [self.commit, self.other]
        self.rejected(self.ref, [[]], self.url, [[self.draft]])
        self.head.side_effect = None
        self.head.return_value = self.commit
        self.diff.side_effect = [subprocess.CalledProcessError(1, "git"), None,
                                 subprocess.CalledProcessError(1, "git")]
        self.rejected()
        self.gh.assert_not_called()
        self.rejected(self.ref, [[]], self.url, [[self.draft]])

    def test_wrong_tag_before_or_after_creation_never_publishes(self):
        wrong = dict(self.ref, object=dict(type="commit", sha=self.other))
        for change in (wrong, dict(self.ref, ref="refs/tags/v0.1.0"),
                       subprocess.CalledProcessError(1, "gh")):
            self.rejected(change)
            self.rejected(self.ref, [[]], self.url, [[self.draft]], change)

    def test_retargeted_annotation_even_on_same_commit_stops_publication(self):
        sha = "f" * 40
        annotated = dict(self.ref, object=dict(type="tag", sha=sha))
        detail = dict(sha=sha, tag=self.tag, object=self.ref["object"])
        self.rejected(self.ref, [[]], self.url, [[self.draft]], annotated, detail)
        self.rejected(annotated, dict(detail, tag="v1.0.1"))
        self.rejected(annotated, dict(detail, object=dict(type="commit", sha=self.other)))

    def test_draft_title_notes_identity_and_status_are_checked_twice(self):
        for change in (dict(name="other"), dict(body=self.draft["body"] + "\n"), dict(body=None),
                       dict(target_commitish="main"), dict(tag_name="v0.1.0"),
                       dict(draft=False), dict(draft=1), dict(prerelease=True),
                       dict(published_at="today"), dict(id=True), dict(html_url="other")):
            with self.subTest(change=list(change)):
                self.reject_draft(dict(self.draft, **change))

    def test_omitted_metadata_or_digest_stops_both_draft_reads(self):
        for field in self.draft:
            with self.subTest(field=field):
                draft = self.draft.copy()
                del draft[field]
                self.reject_draft(draft)
        for field in self.draft["assets"][0]:
            with self.subTest(asset_field=field):
                draft = deepcopy(self.draft)
                del draft["assets"][0][field]
                self.reject_draft(draft)

    def test_unknown_creation_url_stops_before_lookup_of_a_draft(self):
        for url in ("", self.url.replace("example/live", "other/repo"), self.url + "\n" + self.url):
            self.rejected(self.ref, [[]], url)
            self.assertEqual(self.gh.call_count, 3)

    def test_final_read_requires_original_draft_and_upload_ids(self):
        replaced = deepcopy(self.draft)
        replaced["assets"][0]["id"] += 51
        for current in (replaced, dict(self.draft, id=24), subprocess.CalledProcessError(1, "gh")):
            self.rejected(self.ref, [[]], self.url, [[self.draft]], self.ref, current)

    def test_missing_extra_duplicate_or_renamed_uploads_stop_publication(self):
        assets = self.draft["assets"]
        for changed in (assets[:-1], assets + [assets[0]], assets[:-1] + [assets[0]],
                        [dict(assets[0], name="other.exe")] + assets[1:], []):
            self.reject_draft(dict(self.draft, assets=changed))

    def test_every_package_and_checksum_must_match_on_both_remote_reads(self):
        for i, item in enumerate(self.draft["assets"]):
            for change in (dict(digest=None), dict(digest="sha256:" + "0" * 64),
                           dict(state="starter"), dict(size=item["size"] + 1),
                           dict(id=0), dict(id=100 + (i + 1) % 6)):
                with self.subTest(name=item["name"], change=change):
                    changed = deepcopy(self.draft)
                    changed["assets"][i].update(change)
                    self.reject_draft(changed)

    def test_local_package_and_checksum_contents_checked_before_lookup(self):
        package, sidecar = [self.folder / item["name"] for item in self.draft["assets"][:2]]
        for file, contents in ((package, b"X" * package.stat().st_size),
                               (sidecar, sidecar.read_bytes().replace(b"Windows", b"Another")),
                               (sidecar, b""), (sidecar, sidecar.read_bytes() * 2)):
            with self.subTest(file=file.name):
                original = file.read_bytes()
                file.write_bytes(contents)
                self.rejected()
                self.gh.assert_not_called()
                file.write_bytes(original)

    def test_extra_and_missing_local_files_rejected_before_lookup(self):
        extra = self.folder / "unexpected"
        extra.write_text("extra")
        self.rejected()
        self.gh.assert_not_called()
        extra.unlink()
        (self.folder / self.draft["assets"][0]["name"]).unlink()
        self.rejected()
        self.gh.assert_not_called()

    def test_unreviewed_ambiguous_or_missing_notes_never_create_a_draft(self):
        with patch.object(publisher, "ROOT", self.folder.parent):
            notes = self.folder.parent / "RELEASE_NOTES.md"
            section = f"## {self.tag} (Stable)\n\nExample"
            for text in ("", section.replace("Stable", "Local candidate"), section + "\n---\n" + section):
                notes.write_text(text)
                self.rejected()
                self.gh.assert_not_called()


class WorkflowTests(unittest.TestCase):
    def test_trial_and_publish_gates_remain_in_their_respective_jobs(self):
        workflow = (publisher.ROOT / ".github/workflows/desktop-release.yml").read_text(encoding="utf-8")
        top, jobs = workflow.split("\njobs:\n")
        source, jobs = jobs.split("\n  build:\n")
        build, publish = jobs.split("\n  publish:\n")

        def ordered(job, *steps):
            lines = [line.strip() for line in job.splitlines()]
            position = -1
            for step in steps:
                position = lines.index(step, position + 1)

        ordered(top, "publish:", "type: boolean", "default: false", "push:", "tags:", '- "v*"',
                "permissions:", "contents: read")
        self.assertIn('git rev-parse HEAD', source)
        pin = "ref: ${{ needs.source.outputs.commit }}"
        ordered(build, "needs: source", "target: Windows-x64", "target: macOS-Apple-Silicon",
                "target: macOS-Intel", pin, "persist-credentials: false",
                "run: python -m unittest discover -s tests -v",
                'run: python scripts/build_release.py --tag "$RELEASE_TAG"',
                "- name: Upload release assets")
        self.assertEqual(workflow.count("contents: write"), 1)
        self.assertEqual(workflow.count("GH_TOKEN:"), 1)
        self.assertNotIn("continue-on-error:", workflow)
        ordered(publish, "needs: [source, build]",
                "if: github.event_name == 'push' || (inputs.publish && !inputs.ref)",
                "contents: write", "BUILD_COMMIT: ${{ needs.source.outputs.commit }}",
                'test "$GITHUB_RUN_ATTEMPT" = 1', 'test "$BUILD_COMMIT" = "$GITHUB_SHA"',
                "- uses: actions/checkout@v4", pin, "persist-credentials: false",
                'test "$(git rev-parse HEAD)" = "$BUILD_COMMIT"',
                "git diff --quiet HEAD -- scripts RELEASE_NOTES.md",
                "- name: Download all native release assets", "sha256sum --check ./*.sha256.txt",
                "GH_TOKEN: ${{ github.token }}",
                'run: python3 -m scripts.publish_release "$RELEASE_TAG" "$BUILD_COMMIT"')
