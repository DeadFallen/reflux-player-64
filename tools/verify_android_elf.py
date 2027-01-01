"""Verify the Android ARM64 shared objects and the Reflux loader contract."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

EXPORTS = {
    "libRefluxImporter.so": {"reflux_import", "reflux_progress", "reflux_set_video", "reflux_unzip_game"},
    "libreflux_astc.so": {"reflux_astc_encode"},
    "libreflux_video.so": {"reflux_video_begin", "reflux_video_end", "reflux_video_push", "reflux_video_shrink"},
}
# Public Android system libraries at API 29. No bundled C++ runtime is staged.
ANDROID_LIBS = {"libandroid.so", "libc.so", "libdl.so", "liblog.so", "libm.so", "libmediandk.so", "libz.so"}
PAGE = 16384


def elf_report(readelf, option, path):
    return subprocess.check_output([readelf, "-W", option, str(path)], text=True)


def verify_layout(path, readelf="readelf"):
    header = elf_report(readelf, "-h", path)
    for pattern in (r"Class:\s+ELF64", r"Data:.*little endian", r"Type:\s+DYN", r"Machine:\s+AArch64"):
        if not re.search(pattern, header):
            raise ValueError(f"{path.name}: expected Android AArch64 ELF64 DYN")
    loads = [line.split() for line in elf_report(readelf, "-l", path).splitlines()
             if line.lstrip().startswith("LOAD ")]
    if not loads:
        raise ValueError(f"{path.name}: no PT_LOAD segments")
    for _, offset, address, *_, align in loads:
        alignment = int(align, 16)
        # p_offset and p_vaddr must be congruent at p_align, which itself
        # must be a power of two and at least the Android 16 KiB page size.
        if (alignment < PAGE or alignment & (alignment - 1)
                or (int(offset, 16) - int(address, 16)) % alignment):
            raise ValueError(f"{path.name}: PT_LOAD does not meet 16 KiB alignment")
    return len(loads)


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, exports, readelf="readelf"):
    def read(option):
        return elf_report(readelf, option, path)

    loads = verify_layout(path, readelf)
    dynamic = read("-d")
    needed = set(re.findall(r"\(NEEDED\).*?\[([^]]+)\]", dynamic))
    if needed - ANDROID_LIBS:
        raise ValueError(f"{path.name}: unexpected DT_NEEDED {', '.join(sorted(needed - ANDROID_LIBS))}")
    if re.search(r"\((?:RPATH|RUNPATH)\)", dynamic):
        raise ValueError(f"{path.name}: unexpected library search path")
    symbols = set()
    for line in read("--dyn-syms").splitlines():
        columns = line.split()
        if (len(columns) >= 8 and columns[0].endswith(":") and columns[3] == "FUNC"
                and columns[4:6] == ["GLOBAL", "DEFAULT"] and columns[6] != "UND"):
            symbols.add(columns[7].split("@")[0])
    if exports - symbols:
        raise ValueError(f"{path.name}: missing exports {', '.join(sorted(exports - symbols))}")
    sha = file_sha256(path)
    return (f"{path.name} ELF64/AArch64/DYN LOAD={loads} page=16KiB "
            f"needed={','.join(sorted(needed))} exports={','.join(sorted(exports))} sha256={sha}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--readelf", default="readelf")
    parser.add_argument("--annotations", action="store_true")
    args = parser.parse_args()
    try:
        for lib, exports in EXPORTS.items():
            summary = verify(args.directory / lib, exports, args.readelf)
            print(("::notice::" if args.annotations else "") + summary)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(("::error::" if args.annotations else "") + str(error), file=sys.stderr)
        sys.exit(1)
