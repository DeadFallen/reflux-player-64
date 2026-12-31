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
        with patch("sys.argv", ["probe"]), patch.dict(os.environ, UE_DOWNLOAD_URL=self.url), contextlib.redirect_stdout(out):
            self.assertEqual(probe.main(), 1)
        self.assertNotIn("hidden", out.getvalue())


    def test_changed_object(self):
        headers = {"Content-Range": "bytes 0-0/123456789", "ETag": '"initial"'}
        self.response.getheader.side_effect = headers.get
        self.response.read.return_value = b"x"
        remote = probe.Remote(self.url)
        headers.update({"Content-Range": "bytes 1-1/123456789", "ETag": '"changed"'})
        with self.assertRaisesRegex(probe.Stop, "object changed"):
            remote.fetch(1, 1)
        self.response.read.assert_called_once_with(1)
        self.assertEqual(self.conn.request.call_args.kwargs["headers"]["If-Match"], '"initial"')

    def test_short_response(self):
        self.response.getheader.side_effect = {"Content-Range": "bytes 0-0/123456789"}.get
        self.response.read.return_value = b""
        with self.assertRaisesRegex(probe.Stop, "short response"):
            probe.Remote(self.url)

    def test_dry_run_zip_and_zip64(self):
        for zip64 in (False, True):
            with self.subTest(zip64=zip64):
                self.check_dry_run(zip64)

    def check_dry_run(self, zip64):
        self.conn.reset_mock()
        records = {
            "Engine/Build/Build.version": '{"MajorVersion":5,"MinorVersion":8,"PatchVersion":4}',
            "Engine/Build/InstalledBuild.txt": "",
            "Engine/Config/BaseEngine.ini": (
                '[InstalledPlatforms]\n+InstalledPlatformConfigurations='
                '(PlatformName="Android",Configuration="Development",Architecture="arm64",'
                'RequiredFile="Engine/Binaries/Android/Game.target")'),
            "Engine/Binaries/Linux/UnrealEditor.modules": (
                '{"Modules":{"AndroidTargetPlatformControls":"UnrealEditor-AndroidControls.so",'
                '"AndroidTargetPlatformSettings":"missing.so"}}'),
            "Engine/Binaries/Linux/UnrealEditor-AndroidControls.so": "host",
            "Engine/Platforms/Android/Binaries/Linux/UnrealEditor.modules": (
                '{"Modules":{"AndroidTargetPlatform":"AndroidHost.so"}}'),
            "Engine/Platforms/Android/Binaries/Linux/AndroidHost.so": "host",
            "Engine/Binaries/Android/Game.target": (
                '{"Platform":"Android","Architecture":"arm64","Configuration":"Development",'
                '"BuildProducts":[{"Path":"$(EngineDir)/Binaries/Android/arm64/Game.so"}],'
                '"RuntimeDependencies":[{"Path":"$(EngineDir)/Binaries/Android/Missing.so"}]}'),
            "Engine/Binaries/Android/arm64/Game.so": "runtime",
            "Engine/Intermediate/Build/Android/Development/Core/Core.precompiled":
                '{"OutputFiles":["Core.o","missing.o"]}',
            "Engine/Intermediate/Build/Android/Development/Core/Core.o": "object",
            "Engine/Binaries/Win64/unknown.dll": "uncertain",
            "Engine/Binaries/Linux/editor.debug": "symbols",
            "Engine/DerivedDataCache/keep": "cache",
            "Engine/Plugins/Foo/Templates/keep": "plugin template",
            "Templates/TP_Blank/skip": "template",
            "FeaturePacks/Starter.upack": "feature",
            "Samples/Demo/skip": "sample",
        }
        kept = {k: v for k, v in records.items() if not k.startswith(("Templates/", "FeaturePacks/", "Samples/"))}
        prefix = "UE/" if zip64 else ""
        buf = io.BytesIO()
        with patch.object(zipfile, "ZIP64_LIMIT", 50 if zip64 else zipfile.ZIP64_LIMIT):
            with zipfile.ZipFile(buf, "w") as archive:
                for path, data in records.items():
                    archive.writestr(prefix + path, data)
        data = buf.getvalue()
        self.assertEqual(b"PK\x06\x06" in data, zip64)

        def request(method, target, headers):
            a, b = map(int, headers["Range"][6:].split("-"))
            self.response.getheader.side_effect = {
                "Content-Range": f"bytes {a}-{b}/{len(data)}"}.get
            self.response.read.return_value = data[a:b+1]

        self.conn.request.side_effect = request
        # The production probe rejects tiny objects. The fixture injects the
        # already validated size and exercises the same Range reader.
        remote = probe.Remote.__new__(probe.Remote)
        remote.url = probe.urllib.parse.urlsplit(self.url)
        remote.used = remote.pos = 0
        remote.size = len(data)
        remote.etag = None
        with patch.object(zipfile.ZipFile, "extract", side_effect=AssertionError), \
                patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError):
            result = probe.dry_run(remote)
        self.assertEqual(result["profile"]["kept_files"], len(kept))
        self.assertEqual(result["profile"]["kept_bytes"], sum(len(v) for v in kept.values()))
        self.assertEqual(result["profile"]["excluded_bytes"], len("templatefeaturesample"))
        self.assertEqual(result["profile"]["excluded_blocks_bytes"], 3 * probe.BLOCK)
        self.assertEqual(result["excluded"]["templates_bytes"], len("template"))
        self.assertEqual(result["build"]["ue584"], 1)
        self.assertEqual(result["build"]["required_present"], 1)
        self.assertEqual(result["modules"]["declared"], 3)
        self.assertEqual(result["modules"]["resolved"], 2)
        self.assertEqual(result["modules"]["controls"], 1)
        self.assertEqual(result["receipts"]["dev_arm64"], 1)
        self.assertEqual(result["receipts"]["BuildProducts_present"], 1)
        self.assertEqual(result["receipts"]["RuntimeDependencies_present"], 0)
        self.assertEqual(result["receipts"]["core_present"], 1)
        self.assertLess(remote.used, probe.LIMIT)
        # Stored fixtures expose the payload ranges so reads can be checked.
        with zipfile.ZipFile(buf) as archive:
            for path in records:
                if not (path.endswith((".so", ".dll", ".o", ".debug", ".upack")) or "/skip" in path):
                    continue
                entry = archive.getinfo(prefix + path)
                for call in self.conn.request.call_args_list:
                    a, b = map(int, call.kwargs["headers"]["Range"][6:].split("-"))
                    self.assertFalse(a <= entry.header_offset <= b, (path, entry.header_offset, a, b))

    def test_profile_keeps_confirmed_dependency_in_excluded_tree(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Engine/Build/Build.version", "{}")
            z.writestr("Engine/Binaries/Android/Game.target",
                       '{"Platform":"Android","RuntimeDependencies":['
                       '{"Path":"$(EngineDir)/../FeaturePacks/Needed.upack"},'
                       '{"Path":"$(EngineDir)/../FeaturePacks/Missing.upack"}]}')
            z.writestr("FeaturePacks/Needed.upack", b"dependency")
            z.writestr("FeaturePacks/Unused.upack", b"unused")
        buf.size, buf.used = len(buf.getbuffer()), 0
        result = probe.dry_run(buf)
        receipts = result["receipts"]
        self.assertEqual(receipts["RuntimeDependencies_paths"], 2)
        self.assertEqual(receipts["RuntimeDependencies_present"], 1)
        self.assertEqual(receipts["RuntimeDependencies_kept"], 1)
        self.assertEqual(result["profile"]["rescued_files"], 1)
        self.assertEqual(result["profile"]["rescued_bytes"], len(b"dependency"))
        self.assertEqual(result["profile"]["excluded_files"], 1)
        self.assertEqual(result["excluded"]["feature_packs_bytes"], len(b"unused"))

    def test_unknown_root_preserves_everything(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Templates/unknown", "keep")
        with zipfile.ZipFile(buf) as z:
            sizes, excluded, _ = probe.profile(z, None)
        self.assertEqual(sizes["kept_bytes"], 4)
        self.assertFalse(any(excluded.values()))

    def test_profile_rejects_bad_namespace(self):
        for paths in (["../escape"], ["/escape"], ["file", "file/child"]):
            with self.subTest(paths=paths):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as z:
                    for path in paths:
                        z.writestr(path, b"x")
                with zipfile.ZipFile(buf) as z, self.assertRaises(probe.Stop):
                    probe.profile(z, "")

    def test_descriptor_budget_skips_before_open(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Engine/Build/Build.version", "{}")
        with zipfile.ZipFile(buf) as z, patch.object(probe, "MAX_DESCRIPTORS", 0), \
                patch.object(z, "open", side_effect=AssertionError):
            self.assertEqual(probe.inspect_build(z, "")[0]["build"]["skipped"], 1)

if __name__ == "__main__":
    unittest.main()
