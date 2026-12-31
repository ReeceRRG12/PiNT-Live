"""Synthetic workspace envelopes and poll records. Everything stays in memory."""

import json
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from pint_live import __version__, bounded_json as wire, workspace_codec as codec
from pint_live.saved_poll import poll_document
from scripts import (
    device_example, fibre_example, map_example, multicast_example, poe_example, suspect_example, vlan_example,
)


PHRASE = "  Synthétique 密碼 🎛  "


def targets():
    return [
        {"host": "stage.example.invalid", "vendor": "Cisco IOS"},
        {"host": "2001:db8::5", "vendor": "HP/Aruba"},
        {"host": "192.0.2.44", "vendor": "Ruckus"},
        {"host": "192.0.2.44", "vendor": "Ruckus"},
    ]


class EnvelopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.envelope = codec.seal(PHRASE, PHRASE, targets=targets())

    def test_targets_only_preserve_order_duplicates_and_fresh_randomness(self):
        first = self.envelope
        self.assertEqual(codec.unlock(first, PHRASE), {
            "schema": 1, "writer": __version__, "poll": None, "targets": targets(),
        })
        second = codec.seal(PHRASE, PHRASE, targets=targets())
        self.assertNotEqual(first[10:26], second[10:26])
        self.assertNotEqual(first[26:38], second[26:38])
        self.assertNotEqual(first[38:], second[38:])

    def test_combined_round_trip_and_independent_v1_reader(self):
        sample = poe_example.sample()
        sample.switches[0].raw_outputs["show version"] = "synthetic raw output"
        poll = poll_document(sample)
        self.assertNotIn("raw_outputs", poll["switches"][0])
        expected = {"schema": 1, "writer": __version__, "poll": poll, "targets": targets()}
        blob = codec.seal(PHRASE, PHRASE, poll=poll, targets=targets())
        self.assertEqual(codec.unlock(blob, PHRASE), expected)
        for text in (PHRASE, "192.0.2.1", "stage.example.invalid", "pint-live-poll"):
            self.assertNotIn(text.encode(), blob)

        # Pin the format independently of the writer, including the entire header as AAD.
        header = blob[:38]
        self.assertEqual(header[:10], b"PINTWSP\x00\x01\x01")
        key = Argon2id(salt=header[10:26], length=32, memory_cost=65536,
                       iterations=3, lanes=4).derive(PHRASE.encode())
        payload = AESGCM(key).decrypt(header[26:], blob[38:], header)
        self.assertEqual(json.loads(payload), expected)
        self.assertEqual(len(blob), 38 + len(payload) + 16)

    def test_wrong_phrase_and_tampering_fail_identically_before_parsing(self):
        original = self.envelope
        cases = [(original, PHRASE.strip()), (original[:-1], PHRASE), (original + b"x", PHRASE)]
        for offset in (10, 26, 38, len(original) - 1):  # salt, nonce, ciphertext, tag
            changed = bytearray(original)
            changed[offset] ^= 1
            cases.append((bytes(changed), PHRASE))
        with patch.object(wire, "decode", side_effect=AssertionError("Unauthenticated content")):
            for index, (blob, phrase) in enumerate(cases):
                with self.subTest(case=index):
                    with self.assertRaises(codec.CannotUnlock) as error:
                        codec.unlock(blob, phrase)
                    self.assertIsNone(error.exception.__context__)
                    self.assertEqual(str(error.exception),
                                     "Cannot unlock this workspace. Check the passphrase or try another copy.")

    def test_post_authentication_schema_is_mandatory(self):
        # Simulate a successful provider return to exercise only the inner validation.
        valid = {"schema": 1, "writer": "2.1.3", "poll": None, "targets": targets()}
        with patch.object(codec, "_aead") as provider:
            decrypt = provider.return_value.decrypt
            decrypt.return_value = wire.encode(valid)
            self.assertEqual(codec.unlock(self.envelope, PHRASE), valid)
            for change in ({"schema": True}, {"schema": 2}, {"password": "hidden"}, {"targets": []}):
                decrypt.return_value = wire.encode(valid | change)
                with self.subTest(fields=change.keys()), self.assertRaises(codec.InvalidData):
                    codec.unlock(self.envelope, PHRASE)

    def test_busy_or_missing_provider_never_falls_back(self):
        for guard in (codec._operation(), patch.object(codec, "Argon2id", None),
                      patch.object(codec, "AESGCM", None)):
            with guard:
                with self.assertRaises(codec.Unavailable):
                    codec.seal(PHRASE, PHRASE, targets=targets())
                with self.assertRaises(codec.Unavailable):
                    codec.unlock(self.envelope, PHRASE)

    def test_memory_failure_releases_lock_and_hides_internal_details(self):
        for module, name in ((wire, "encode"), (wire, "decode"), (codec, "_password"), (codec, "_aead")):
            with self.subTest(stage=name), patch.object(module, name, side_effect=MemoryError("hidden")):
                with self.assertRaises(codec.Unavailable) as error:
                    codec.seal(PHRASE, PHRASE, targets=targets())
                self.assertEqual(str(error.exception), "Workspace operation needs more memory.")
                self.assertIsNone(error.exception.__context__)
        with patch.object(codec, "_aead", side_effect=MemoryError("hidden")):
            with self.assertRaisesRegex(codec.Unavailable, "needs more memory"):
                codec.unlock(self.envelope, PHRASE)
        self.assertFalse(codec._busy.locked())


