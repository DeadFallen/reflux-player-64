"""Audit all native APK libraries and compare Reflux libraries to pre-UAT inputs."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from verify_android_elf import EXPORTS, file_sha256, verify, verify_layout

REQUIRED_LIBS = {*EXPORTS, "libUnreal.so"}
NATIVE_PATH = re.compile(r"lib/arm64-v8a/(lib[A-Za-z0-9._+-]+\.so)")


def snapshot(source, manifest, strip):
    """Match the original or the Android Gradle Plugin's strip-unneeded result."""
    hashes = {}
    with tempfile.TemporaryDirectory(dir=manifest.parent) as tmp:
        work = Path(tmp)
        for name in sorted(EXPORTS):
            original = work / name
            stripped = work / (name + ".stripped")
            shutil.copyfile(source / name, original)
            subprocess.run([strip, "--strip-unneeded", "-o", str(stripped), str(original)], check=True)
            hashes[name] = {"input": file_sha256(original), "strip-unneeded": file_sha256(stripped)}
    manifest.write_text(json.dumps(hashes, sort_keys=True))


def audit(apk_path, manifest, readelf):
    hashes = json.loads(manifest.read_text())
    with zipfile.ZipFile(apk_path) as apk:
        entries = apk.infolist()
        if len({entry.orig_filename for entry in entries}) != len(entries):
            raise ValueError("Duplicate APK entry")
        libraries = {}
        for entry in entries:
            path = entry.orig_filename
            if (not entry.is_dir() and path.startswith("lib/")) or path.lower().endswith(".so"):
                match = NATIVE_PATH.fullmatch(path)
                if not match:
                    raise ValueError("Unexpected APK native layout")
                libraries[match[1]] = entry
        if REQUIRED_LIBS - libraries.keys():
            raise ValueError("Missing APK libraries: " + ", ".join(sorted(REQUIRED_LIBS - libraries.keys())))

        # libUnreal can be large. Extract and inspect one library at a time.
        with tempfile.TemporaryDirectory(dir=manifest.parent) as tmp:
            work = Path(tmp)
            for name, entry in sorted(libraries.items()):
                path = work / name
                with apk.open(entry) as src, path.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=1024**2)
                if name in EXPORTS:
                    # Only accept a known input or the exact authorized strip transform.
                    sha = file_sha256(path)
                    origin = next((mode for mode, value in hashes[name].items() if value == sha), None)
                    if origin is None:
                        raise ValueError(f"{name}: APK differs from the current input and its strip-unneeded variant")
                    print(f"{verify(path, EXPORTS[name], readelf)} matches={origin}")
                else:
                    loads = verify_layout(path, readelf)
                    print(f"{name} ELF64/AArch64/DYN LOAD={loads} page=16KiB")
                path.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("snapshot")
    capture.add_argument("source", type=Path)
    capture.add_argument("manifest", type=Path)
    capture.add_argument("--strip", required=True)
    inspect = commands.add_parser("audit")
    inspect.add_argument("apk", type=Path)
    inspect.add_argument("manifest", type=Path)
    inspect.add_argument("--readelf", required=True)
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            snapshot(args.source, args.manifest, args.strip)
        else:
            audit(args.apk, args.manifest, args.readelf)
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        sys.exit(str(error))
