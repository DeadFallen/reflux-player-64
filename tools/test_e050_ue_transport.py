"""Private UE transport tests with simulated responses, no GitHub credentials."""
import io
import unittest
from unittest.mock import patch

from e050_ghcr_probe import ProbeError
from e050_layer_stream import Descriptor
from e050_ue_transport import PrivateRegistry


class Reply(io.BytesIO):
    def __init__(self, code, headers=None, data=b""):
        super().__init__(data)
        self.code = code
        self.headers = headers or {}


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.blob = Descriptor("sha256:" + "1" * 64, 4)
        self.registry = PrivateRegistry("basic-credential", False)
        self.registry.token = "read-token"

    def test_expired_cdn_url_is_renewed_without_forwarding_bearer(self):
        with patch.object(self.registry.opener, "open", side_effect=[
            Reply(307, {"Location": "https://pkg-containers.githubusercontent.com/expired?sig=opaque"}),
            Reply(403),
            Reply(307, {"Location": "https://pkg-containers.githubusercontent.com/new?sig=opaque"}),
            Reply(200, {"Content-Length": "4"}, b"blob"),
        ]) as open_url:
            with self.registry.open_blob(self.blob) as received:
                self.assertEqual(received.read(), b"blob")
        requests = [item.args[0] for item in open_url.call_args_list]
        self.assertEqual([r.has_header("Authorization") for r in requests], [True, False, True, False])

    def test_refuses_untrusted_cdn_and_incorrect_length(self):
        for result, error in (
            (Reply(307, {"Location": "https://unrelated.example?sig=opaque"}), "unexpected transport destination"),
            (Reply(200, {"Content-Length": "5"}), "blob length changed"),
        ):
            with self.subTest(error=error), patch.object(self.registry.opener, "open", return_value=result) as opener:
                with self.assertRaisesRegex(ProbeError, error), self.registry.open_blob(self.blob):
                    self.fail("An unverified response was returned")
                opener.assert_called_once()

    def test_stream_upload_uses_bounded_length_and_verifies_receipt(self):
        with self.assertRaisesRegex(ProbeError, "Read-only"):
            self.registry.store_blob(self.blob, io.BytesIO(b"blob"))
        writer = PrivateRegistry("basic-credential", True)
        writer.token = "write-token"
        with patch.object(writer, "refresh"), patch.object(writer, "start_upload",
                return_value="https://ghcr.io/v2/deadfallen/reflux-player-ue-584/blobs/uploads/session"), \
                patch.object(writer.opener, "open", side_effect=[
                    Reply(201, {"Docker-Content-Digest": self.blob.digest}), Reply(201),
                ]) as opener:
            writer.store_blob(self.blob, io.BytesIO(b"blob"))
            request = opener.call_args.args[0]
            self.assertEqual(request.get_header("Content-length"), "4")
            self.assertIsInstance(request.data, io.BytesIO)
            with self.assertRaisesRegex(ProbeError, "not confirmed"):
                writer.store_blob(self.blob, io.BytesIO(b"blob"))


if __name__ == "__main__":
    unittest.main()
