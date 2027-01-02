"""Small offline fixtures for the Linux packaging path and ELF checks."""
import io
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from verify_android_elf import EXPORTS, verify, verify_layout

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

    def test_readelf_on_synthetic_elf_headers(self):
        with tempfile.TemporaryDirectory() as work:
            elf = Path(work) / "libUnreal.so"
            ident = b"\x7fELF\x02\x01\x01" + bytes(9)
            for machine, alignment, failure in ((183, 16384, None), (62, 16384, "AArch64"),
                                                (183, 4096, "alignment")):
                with self.subTest(machine=machine, alignment=alignment):
                    header = struct.pack("<16sHHIQQQIHHHHHH", ident, 3, machine, 1, 0,
                                         64, 0, 0, 64, 56, 1, 0, 0, 0)
                    segment = struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, 120, 120, alignment)
                    elf.write_bytes(header + segment)
                    if failure:
                        with self.assertRaisesRegex(ValueError, failure):
                            verify_layout(elf)
                    else:
                        self.assertEqual(verify_layout(elf), 1)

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
            manager.write_text("""#!/bin/sh
set -eu
sdk=${1#--sdk_root=}
shift
case "$*" in
    --version) echo 12.0 ;;
    '--install platforms;android-36 build-tools;36.0.0')
        mkdir -p "$sdk/platforms/android-36" "$sdk/build-tools/36.0.0"
        echo fixture > "$sdk/platforms/android-36/android.jar"
        for tool in aapt2 apksigner zipalign; do
            touch "$sdk/build-tools/36.0.0/$tool"
            chmod +x "$sdk/build-tools/36.0.0/$tool"
        done ;;
    *) exit 2 ;;
esac
""")
            command = ["bash", str(ROOT / "tools/prepare_android_ndk.sh"), "--with-sdk36"]
            prepared = subprocess.run(command, env=env, check=True, text=True, capture_output=True)
            self.assertIn("android_platform=36 build_tools=36.0.0", prepared.stdout)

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
            for name in ("verify_android_elf.py", "verify_android_apk.py", "e050_disk.py",
                         "e050_watch_disk.py", "android_turnkey_status.awk"):
                shutil.copyfile(ROOT / "tools" / name, root / "tools" / name)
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
            bin_dir = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
            write(bin_dir / "llvm-readelf", f"""#!/bin/sh
case "$2" in
-h) machine=AArch64
    if grep -q wrong-arch "$3"; then machine=X86-64; fi
    printf '%s\\n' 'Class: ELF64' 'Data: little endian' 'Type: DYN' "Machine: $machine" ;;
-l) alignment=0x4000
    if grep -q unaligned "$3"; then alignment=0x1000; fi
    echo "LOAD 0x0000 0x4000 0x4000 0x1 0x1 R E $alignment" ;;
-d) echo '(NEEDED) Shared library: [libc.so]' ;;
--dyn-syms) printf '%s\\n' '{symbols}' ;;
esac
""", True)
            write(bin_dir / "llvm-strip", """#!/bin/sh
[ "$1" = --strip-unneeded ] && [ "$2" = -o ] || exit 1
sed 's/|debug$//' "$4" > "$3"
""", True)
            write(engine / "Build/BatchFiles/RunUAT.sh", """#!/bin/bash
set -euo pipefail
if [[ "$1" == Turnkey ]]; then
    [[ " $* " == *' -command=VerifySdk '* && " $* " == *' -platform=Android '* ]]
    [[ " $* " != *UpdateIfNeeded* ]]
    if [[ "${TURNKEY_STATUS:-Valid}" != Missing ]]; then
        printf 'Turnkey Platform: Android: (Status=%s, Current_Sdk=r27c)\\n' "${TURNKEY_STATUS:-Valid}"
    fi
    exit 0
fi
printf 'cook\\n' >> "$UAT_CALLS"
[[ " $* " == *' -cookflavor=ASTC '* && " $* " == *' -clientconfig=Development '* ]]
[[ " $* " == *' -stagingdirectory='*'/stage '* ]]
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
            first, second, _ = EXPORTS
            payloads = {f"lib/arm64-v8a/{lib}": lib.encode() + b"|debug" for lib in EXPORTS}
            # AGP is permitted to strip debug sections from the second input.
            payloads[f"lib/arm64-v8a/{second}"] = second.encode()
            payloads["lib/arm64-v8a/libUnreal.so"] = b"fixture-unreal"
            payloads["lib/arm64-v8a/libExtra.so"] = b"fixture-extra"
            payloads["assets/main.obb.png"] = obb.getvalue()

            def make_apk(overrides=None):
                with zipfile.ZipFile(fixture, "w") as archive:
                    for name, data in (payloads | (overrides or {})).items():
                        archive.writestr(name, data)

            for lib in EXPORTS:
                write(player / "Build/RefluxLibs" / lib, lib + "|debug")
            env = dict(os.environ, UE=str(engine.parent), JAVA_HOME=str(java),
                       ANDROID_SDK_ROOT=str(sdk), ANDROID_NDK_HOME=str(ndk), FIXTURE=str(fixture),
                       CHECK_ONLY="0", UAT_CALLS=str(root / "uat-calls"))
            command = ["bash", str(player / "Tools/package_android_linux.sh")]
            publish = player / "Build/AndroidApp/Linux"
            apk = publish / "RefluxPlayer-0.2.8-android.apk"
            write(apk, "previous")
            legacy = player / "Build/AndroidApp/RefluxPlayer-0.2.7-android.apk"
            write(legacy, "legacy")
            subprocess.run(command, env=dict(env, CHECK_ONLY="1"), check=True, capture_output=True)
            self.assertEqual(apk.read_text(), "previous")
            make_apk()
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("matches=input", result.stdout)
            self.assertIn("matches=strip-unneeded", result.stdout)
            self.assertIn("libUnreal.so ELF64", result.stdout)
            self.assertIn("libExtra.so ELF64", result.stdout)
            self.assertEqual(apk.read_bytes(), fixture.read_bytes())
            self.assertFalse(legacy.exists())

            for updates, error in (
                ({"lib/x86_64/libUnexpected.so": b"fixture"}, "Unexpected APK native layout"),
                ({"lib/arm64-v8a/libUnreal.so": b"unaligned"}, "libUnreal.so: PT_LOAD"),
                ({"lib/arm64-v8a/libExtra.so": b"wrong-arch"}, "libExtra.so: expected Android AArch64"),
                ({f"lib/arm64-v8a/{first}": b"stale|debug"}, f"{first}: APK differs"),
            ):
                with self.subTest(error=error):
                    write(apk, "prior valid APK")
                    make_apk(updates)
                    rejected = subprocess.run(command, env=env, text=True, capture_output=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn(error, rejected.stderr)
                    self.assertEqual(list(publish.iterdir()), [])
            for state in ("Invalid", "InvalidSdk", "Missing"):
                with self.subTest(turnkey=state):
                    write(apk, "prior valid APK")
                    calls = (root / "uat-calls").read_bytes()
                    rejected = subprocess.run(command, env=dict(env, TURNKEY_STATUS=state),
                                              text=True, capture_output=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn("Turnkey did not report a valid Android SDK", rejected.stderr)
                    self.assertEqual((root / "uat-calls").read_bytes(), calls)
                    self.assertEqual(list(publish.iterdir()), [])
            write(apk, "prior valid APK")
            rejected = subprocess.run(command, env=dict(env, UE=str(root / "absent")),
                                      text=True, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Missing tool", rejected.stderr)
            self.assertEqual(list(publish.iterdir()), [])
            self.assertTrue(list((player / "Saved").glob("AndroidLinux.previous.*/old-layout/" + legacy.name)))


if __name__ == "__main__":
    unittest.main()
