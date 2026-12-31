import contextlib
import io
import os
import unittest
from unittest.mock import patch
import zipfile

import ue_zip_probe as probe


class ProbeTest(unittest.TestCase):
    def setUp(self):
        mock = patch.object(probe.http.client, "HTTPSConnection")
        self.addCleanup(mock.stop)
        self.conn = mock.start().return_value
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 206
        self.url = "https://example.invalid/path?secret=hidden"

    def test_zip64(self):
        buf = io.BytesIO()
        with patch.object(zipfile, "ZIP64_LIMIT", 50), zipfile.ZipFile(buf, "w") as z:
            z.writestr("Engine/Binaries/Linux/UnrealPak", bytes(2048))
            z.writestr("Engine/Binaries/Android/arm64/libTest.so", bytes(64))
        data = buf.getvalue()
        self.assertIn(b"PK\x06\x06", data)
        ranges = []

        def request(method, target, headers):
            a, b = map(int, headers["Range"][6:].split("-"))
            ranges.append((a, b))
            self.response.getheader.side_effect = {
                "Content-Range": f"bytes {a}-{b}/{len(data)}"}.get
            self.response.read.return_value = data[a:b+1]

        self.conn.request.side_effect = request
        with patch.object(probe, "LIMIT", 1024):
            remote = probe.Remote(self.url)
            result = probe.inventory(remote)
            with self.assertRaises(probe.Stop):
                remote.fetch(0, 1024)
        self.assertEqual(len(ranges), self.conn.request.call_count)
        self.assertEqual(remote.used, sum(b-a+1 for a, b in ranges))
        self.assertLess(remote.used, 1024)
        self.assertEqual(result["bytes"]["uncompressed"], 2112)
        self.assertEqual(result["host"]["UnrealPak"], 1)
        self.assertEqual(result["libraries"]["arm64_libs"], 1)

    def test_no_body_or_redirect(self):
        for status in (200, 302, 403, 206):
            self.response.status = status
            self.response.getheader.return_value = "bytes 0-5/99"
            with self.assertRaises(probe.Stop):
                probe.Remote(self.url)
        self.assertEqual(self.conn.request.call_count, 4)
        self.response.read.assert_not_called()

    def test_no_exception_details(self):
        self.conn.request.side_effect = OSError(self.url)
        out = io.StringIO()
        with patch.dict(os.environ, UE_DOWNLOAD_URL=self.url), contextlib.redirect_stdout(out):
            self.assertEqual(probe.main(), 1)
        self.assertNotIn("hidden", out.getvalue())


if __name__ == "__main__":
    unittest.main()
