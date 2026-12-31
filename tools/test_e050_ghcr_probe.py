import contextlib
import hashlib
import io
import json
import os
import unittest
import zipfile
from unittest.mock import mock_open, patch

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
                       "simulated_cutoff=rejected", "zip_crc=verified", "restore=verified"):
            self.assertIn(result, out.getvalue())
        with self.assertRaises(probe.ProbeError):
            probe.recovery(blobs.__getitem__, manifest + b" ", probe.digest(manifest), *keys, src,
                           lambda name: self.fail("unexpected download"))

    def test_bootstrap_publishes_to_fixed_package_without_owner_key(self):
        env = {"E050_REGISTRY_TOKEN": "fixture-token", "GITHUB_ACTOR": "DeadFallen",
               "GITHUB_RUN_ID": "501", "GITHUB_OUTPUT": "outputs",
               "E050_TEST_KEY": "intentionally-invalid", "E050_PACKAGE_APPROVED": "ignored"}
        with patch.dict(os.environ, env, clear=True), patch("sys.argv", ["probe", "bootstrap-publish"]), \
                patch.object(probe, "Registry") as client, patch.object(probe, "keys", wraps=probe.keys) as derive, \
                patch("builtins.open", mock_open()), contextlib.redirect_stdout(io.StringIO()):
            reg = client.return_value
            reg.authorize.return_value = (200, "auth-fixture")
            self.assertEqual(probe.main(), 0)
            client.assert_called_once_with(probe.BOOTSTRAP_PACKAGE)
            self.assertEqual(derive.call_args.args[0], probe.BOOTSTRAP_KEY)
            self.assertEqual(reg.push.call_args.args[2], "bootstrap-501")
        registry = probe.Registry(probe.BOOTSTRAP_PACKAGE)
        self.assertIn("/deadfallen/e050-oci-bootstrap-fixture/", registry.url("manifests", "fixture"))
        with self.assertRaises(probe.ProbeError):
            probe.Registry("unexpected/engine")

    def test_upload_relative_location_uses_request_base(self):
        registry = probe.Registry(probe.BOOTSTRAP_PACKAGE)
        name = "sha256:" + "1" * 64
        manifest = b"fixture"
        with patch.object(registry, "request", side_effect=[
            (202, {"Location": "session?state=opaque"}, b""),
            (201, {}, b""),
            (201, {"Docker-Content-Digest": probe.digest(manifest)}, b""),
        ]) as request:
            registry.push({name: b"chunk"}, manifest, "fixture")
        url = request.call_args_list[1].args[1]
        self.assertIn(f"/v2/{probe.BOOTSTRAP_PACKAGE}/blobs/uploads/session?state=opaque&digest=", url)

    def test_upload_ghcr_singular_location(self):
        registry = probe.Registry(probe.BOOTSTRAP_PACKAGE)
        name = "sha256:" + "1" * 64
        manifest = b"fixture"
        location = f"/v2/{probe.BOOTSTRAP_PACKAGE}/blobs/upload/session?state=opaque"
        with patch.object(registry, "request", side_effect=[
            (202, {"Location": location}, b""),
            (201, {}, b""),
            (201, {"Docker-Content-Digest": probe.digest(manifest)}, b""),
        ]) as request:
            registry.push({name: b"chunk"}, manifest, "fixture")
        self.assertIn(location + "&digest=", request.call_args_list[1].args[1])

    def test_upload_unsafe_location_stops_before_blob(self):
        for headers, reason in (
            ({}, "missing"),
            ({"Location": "https://example.invalid/?opaque"}, "outside registry origin"),
            ({"Location": "/v2/deadfallen/other/blobs/uploads/session"}, "outside fixed package"),
            ({"Location": "/v2/deadfallen/other/blobs/upload/session"}, "outside fixed package"),
            ({"Location": f"/v2/{probe.BOOTSTRAP_PACKAGE}/blobs/upload/%2e%2e%2fother"}, "invalid upload session"),
            ({"Location": f"/v2/{probe.BOOTSTRAP_PACKAGE}/blobs/upload/session#fragment"}, "invalid upload session"),
        ):
            with self.subTest(reason=reason):
                registry = probe.Registry(probe.BOOTSTRAP_PACKAGE)
                with patch.object(registry, "request", return_value=(202, headers, b"")) as request:
                    with self.assertRaisesRegex(probe.ProbeError, reason):
                        registry.push({"sha256:" + "1" * 64: b"chunk"}, b"manifest", "fixture")
                    request.assert_called_once()

    def test_bad_zip_crc_fails_even_when_oci_digests_are_valid(self):
        source = bytearray(probe.original())
        source[30 + len("synthetic.bin")] ^= 1
        source = bytes(source)
        keys = probe.keys(probe.BOOTSTRAP_KEY, bytes(32))
        blobs, manifest = probe.image(source, *keys)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(zipfile.BadZipFile, "Bad CRC"):
            probe.recovery(blobs.__getitem__, manifest, probe.digest(manifest), *keys, source,
                           lambda name: blobs[name][:64])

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

    def test_bootstrap_transport_does_not_weaken_private_gate(self):
        for package, bootstrap in ((probe.BOOTSTRAP_PACKAGE, True), (probe.PACKAGE, False)):
            with self.subTest(package=package):
                registry = probe.Registry(package)
                with patch.object(registry, "check_private") as check, contextlib.redirect_stdout(io.StringIO()):
                    probe.verify_access(registry, "pin", "blob", bootstrap=bootstrap)
                    if bootstrap:
                        check.assert_not_called()
                    else:
                        check.assert_called_once_with("pin", "blob")
        with self.assertRaises(probe.ProbeError):
            probe.verify_access(probe.Registry(probe.PACKAGE), "pin", "blob", bootstrap=True)

    def test_private_package_rejects_source_repository_pull_grant(self):
        registry = probe.Registry(probe.PRIVATE_PACKAGE)
        self.assertIn("/deadfallen/e050-oci-private-fixture/", registry.url("manifests", "fixture"))
        with patch.object(registry, "authorize", return_value=(200, "source-token")), \
                patch.object(registry.opener, "open", return_value=Response(200)), \
                self.assertRaisesRegex(probe.ProbeError, "HTTP 200"):
            registry.check_repository_denied("sha256:" + "1" * 64, "sha256:" + "2" * 64, "basic")

    def test_private_package_accepts_denied_source_repository_pull(self):
        registry = probe.Registry(probe.PRIVATE_PACKAGE)
        with patch.object(registry, "authorize", return_value=(200, "source-token")), \
                patch.object(registry.opener, "open", side_effect=[Response(401), Response(403)]) as get, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            registry.check_repository_denied("sha256:" + "1" * 64, "sha256:" + "2" * 64, "basic")
        self.assertEqual(get.call_count, 2)
        self.assertIn("source_repo_object_http=401/403", out.getvalue())
        self.assertNotIn("source-token", out.getvalue())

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
