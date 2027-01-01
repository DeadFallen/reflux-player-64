"""Small ZIP64 restoration tests with no network or UE."""
import hashlib
import io
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from e050_disk import DiskBudgetError
from e050_restore import prepare, restore
from ue_zip_probe import Stop


def fixture(extra=None):
    raw = io.BytesIO()
    with patch.object(zipfile, "ZIP64_LIMIT", 50), zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("UE/Engine/Build/Build.version", '{"MajorVersion":5,"MinorVersion":8,"PatchVersion":4}')
        archive.writestr("UE/Engine/Build/InstalledBuild.txt", b"")
        archive.writestr("UE/Templates/Unused", b"example")
        archive.writestr("UE/Engine/Binaries/Android/Game.target",
                         '{"Platform":"Android","RuntimeDependencies":[{"Path":"$(EngineDir)/../Templates/Keep"}]}')
        archive.writestr("UE/Templates/Keep", b"dependency")
        executable = zipfile.ZipInfo("UE/Engine/Binaries/Linux/Tool")
        executable.create_system = 3
        executable.external_attr = (stat.S_IFREG | 0o755) << 16
        archive.writestr(executable, b"synthetic tool", compress_type=zipfile.ZIP_DEFLATED)
        link = zipfile.ZipInfo("UE/Engine/Binaries/Linux/Alias")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, b"Tool")
        if extra:
            extra(archive)
    return raw.getvalue()


class RestoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.destination = self.root / "installed"

    def run_restore(self, raw, expected=None):
        def verify():
            if expected is not None and hashlib.sha256(raw).digest() != expected:
                raise Stop("ZIP SHA-256 mismatch")

        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            plan = prepare(archive)
            restore(archive, plan, self.destination, verify, reserve_bytes=0, buffers=0)
            return plan

    def test_zip64_profile_and_symlink(self):
        raw = fixture()
        self.assertIn(b"PK\x06\x06", raw)
        plan = self.run_restore(raw, hashlib.sha256(raw).digest())
        self.assertEqual(plan.sizes["excluded_files"], 1)
        self.assertEqual(plan.sizes["rescued_files"], 1)
        tool = self.destination / "Engine/Binaries/Linux/Tool"
        self.assertEqual(tool.stat().st_mode & 0o777, 0o755)
        self.assertEqual(tool.with_name("Alias").resolve(), tool)
        self.assertEqual((self.destination / "Templates/Keep").read_bytes(), b"dependency")
        self.assertFalse((self.destination / "Templates/Unused").exists())

    def test_integrity_failure_and_existing_destination(self):
        raw = fixture()
        with self.assertRaisesRegex(Stop, "SHA-256"):
            self.run_restore(raw, bytes(32))
        self.assertEqual(list(self.root.iterdir()), [])
        self.destination.mkdir()
        with self.assertRaisesRegex(Stop, "already exists"):
            self.run_restore(raw)
        self.assertTrue(self.destination.is_dir())

    def test_rejects_bad_paths_and_escaping_symlink(self):
        with self.assertRaisesRegex(Stop, "ZIP path"):
            self.run_restore(fixture(lambda z: z.writestr("UE/../outside", b"x")))

        def extra(archive):
            link = zipfile.ZipInfo("UE/Engine/BadLink")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, b"../../../..")

        with self.assertRaises((Stop, FileNotFoundError)):
            self.run_restore(fixture(extra))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_inodes_at_admission_and_blocks_drop_during_copy(self):
        raw = fixture()
        capacity = SimpleNamespace(f_bavail=1000, f_frsize=4096, f_favail=1, f_files=1000)
        with patch("e050_disk.os.statvfs", return_value=capacity):
            with self.assertRaisesRegex(DiskBudgetError, "inodes"):
                self.run_restore(raw)
        self.assertEqual(list(self.root.iterdir()), [])
        capacity.f_favail = 1000
        exhausted = SimpleNamespace(**(vars(capacity) | {"f_bavail": 0}))
        with patch("e050_disk.os.statvfs", side_effect=[capacity] * 4 + [exhausted]):
            with self.assertRaisesRegex(DiskBudgetError, "blocks"):
                self.run_restore(raw)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
