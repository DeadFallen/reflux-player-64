"""Small offline fixtures for the Linux packaging path and ELF checks."""
import io
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from verify_android_elf import EXPORTS, verify

ROOT = Path(__file__).resolve().parent.parent


class LinuxBuildTest(unittest.TestCase):
    def test_alignment_and_dependencies_are_enforced(self):
        def readelf(args, **kwargs):
            return {
                "-h": "Class: ELF64\nData: little endian\nType: DYN\nMachine: AArch64",
                "-l": load,
                "-d": needed,
                "--dyn-syms": "1: 0000000000000000 1 FUNC GLOBAL DEFAULT 1 reflux_astc_encode",
            }[args[2]]

        with tempfile.TemporaryDirectory() as work, patch("subprocess.check_output", side_effect=readelf):
            elf = Path(work) / "libreflux_astc.so"
            elf.write_bytes(b"fixture")
            needed = "(NEEDED) Shared library: [libc.so]"
            load = "LOAD 0x4000 0x4000 0x4000 0x1 0x1 R E 0x4000"
            self.assertIn("page=16KiB", verify(elf, EXPORTS[elf.name]))
            load = "LOAD 0x1000 0x4000 0x4000 0x1 0x1 R E 0x4000"
            with self.assertRaisesRegex(ValueError, "alignment"):
                verify(elf, EXPORTS[elf.name])
            load = "LOAD 0x0000 0x4000 0x4000 0x1 0x1 R E 0x4000"
            needed = "(NEEDED) Shared library: [libc.so.6]"
            with self.assertRaisesRegex(ValueError, "DT_NEEDED"):
                verify(elf, EXPORTS[elf.name])

    def test_sdkmanager_discovery_without_path_entry(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            manager = root / "sdk/cmdline-tools/12.0/bin/sdkmanager"
            ndk = root / "sdk/ndk/27.2.12479018"
            compiler = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang"
            for path in (manager, compiler):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\necho 12.0\n")
                path.chmod(0o755)
            (ndk / "source.properties").write_text("Pkg.Revision = 27.2.12479018\n")
            output = root / "github-env"
            env = dict(os.environ, PATH="/usr/bin:/bin", ANDROID_SDK_ROOT=str(root / "sdk"),
                       GITHUB_ENV=str(output))
            result = subprocess.run(["bash", str(ROOT / "tools/prepare_android_ndk.sh")],
                                    env=env, check=True, text=True, capture_output=True)
            self.assertIn("sdkmanager=cmdline-tools/12.0/bin/sdkmanager", result.stdout)
            self.assertIn(f"ANDROID_NDK_HOME={ndk}", output.read_text())

    def test_linux_packaging_fixture(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            player = root / "Player"
            engine = root / "ue/Engine"
            sdk = root / "sdk"
            ndk = sdk / "ndk/27.2.12479018"
            java = root / "jdk"
            tools = sdk / "build-tools/36.0.0"

            def write(path, data="", executable=False):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(data)
                if executable:
                    path.chmod(path.stat().st_mode | stat.S_IXUSR)

            (root / "tools").mkdir()
            (player / "Tools").mkdir(parents=True)
            for path in ("check_clean.py", "package_android_linux.sh"):
                shutil.copyfile(ROOT / "Player/Tools" / path, player / "Tools" / path)
            shutil.copyfile(ROOT / "tools/verify_android_elf.py", root / "tools/verify_android_elf.py")
            write(player / "Tools/set_version.py")
            write(player / "Tools/version.txt", "0.2.8")
            write(player / "Content/Pack/Index.json", '{"tex":[],"snd":[],"mesh":[]}')
            write(player / "Content/Ours/public.json", "{}")
            write(engine / "Build/Build.version", '{"MajorVersion":5,"MinorVersion":8,"PatchVersion":4}')
            write(engine / "Build/InstalledBuild.txt")
            (engine / "Binaries/Android").mkdir(parents=True)
            write(java / "bin/java", '#!/bin/sh\necho \'openjdk version "21.0.1"\' >&2', True)
            write(java / "bin/javac", "#!/bin/sh\nexit 0", True)
            write(sdk / "platforms/android-36/android.jar", "fixture")
            write(ndk / "source.properties", "Pkg.Revision = 27.2.12479018\n")
            for name in ("apksigner", "zipalign"):
                write(tools / name, "#!/bin/sh\nexit 0", True)
            write(tools / "aapt2", """#!/bin/sh
echo "package: name='com.refluxplayer.app'"
echo "sdkVersion:'29'"
echo "targetSdkVersion:'36'"
echo "native-code: 'arm64-v8a'"
""", True)
            symbols = "\n".join(f"{i}: 0000 8 FUNC GLOBAL DEFAULT 1 {name}"
                                for i, name in enumerate(sorted(set.union(*EXPORTS.values())), 1))
            write(ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf", f"""#!/bin/sh
case "$2" in
-h) printf '%s\\n' 'Class: ELF64' 'Data: little endian' 'Type: DYN' 'Machine: AArch64' ;;
-l) echo 'LOAD 0x0000 0x4000 0x4000 0x1 0x1 R E 0x4000' ;;
-d) echo '(NEEDED) Shared library: [libc.so]' ;;
--dyn-syms) printf '%s\\n' '{symbols}' ;;
esac
""", True)
            write(engine / "Build/BatchFiles/RunUAT.sh", """#!/bin/bash
set -euo pipefail
[[ " $* " == *' -cookflavor=ASTC '* && " $* " == *' -clientconfig=Development '* ]]
for arg; do
    case "$arg" in -archivedirectory=*) output=${arg#*=} ;; esac
done
mkdir -p "$output"
cp "$FIXTURE" "$output/RefluxPlayer-Android-Development.apk"
""", True)
            write(engine / "Binaries/Linux/UnrealPak", """#!/bin/sh
mkdir -p "$3/RefluxPlayer/Content/Ours"
echo '{}' > "$3/RefluxPlayer/Content/Ours/public.json"
""", True)
            obb = io.BytesIO()
            with zipfile.ZipFile(obb, "w") as archive:
                archive.writestr("RefluxPlayer/Content/Paks/fake.pak", b"fixture")
            fixture = root / "fixture.apk"
            with zipfile.ZipFile(fixture, "w") as archive:
                archive.writestr("assets/main.obb.png", obb.getvalue())
                for lib in (*EXPORTS, "libUnreal.so"):
                    archive.writestr("lib/arm64-v8a/" + lib, b"fixture")
            for lib in EXPORTS:
                write(player / "Build/RefluxLibs" / lib, "fixture")
            env = dict(os.environ, UE=str(engine.parent), JAVA_HOME=str(java),
                       ANDROID_SDK_ROOT=str(sdk), ANDROID_NDK_HOME=str(ndk), FIXTURE=str(fixture))
            command = ["bash", str(player / "Tools/package_android_linux.sh")]
            subprocess.run(command, env=dict(env, CHECK_ONLY="1"), check=True, capture_output=True)
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            apk = player / "Build/AndroidApp/RefluxPlayer-0.2.8-android.apk"
            self.assertEqual(apk.read_bytes(), fixture.read_bytes())
            with zipfile.ZipFile(fixture, "a") as archive:
                archive.writestr("lib/x86_64/libUnexpected.so", b"fixture")
            rejected = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Unexpected APK native layout", rejected.stderr)
            self.assertNotEqual(apk.read_bytes(), fixture.read_bytes())


if __name__ == "__main__":
    unittest.main()
