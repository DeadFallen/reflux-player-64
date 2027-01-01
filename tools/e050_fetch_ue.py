"""One-off HTTPS acquisition of the owner-supplied official ZIP. No redirects."""
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse

from e050_disk import DiskBudget, DiskBudgetError, UE_RESERVE
from e050_restore import RESTORE_BUFFERS
from ue_zip_probe import Remote, Stop

ZIP_BYTES = 39819212076  # E-050.2 UE 5.8.4 Linux manifest probe


def fetch(url, host, destination, expected_sha=""):
    parsed = urllib.parse.urlsplit(url)
    if (not host or parsed.scheme != "https" or parsed.hostname != host.lower()
            or parsed.username is not None or parsed.port not in (443, None) or parsed.fragment):
        raise Stop("UE source must use the explicitly approved HTTPS host")
    if expected_sha and not re.fullmatch(r"[a-fA-F0-9]{64}", expected_sha):
        raise Stop("Invalid independent ZIP SHA-256")
    if os.path.lexists(destination):
        raise Stop("ZIP destination already exists")
    budget = DiskBudget(destination.parent, reserve_bytes=UE_RESERVE + RESTORE_BUFFERS,
                        reserve_inodes=16)
    budget.check(ZIP_BYTES, 2)
    remote = Remote(url)
    if remote.size != ZIP_BYTES or not re.fullmatch(r'"[^"\r\n]+"', remote.etag or ""):
        raise Stop("Source ZIP length or strong ETag does not match import requirements")

    partial = destination.with_suffix(".partial")
    digest = hashlib.sha256()
    connection = http.client.HTTPSConnection(parsed.hostname, parsed.port, timeout=60)
    created = False
    try:
        # Preserve the signed request path and query verbatim.
        target = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        connection.request("GET", target, headers={"If-Match": remote.etag, "Accept-Encoding": "identity"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise Stop(f"UE download refused (HTTP {response.status})")
            if (response.getheader("ETag") != remote.etag
                    or response.getheader("Content-Encoding", "identity") != "identity"
                    or response.getheader("Content-Length") != str(ZIP_BYTES)):
                raise Stop("UE response identity changed after preflight")
            remaining = ZIP_BYTES
            with partial.open("xb", buffering=0) as out:
                created = True
                while remaining:
                    data = response.read(min(4 * 1024**2, remaining))
                    if not data or out.write(data) != len(data):
                        raise Stop("Short UE ZIP transfer")
                    digest.update(data)
                    remaining -= len(data)
                    budget.check(remaining, 1)
        actual = digest.hexdigest()
        if expected_sha and not hmac.compare_digest(actual, expected_sha.lower()):
            raise Stop("UE ZIP SHA-256 differs from the independent expected value")
        budget.check()
        partial.rename(destination)
        created = False
        return actual, budget.record()
    finally:
        connection.close()
        if created:
            partial.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        sha, stats = fetch(os.environ.pop("UE_DOWNLOAD_URL", ""),
                           os.environ.get("E050_UE_DOWNLOAD_HOST", ""), Path(sys.argv[1]),
                           os.environ.get("E050_UE_EXPECTED_SHA256", ""))
        Path(sys.argv[2]).write_text(sha + "\n")
        print(json.dumps({"zip_sha256": sha, "independent_sha_supplied": bool(
            os.environ.get("E050_UE_EXPECTED_SHA256")), **stats}))
    except (DiskBudgetError, Stop) as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("UE download failed. Source URL and transport details omitted.")