class PayloadTests(unittest.TestCase):
    def setUp(self):
        # Exercise the same preflight and schema checks without deriving keys for each fixture.
        guard = patch.object(codec, "_aead", side_effect=AssertionError("Unexpected key derivation"))
        guard.start()
        self.addCleanup(guard.stop)

    def assertPollPreserved(self, poll):
        doc = codec._payload(codec._pack(poll, []))
        self.assertEqual(doc["targets"], [])
        self.assertIsNot(doc["poll"], poll)
        self.assertEqual(doc["poll"], poll)

    def assertPollRefused(self, poll):
        with self.assertRaises(codec.InvalidData):
            codec.seal(PHRASE, PHRASE, poll=poll)

    def test_current_and_legacy_poll_projection(self):
        samples = [map_example.sample(), poe_example.sample(), fibre_example.sample(),
                   *suspect_example.sample(), device_example.sample(), device_example.sample(True)]
        for example in (vlan_example, multicast_example):
            samples.extend(example.sample(case) for case in example.CASES)
        for index, sample in enumerate(samples):
            with self.subTest(example=index):
                self.assertPollPreserved(poll_document(sample))
        old = poll_document(map_example.sample())
        old["app_version"] = "1.0.1"
        del old["switches"][0]["interfaces"][0]["voice_vlan"], old["switches"][0]["lags"][0]["pvid"]
        self.assertPollPreserved(old)

    def test_reject_bad_password_or_envelope_before_derivation(self):
        for bad in ("", " " * 20, "short", "π" * 513, "\udfff" * 16, b"invalid"):
            with self.assertRaises(codec.InvalidData):
                codec.seal(bad, bad, targets=targets())
        with self.assertRaises(codec.InvalidData):
            codec.seal(PHRASE, PHRASE.strip(), targets=targets())
        with self.assertRaises(codec.InvalidData):
            codec.seal(PHRASE, PHRASE)
        for prefix in (b"wrong", codec.MAGIC + b"\x02\x01", codec.MAGIC + b"\x01\x00"):
            with self.assertRaises(codec.Unsupported):
                codec.unlock(prefix + bytes(64), PHRASE)
        with patch.object(wire, "MAX_BYTES", 5):
            for size in (54, 60):
                with self.assertRaises(codec.InvalidData):
                    codec.unlock(codec.PREFIX + bytes(size - 10), PHRASE)

    def test_no_credentials_imports_or_unreviewed_fields(self):
        poll = poll_document(map_example.sample())
        switch = poll["switches"][0]
        for key in ("username", "password", "enable_password", "ssh_key", "known_hosts", "approval", "row_id",
                    "raw_outputs", "arp", "dhcp", "port_baseline", "path", "retry", "future_field"):
            with self.subTest(field=key):
                with self.assertRaises(codec.InvalidData):
                    codec.seal(PHRASE, PHRASE, targets=[targets()[0] | {key: "hidden"}])
                for node in (poll, switch, switch["interfaces"][0], switch["neighbors"][0]):
                    with patch.dict(node, {key: "hidden"}):
                        self.assertPollRefused(poll)

    def test_target_validation_is_local_and_bounded(self):
        for host in ("localhost", "127.1", "::ffff:127.0.0.1", "224.0.0.7", "fe80::1%en0",
                     "user@host", "host:22", "bad\nname", "192.0.2.01"):
            with self.subTest(host=host), self.assertRaises(codec.InvalidData):
                codec.seal(PHRASE, PHRASE, targets=[{"host": host, "vendor": "Ruckus"}])
        with self.assertRaises(codec.InvalidData):
            codec.seal(PHRASE, PHRASE, targets=[{"host": "edge.invalid", "vendor": "Unknown"}])
        with self.assertRaises(ValueError):
            codec.schema.validate({"schema": 1, "writer": __version__, "poll": None,
                                   "targets": [targets()[0]] * 4097})

    def test_neighbour_evidence_cannot_promote_descriptions_or_change_typed_ids(self):
        poll = poll_document(map_example.sample())
        rows = poll["switches"][0]["neighbors"]
        lldp = next(row for row in rows if row["protocol"] == "LLDP")
        fdp = next(row for row in rows if row["protocol"] == "CDP/FDP")
        lldp.update(port_source="Port description", port_description=lldp["remote_port"],
                    issue="Unverified port description")
        fdp.update(port_source="Port ID (outgoing port)", port_id=fdp["remote_port"],
                   issue="Conflicting neighbour report")
        self.assertPollPreserved(poll)
        for row, change in ((lldp, {"issue": ""}), (lldp, {"remote_port": "Gi1/0/9"}),
                            (fdp, {"port_id": "Gi1/0/9"}), (fdp, {"issue": "unreviewed"})):
            with patch.dict(row, change):
                self.assertPollRefused(poll)

    def test_poe_denials_must_agree_with_platform_evidence(self):
        poll = poll_document(poe_example.sample())
        core, _, hp, _ = poll["switches"]
        ports = core["power"]["ports"]
        denied = next(port for port in ports if port["status"] == "Denied")
        with patch.dict(denied, denied=False):
            self.assertPollRefused(poll)
        with patch.dict(denied):
            del denied["denied"]
            self.assertPollRefused(poll)
        with patch.dict(ports[0], denied=True):
            self.assertPollRefused(poll)
        disabled = hp["power"]["ports"][0]
        disabled.update(status="Disabled", denied=True)
        self.assertPollRefused(poll)
        disabled["note"] = "PoE enabled with detection disabled indicates insufficient module power."
        self.assertPollPreserved(poll)

    def test_counter_bounds_and_reviewed_outcomes(self):
        poll = poll_document(suspect_example.sample()[0])
        watch, refused = poll["switches"][0]["counter_runs"]
        with patch.dict(refused, outcome=refused["outcome"] + " hidden"):
            self.assertPollRefused(poll)
        with patch.dict(watch, samples=watch["samples"][:1] * 13):
            self.assertPollRefused(poll)

    def test_configured_and_observed_qos_and_reviewed_reasons(self):
        poll = poll_document(multicast_example.sample())
        av = poll["switches"][0]["av"]
        qos = dict(policy="input AUDIO-IN", handling="preserve", observed_handling="reset",
                   reason="input AUDIO-IN preserves DSCP 34/46/56")
        av["qos"] = {"Gi1/0/1": qos}
        self.assertPollPreserved(poll)
        for field in ("handling", "observed_handling", "policy"):
            with patch.dict(qos, {field: "unexpected"}):
                self.assertPollRefused(poll)
        with patch.dict(qos, reason="Template AV-EDGE · DSCP treatment unresolved"):
            self.assertPollPreserved(poll)

    def test_notes_are_checked_by_shape_and_not_by_wording(self):
        poll = poll_document(poe_example.sample())
        poll["switches"].append(poll_document(fibre_example.sample())["switches"][0])
        poll["switches"].append(poll_document(multicast_example.sample())["switches"][0])
        switch, optics, av = poll["switches"][0], poll["switches"][-2], poll["switches"][-1]
        power = switch["power"]
        places = ((switch["warnings"], None), (power["notes"], None), (power["pools"][0], "note"),
                  (power["ports"][0], "note"), (optics["fibre"]["optics"][0], "note"), (av["av"]["gaps"], None))
        for holder, key in places:
            for text, allowed in (
                    ("show running-config may hide settings (privilege level 1)", True),
                    ("Tx power Low-Alarm. Stage left · Gi1/0/1", True),
                    ("x" * 4096, True), ("x" * 4097, False), ("two\nlines", False), ("bell\x07", False)):
                with self.subTest(place=key or "list", text=text[:30]):
                    before = holder[key] if key else None
                    if key:
                        holder[key] = text
                    else:
                        holder.append(text)
                    try:
                        (self.assertPollPreserved if allowed else self.assertPollRefused)(poll)
                    finally:
                        if key:
                            holder[key] = before
                        else:
                            holder.pop()

    def test_a_poll_keeps_whatever_host_was_typed_but_the_switch_list_does_not(self):
        poll = poll_document(map_example.sample())
        poll["switches"][0]["host"] = "core_sw1"
        poll["unpolled"] = [{"host": "192.0.2.256", "reason": "Refused"}]
        self.assertPollPreserved(poll)
        for host in ("", "bad\nname"):
            with patch.dict(poll["unpolled"][0], host=host):
                self.assertPollRefused(poll)
        rows = [targets()[0], {"host": "core_sw1", "vendor": "Ruckus"}, {"host": "192.0.2.256", "vendor": "Ruckus"}]
        self.assertEqual(codec.schema.refused_host(rows), "core_sw1")
        self.assertEqual(codec.schema.refused_host(targets()), "")
        with self.assertRaises(codec.InvalidData):
            codec.seal(PHRASE, PHRASE, targets=rows)

    def test_a_large_site_fits_and_a_poll_over_the_limit_says_so(self):
        poll = poll_document(map_example.sample())
        entry = {"mac": "0200.0000.0001", "port": "1/1/1", "vlan": "20", "entry_type": "Dynamic"}
        poll["switches"][0]["mac_table"] = [entry] * 30_000       # Over the 250,000 items allowed in v2.2.0.
        self.assertPollPreserved(poll)
        for limit, value in (("MAX_BYTES", 1024 * 1024), ("MAX_ITEMS", 1000)):
            with patch.object(wire, limit, value):
                with self.assertRaisesRegex(codec.InvalidData, "Too large for an encrypted copy. The limit is"):
                    codec.seal(PHRASE, PHRASE, poll=poll)


