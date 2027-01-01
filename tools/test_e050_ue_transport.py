"""Private UE transport tests with simulated responses, no GitHub credentials."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from e050_ghcr_probe import ProbeError
from e050_layer_stream import Descriptor
from e050_ue_transport import PACKAGE, PrivateRegistry, main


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


class ImportAdmissionTest(unittest.TestCase):
    module_names = ("AndroidTargetPlatform", "AndroidTargetPlatformControls",
                    "AndroidTargetPlatformSettings", "TextureFormatASTC")
    receipt = "Engine/Binaries/Android/Game.target"
    core = "Engine/Intermediate/Build/Android/Development/Core/Core.precompiled"
    editor_manifest = "Engine/Binaries/Linux/UnrealEditor.modules"
    config = "Engine/Config/BaseEngine.ini"

    def setUp(self):
        files = (
            "Engine/Binaries/Linux/UnrealEditor",
            "Engine/Binaries/Linux/UnrealEditor-Cmd",
            "Engine/Binaries/Linux/ShaderCompileWorker",
            "Engine/Binaries/Linux/UnrealPak",
            "Engine/Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.dll",
            "Engine/Binaries/DotNET/AutomationTool/AutomationTool.dll",
            "Engine/Build/BatchFiles/RunUAT.sh",
            "Engine/Binaries/Android/arm64/Game.so",
            "FeaturePacks/Needed.upack",
            str(Path(self.core).with_name("Core.o")),
        )
        self.files = dict.fromkeys(files, b"fixture")
        modules = {name: name + ".so" for name in self.module_names}
        self.files.update({f"Engine/Binaries/Linux/{path}": b"fixture" for path in modules.values()})
        self.files.update({
            "Engine/Build/InstalledBuild.txt": "",
            "Engine/Build/Build.version": '{"MajorVersion":5,"MinorVersion":8,"PatchVersion":4}',
            self.config: ('[InstalledPlatforms]\n+InstalledPlatformConfigurations='
                          '(PlatformName="Android",Configuration="Development",Architecture="arm64",'
                          f'RequiredFile="{self.receipt}")'),
            self.editor_manifest: json.dumps({"Modules": modules}),
            self.receipt: json.dumps({
                "Platform": "Android", "Architecture": "arm64", "Configuration": "Development",
                "BuildProducts": [{"Path": "$(EngineDir)/Binaries/Android/arm64/Game.so"}],
                "RuntimeDependencies": [{"Path": "$(EngineDir)/../FeaturePacks/Needed.upack"}],
            }),
            self.core: '{"OutputFiles":["Core.o"]}',
        })

    def run_import(self, files, *, zip64=False, error=None):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "engine.zip"
            with patch.object(zipfile, "ZIP64_LIMIT", 50 if zip64 else zipfile.ZIP64_LIMIT):
                with zipfile.ZipFile(path, "w") as archive:
                    for name, payload in files.items():
                        archive.writestr("UE/" + name, payload)
            data = path.read_bytes()
            self.assertEqual(b"PK\x06\x06" in data, zip64)
            sha256 = hashlib.sha256(data).hexdigest()
            env = {"E050_UE_PRIVATE_PACKAGE_VERIFIED": PACKAGE, "E050_UE_REGISTRY_USER": "DeadFallen",
                   "E050_UE_REGISTRY_TOKEN": "fixture-token", "E050_UE_MASTER_KEY": "00" * 32}
            with patch.dict(os.environ, env, clear=True), \
                    patch("sys.argv", ["transport", "import-local", str(path), "--sha256", sha256]), \
                    patch("e050_ue_transport.DiskBudget") as budget, \
                    patch("e050_ue_transport.PrivateRegistry") as registry, \
                    contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                budget.return_value.record.return_value = {}
                if error is not None:
                    with self.assertRaises(SystemExit) as result:
                        main()
                    self.assertEqual(result.exception.code, 1)
                    self.assertIn(error, err.getvalue())
                    registry.return_value.store_blob.assert_not_called()
                    registry.return_value.push.assert_not_called()
                    return
                main()
                self.assertEqual(registry.return_value.store_blob.call_count, 3)
                registry.return_value.push.assert_called_once()
                result = json.loads(out.getvalue())
                self.assertTrue(result["android_components_verified"])
                self.assertEqual(result["zip_sha256"], sha256)

    def test_complete_zip_and_zip64_are_accepted(self):
        for zip64 in (False, True):
            with self.subTest(zip64=zip64):
                self.run_import(self.files, zip64=zip64)

    def test_missing_components_block_all_registry_writes(self):
        for path, error in (
            ("Engine/Binaries/Linux/UnrealPak", "host tools"),
            (self.config, "platform declarations"),
            ("Engine/Binaries/Linux/TextureFormatASTC.so", "target or ASTC modules"),
            ("Engine/Binaries/Android/arm64/Game.so", "receipts or dependencies"),
            ("FeaturePacks/Needed.upack", "receipts or dependencies"),
            (str(Path(self.core).with_name("Core.o")), "precompiled outputs"),
        ):
            with self.subTest(path=path):
                files = self.files.copy()
                del files[path]
                self.run_import(files, error=error)

    def test_missing_declarations_and_invalid_descriptors_block_upload(self):
        receipt = json.loads(self.files[self.receipt])
        for change in ({"BuildProducts": []}, {"Architecture": "x86_64"}):
            self.run_import(self.files | {self.receipt: json.dumps(receipt | change)},
                            error="receipts or dependencies")
        self.run_import(self.files | {self.editor_manifest: "{"}, error="inspection is incomplete")
        self.run_import(self.files | {"Engine/Binaries/Linux/TextureFormatASTC.so": b""},
                        error="target or ASTC modules")


if __name__ == "__main__":
    unittest.main()
