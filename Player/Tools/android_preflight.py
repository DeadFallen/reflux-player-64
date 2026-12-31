"""Read-only checks for Reflux Player Android packaging. No restore or builds."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PLAYER = ROOT / "Player"
NDK = "27.2.12479018"
LIBS = ("libRefluxImporter.so", "libreflux_astc.so", "libreflux_video.so")


def executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def repository():
    if subprocess.check_output(["git", "rev-parse", "--show-object-format"], cwd=ROOT,
                               text=True).strip() != "sha256":
        raise ValueError("expected SHA-256 checkout")
    for shell, script in (("bash", "native/build.sh"), ("bash", "tools/build_android.sh"),
                          ("zsh", "Player/Tools/package_android.sh")):
        subprocess.run([shell, "-n", script], cwd=ROOT, check=True)
    subprocess.run([sys.executable, str(PLAYER / "Tools/check_clean.py")], check=True)
    version = (PLAYER / "Tools/version.txt").read_text().strip()
    if not version or json.loads((PLAYER / "Content/Ours/public.json").read_text())["version"] != version:
        raise ValueError("public.json and version.txt disagree")
    project = json.loads((PLAYER / "RefluxPlayer.uproject").read_text())
    if "Android" not in project["TargetPlatforms"]:
        raise ValueError("Android target missing")
    ini = (PLAYER / "Config/DefaultEngine.ini").read_text()
    marker = "[/Script/AndroidRuntimeSettings.AndroidRuntimeSettings]"
    if ini.count(marker) != 1:
        raise ValueError("expected one AndroidRuntimeSettings section")
    section = ini.split(marker)[1].split("\n[")[0]
    for key, value in {"PackageName": "com.refluxplayer.app", "VersionDisplayName": version,
                       "MinSDKVersion": "29", "TargetSDKVersion": "36", "bBuildForArm64": "True",
                       "bBuildForX8664": "False", "bBuildForES31": "True",
                       "bPackageDataInsideApk": "True"}.items():
        if re.findall(rf"^{key}=(.*)$", section, re.M) != [value]:
            raise ValueError(f"Android setting: expected {key}={value}")
    upl = ET.parse(PLAYER / "Source/DrunkenGoddess/DrunkenGoddess_UPL.xml")
    copies = {(c.get("src"), c.get("dst")) for c in upl.findall(".//resourceCopies//copyFile")}
    for name in LIBS:
        if (f"$S(AbsPluginDir)/../../Build/RefluxLibs/{name}",
                f"$S(BuildDir)/libs/$S(Architecture)/{name}") not in copies:
            raise ValueError(f"UPL copy missing: {name}")


def libraries(directory, manifest):
    missing = [name for name in LIBS if not (directory / name).is_file()]
    if missing:
        return ["missing " + name for name in missing]
    if not manifest:
        return ["provide --manifest with trusted SHA-256 values"]
    hashes = json.loads(manifest.read_text())
    if not isinstance(hashes, dict):
        raise ValueError("expected a JSON object with library hashes")
    errors = []
    for name in LIBS:
        path = directory / name
        with path.open("rb") as f:
            header = f.read(64)
            # ELF64, little endian, shared object, EM_AARCH64.
            if (len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01"
                    or header[16:20] != b"\x03\x00\xb7\x00"):
                errors.append(f"{name}: expected ELF64 AArch64 shared object")
            f.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
            if digest.hexdigest() != hashes.get(name):
                errors.append(f"{name}: SHA-256 mismatch")
    return errors


def layout(player, sdk, minimum):
    errors = []
    saved = player / "Saved"
    if not saved.is_dir() or not os.access(saved, os.W_OK):
        errors.append("create writable Player/Saved before packaging")
    free = shutil.disk_usage(player).free / 2**30
    print(f"workspace free: {free:.1f} GiB")
    if free < minimum:
        errors.append(f"workspace needs at least {minimum} GiB free")
    ndk = sdk / "ndk" / NDK
    props = ndk / "source.properties"
    if not props.is_file() or not re.search(rf"^Pkg.Revision\s*=\s*{re.escape(NDK)}$", props.read_text(), re.M):
        errors.append(f"expected Android NDK {NDK}")
    if not executable(ndk / "toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-readelf"):
        errors.append("NDK llvm-readelf missing")
    if not (sdk / "platforms/android-36/android.jar").is_file():
        errors.append("SDK platform 36 missing")
    if not any(executable(d / "aapt2") and executable(d / "apksigner")
               for d in (sdk / "build-tools").glob("*")):
        errors.append("SDK Build Tools missing")
    return errors


def runner(minimum):
    # Mirror package_android.sh, which overrides ANDROID_HOME and JAVA_HOME.
    android = Path.home() / "Library/Android"
    errors = layout(PLAYER, android / "sdk", minimum)
    if platform.system() != "Darwin":
        errors.append("package_android.sh requires macOS")
    for tool in ("xcodebuild", "unzip", "gzip"):
        if not shutil.which(tool):
            errors.append(f"{tool} missing")
    jdks = sorted(android.glob("jdk-21*/Contents/Home"))
    if not jdks or not executable(jdks[-1] / "bin/java"):
        errors.append("expected ~/Library/Android/jdk-21*/Contents/Home/bin/java")
    else:
        result = subprocess.run([jdks[-1] / "bin/java", "-version"], capture_output=True, text=True)
        if result.returncode or not re.search(r'version "21[."]', result.stderr + result.stdout):
            errors.append("expected Java 21")
    engine = Path(os.environ.get("UE") or "/Users/Shared/Epic Games/UE_5.8") / "Engine"
    version = engine / "Build/Build.version"
    info = json.loads(version.read_text()) if version.is_file() else {}
    if (info.get("MajorVersion"), info.get("MinorVersion")) != (5, 8):
        errors.append("UE 5.8 missing or wrong version")
    for name in ("Build/BatchFiles/RunUAT.sh", "Binaries/Mac/UnrealPak"):
        if not executable(engine / name):
            errors.append(f"UE {name} missing")
    if not (engine / "Binaries/Android").is_dir():
        errors.append("check UE Android platform installation")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-only", action="store_true", help="skip Mac and library checks")
    parser.add_argument("--manifest", type=Path, help="trusted JSON mapping .so filenames to SHA-256")
    parser.add_argument("--min-free-gib", type=int, help="runner-specific disk budget")
    args = parser.parse_args()
    if not args.repo_only and (args.min_free_gib is None or args.min_free_gib <= 0):
        parser.error("supply a positive --min-free-gib for runner checks")
    try:
        repository()
        print("repository: OK", flush=True)
        if args.repo_only:
            return 0
        problems = runner(args.min_free_gib)
        for error in problems:
            print("runner:", error, file=sys.stderr)
        libs = libraries(PLAYER / "Build/RefluxLibs", args.manifest)
        for error in libs:
            print("libraries:", error, file=sys.stderr)
        if problems:
            return 1
        if libs:
            return 2
        print("packaging prerequisites: OK")
        return 0
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError, subprocess.CalledProcessError) as exc:
        print("preflight failed:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
