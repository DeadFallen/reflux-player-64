"""Small offline fixtures for the official ZIP acquisition and package seed."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from e050_fetch_ue import fetch
from e050_seed_ue_package import seed
from ue_zip_probe import Stop


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, length, etag):
        super().__init__(data)
        self.headers = {"ETag": etag, "Content-Length": str(length)}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class ImportTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.output = Path(work.name) / "ue.zip"
        self.data = b"fixture not the engine"
        self.url = "https://fixture.example/ue.zip?signature=synthetic"
        self.host = "fixture.example"

    def run_fetch(self, response, expected=""):
        with patch("e050_fetch_ue.ZIP_BYTES", len(self.data)), \
                patch("e050_fetch_ue.Remote") as remote, patch("e050_fetch_ue.DiskBudget"), \
                patch("e050_fetch_ue.http.client.HTTPSConnection") as https:
            remote.return_value.size = len(self.data)
            remote.return_value.etag = '"fixture"'
            request = https.return_value
            request.getresponse.return_value = response
            result = fetch(self.url, self.host, self.output, expected)
            self.assertEqual(request.request.call_args.args[1], "/ue.zip?signature=synthetic")
            self.assertEqual(request.request.call_args.kwargs["headers"]["If-Match"], '"fixture"')
            return result

    def test_digest_and_atomic_publish(self):
        expected = hashlib.sha256(self.data).hexdigest()
        actual, _ = self.run_fetch(Response(self.data, len(self.data), '"fixture"'), expected)
        self.assertEqual(self.output.read_bytes(), self.data)
        self.assertEqual(actual, expected)
        self.assertFalse(self.output.with_suffix(".partial").exists())

    def test_refuses_changed_etag_short_body_wrong_hash_and_redirect(self):
        redirect = Response(b"", 0, '"fixture"')
        redirect.status = 302
        for response, sha, reason in (
            (Response(self.data, len(self.data), '"changed"'), "", "identity changed"),
            (Response(self.data[:-1], len(self.data), '"fixture"'), "", "Short UE ZIP transfer"),
            (Response(self.data, len(self.data), '"fixture"'), "0" * 64, "SHA-256 differs"),
            (redirect, "", "HTTP 302"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(Stop, reason):
                self.run_fetch(response, sha)
            self.assertFalse(self.output.exists())
            self.assertFalse(self.output.with_suffix(".partial").exists())

    def test_refuses_another_host_before_network(self):
        with patch("e050_fetch_ue.Remote") as remote, self.assertRaisesRegex(Stop, "approved HTTPS"):
            fetch(self.url, "another.example", self.output)
        remote.assert_not_called()

    def test_seed_only_synthetic_and_refuses_existing_package(self):
        with patch("e050_seed_ue_package.PrivateRegistry") as client:
            reg = client.return_value
            reg.package_metadata.return_value = None
            seed("fictional-pat")
            blobs, manifest, tag = reg.push.call_args.args
            self.assertLess(sum(map(len, blobs.values())) + len(manifest), 16 * 1024**2)
            self.assertEqual(tag, "synthetic-seed")
            reg.private_package.assert_called_once()
            reg.check_private.assert_called_once()
            reg.reset_mock()
            reg.package_metadata.return_value = {"visibility": "private"}
            with self.assertRaisesRegex(Exception, "already exists"):
                seed("fictional-pat")
            reg.push.assert_not_called()


if __name__ == "__main__":
    unittest.main()
