"""Small offline fixtures. No SDK, Unreal, APK or game files needed."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import android_preflight as check


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_layout(self):
        sdk = self.root / "sdk"
        ndk = sdk / "ndk" / check.NDK
        for path in (ndk / "toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf",
                     sdk / "platforms/android-36/android.jar", sdk / "build-tools/36/aapt2",
                     sdk / "build-tools/36/apksigner"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(mode=0o755)
        props = ndk / "source.properties"
        props.write_text("Pkg.Revision = 27.3.13750724\n")
        errors = check.layout(self.root, sdk, 0)
        self.assertIn("create writable Player/Saved before packaging", errors)
        self.assertIn("expected Android NDK " + check.NDK, errors)
        (self.root / "Saved").mkdir()
        props.write_text("Pkg.Revision = " + check.NDK + "\n")
        self.assertEqual(check.layout(self.root, sdk, 0), [])
        self.assertTrue(check.layout(self.root, sdk, 10**9))

    def test_libraries(self):
        manifest = self.root / "trusted.json"
        header = bytearray(64)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[16:20] = b"\x03\x00\xb7\x00"
        self.assertEqual(len(check.libraries(self.root, None)), 3)
        for name in check.LIBS:
            (self.root / name).write_bytes(header)
        self.assertTrue(check.libraries(self.root, None))
        manifest.write_text(json.dumps({n: hashlib.sha256(header).hexdigest() for n in check.LIBS}))
        self.assertEqual(check.libraries(self.root, manifest), [])
        target = self.root / check.LIBS[0]
        target.write_bytes(header + b"changed")
        self.assertEqual(check.libraries(self.root, manifest), [target.name + ": SHA-256 mismatch"])
        header[18] = 62  # x86_64
        target.write_bytes(header)
        self.assertIn("AArch64", check.libraries(self.root, manifest)[0])

    def test_exit_codes(self):
        with patch.object(check, "repository"), patch.object(check, "runner") as host, \
                patch.object(check, "libraries") as libs, patch("sys.argv", ["check", "--min-free-gib", "1"]), \
                contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            host.return_value = ["wrong OS"]
            libs.return_value = ["missing"]
            self.assertEqual(check.main(), 1)
            host.return_value = []
            self.assertEqual(check.main(), 2)
            libs.return_value = []
            self.assertEqual(check.main(), 0)


if __name__ == "__main__":
    unittest.main()
