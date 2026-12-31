import contextlib
import hashlib
import io
import json
import unittest
from unittest.mock import patch

import e050_ghcr_probe as probe


class Response(io.BytesIO):
    def __init__(self, status, headers=None, body=b""):
        super().__init__(body)
        self.code = status
        self.headers = headers or {}


class ProbeTest(unittest.TestCase):
    def test_roundtrip_and_negative_checks(self):
        src = probe.original()
        key = bytes(32)
        keys = probe.keys(key, bytes(32))
        self.assertNotEqual(keys, probe.keys(key, bytes([1]) * 32))
        blobs, manifest = probe.image(src, *keys)
        doc = json.loads(manifest)
        self.assertEqual(len(doc["layers"]), 3)
        config = json.loads(blobs[doc["config"]["digest"]])
        self.assertEqual(config["rootfs"]["diff_ids"], [layer["digest"] for layer in doc["layers"]])
        first = doc["layers"][0]["digest"]
        self.assertNotIn(src[:32], blobs[first])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            probe.recovery(blobs.__getitem__, manifest, probe.digest(manifest), *keys, src,
                           lambda name: blobs[name][:64])
        for result in ("wrong_key=rejected", "modified_layer=rejected",
                       "interrupted_layer=rejected", "restore=verified"):
            self.assertIn(result, out.getvalue())
        with self.assertRaises(probe.ProbeError):
            probe.recovery(blobs.__getitem__, manifest + b" ", probe.digest(manifest), *keys, src,
                           lambda name: self.fail("unexpected download"))

    def test_blob_redirect_drops_credentials_and_counts_partial_read(self):
        reg = probe.Registry()
        reg.token = "secret"
        url = f"https://{probe.CDN}/objects/fixture?opaque=redacted"
        with patch.object(reg.opener, "open", side_effect=[
            Response(307, {"Location": url}), Response(200, body=b"ab" * 100)
        ]) as open_url:
            self.assertEqual(reg.get("blobs", "sha256:" + "1" * 64, cut=64), b"ab" * 32)
        first, second = [call.args[0] for call in open_url.call_args_list]
        self.assertTrue(first.has_header("Authorization"))
        self.assertFalse(second.has_header("Authorization"))
        self.assertEqual((reg.in_bytes, reg.requests), (64, 2))

    def test_anonymous_direct_and_bearer_are_both_required(self):
        reg = probe.Registry()
        with patch.object(reg, "authorize", return_value=(200, "anonymous")), \
                patch.object(reg, "request", return_value=(403, {}, b"")) as request, \
                contextlib.redirect_stdout(io.StringIO()):
            reg.check_private("sha256:" + "1" * 64, "sha256:" + "2" * 64)
        self.assertEqual([call.kwargs["bearer"] for call in request.call_args_list],
                         [None, None, "anonymous", "anonymous"])

    def test_public_response_is_rejected_without_fetching_body(self):
        reg = probe.Registry()
        response = Response(200, body=b"unexpected public data")
        with patch.object(reg, "authorize", return_value=(401, None)), \
                patch.object(reg.opener, "open", return_value=response), \
                patch.object(response, "read", side_effect=AssertionError):
            with self.assertRaisesRegex(probe.ProbeError, "unexpected HTTP 200"):
                reg.check_private("sha256:" + "1" * 64, "sha256:" + "2" * 64)

    def test_untrusted_redirect_and_transport_details(self):
        reg = probe.Registry()
        with patch.object(reg.opener, "open", return_value=Response(307, {
            "Location": "https://example.invalid/?secret"
        })), self.assertRaisesRegex(probe.ProbeError, "^unexpected blob redirect$"):
            reg.get("blobs", "sha256:" + hashlib.sha256(b"").hexdigest())


if __name__ == "__main__":
    unittest.main()
