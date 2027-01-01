"""Install Google's stable Linux command-line tools if none are on the runner."""
import hashlib
from pathlib import Path
import re
import shutil
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile


def install(sdk):
    base = "https://dl.google.com/android/repository/"
    with urllib.request.urlopen(base + "repository2-1.xml", timeout=30) as reply:
        manifest = ET.fromstring(reply.read())
    for archive in manifest.findall(".//remotePackage[@path='cmdline-tools;latest']/archives/archive"):
        if archive.findtext("host-os") == "linux":
            url = archive.findtext("complete/url", "")
            size = int(archive.findtext("complete/size", "0"))
            checksum = archive.find("complete/checksum")
            break
    else:
        raise ValueError("Google metadata has no stable Linux command-line tools")
    if not re.fullmatch(r"commandlinetools-linux-\d+_latest\.zip", url) or checksum is None or size <= 0:
        raise ValueError("unexpected command-line tools metadata")
    algo = checksum.get("type", "sha1")
    digest = hashlib.new(algo)
    root = sdk / "cmdline-tools"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as work:
        dest = Path(work) / "sdk.zip"
        with urllib.request.urlopen(base + url, timeout=60) as reply, dest.open("wb") as out:
            count = 0
            while chunk := reply.read(1024 * 1024):
                count += len(chunk)
                if count > size:
                    raise ValueError("unexpected command-line tools size")
                digest.update(chunk)
                out.write(chunk)
        if count != size or digest.hexdigest() != checksum.text.strip().lower():
            raise ValueError("command-line tools checksum or size mismatch")
        with zipfile.ZipFile(dest) as archive:
            archive.extractall(work)
        tools = Path(work) / "cmdline-tools"
        (tools / "bin/sdkmanager").chmod(0o755)
        # Keep a partial or existing installation intact.
        if (root / "latest").exists():
            raise ValueError("incomplete cmdline-tools/latest; fix it before retry")
        shutil.move(tools, root / "latest")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
