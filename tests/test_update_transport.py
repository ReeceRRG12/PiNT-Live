"""Verify the HTTPS boundary without making network requests."""

import ssl
import unittest
from unittest.mock import MagicMock, patch

from pint_live import updates


ASSET = updates._DOWNLOAD + "v0.7.0/PiNT-Live-v0.7.0-Windows-x64.exe"
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/test?sig=opaque"


def _response(code, location=None):
    response = MagicMock(status=code)
    response.__enter__.return_value = response
    response.getheader.return_value = location
    return response


class UpdateTransportTests(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch.object(updates, "HTTPSConnection"))
        self.conn = self.https.return_value

    def test_only_https_github_asset_redirect_with_certificate_checks(self):
        self.conn.getresponse.side_effect = [_response(302, CDN), _response(200)]
        with updates._get(ASSET) as response:
            self.assertEqual(response.status, 200)
        self.assertEqual([c.args[0] for c in self.https.call_args_list],
                         ["github.com", "release-assets.githubusercontent.com"])
        for request in self.https.call_args_list:
            context = request.kwargs["context"]
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertGreater(request.kwargs["timeout"], 0)
        self.assertEqual(self.conn.request.call_args.args[1], "/github-production-release-asset/test?sig=opaque")
        self.assertEqual(self.conn.close.call_count, 2)

    def test_reject_untrusted_initial_addresses_before_connecting(self):
        for url in ("http://github.com/", "https://github.com/other/repo", CDN,
                    "https://api.github.com.evil.test/", "file:///tmp/package"):
            with self.assertRaises(updates.UpdateError), updates._get(url):
                pass
        self.https.assert_not_called()

    def test_no_untrusted_redirects_or_api_redirects(self):
        for location in (CDN.replace("https", "http"), CDN.replace(".com", ".com.example.org"),
                         CDN.replace(".com", ".com@evil.test"), CDN.replace(".com", ".com:8000"),
                         "file:///tmp/download", "https://github.com/unrelated", ""):
            self.https.reset_mock()
            self.conn.getresponse.return_value = _response(302, location)
            with self.subTest(location=location), self.assertRaises(updates.UpdateError), updates._get(ASSET):
                pass
            self.https.assert_called_once()
        self.conn.getresponse.return_value = _response(302, CDN)
        with self.assertRaises(updates.UpdateError), updates._get(updates._RELEASES):
            pass

    def test_repeated_redirect_or_non_success_response_is_rejected(self):
        for status in (302, 403, 404, 429, 500, 206):
            self.conn.getresponse.side_effect = [_response(302, CDN), _response(status, CDN)]
            with self.assertRaises(updates.UpdateError), updates._get(ASSET):
                pass


if __name__ == "__main__":
    unittest.main()