class BoundedJsonTests(unittest.TestCase):
    def test_duplicate_keys_non_finite_numbers_and_invalid_text(self):
        for raw in (br'{"x":0,"\u0078":1}', br'"\ud800"', b'"\xff"', b"NaN", b"1e999", b"0 0",
                    str(1 << 64).encode(), b"1" * 65):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                wire.decode(raw)

    def test_limits_apply_before_building_the_json_tree(self):
        for limit, value, tree in (("MAX_DEPTH", 2, [[[]]]), ("MAX_ITEMS", 2, {"x": 1}),
                                   ("MAX_TEXT", 3, "ππ"), ("MAX_BYTES", 3, "ab")):
            raw = json.dumps(tree, ensure_ascii=False).encode()
            with self.subTest(limit=limit), patch.object(wire, limit, value):
                with self.assertRaises(ValueError):
                    wire.encode(tree)
                with patch.object(wire.json, "loads", side_effect=AssertionError("Preflight missed limit")):
                    with self.assertRaises(ValueError):
                        wire.decode(raw)

    def test_staging_buffer_cleared_on_success_and_partial_failure(self):
        for item in (1, object()):
            buffer = bytearray()
            with patch.object(wire, "bytearray", return_value=buffer, create=True):
                if item == 1:
                    self.assertEqual(wire.encode([item]), b"[1]")
                else:
                    with self.assertRaises(ValueError):
                        wire.encode([item])
            self.assertEqual(buffer, b"")
