"""Private UE OCI transport. Accepts an existing authorized local ZIP for import."""
import argparse
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from e050_disk import DiskBudget, DiskBudgetError, UE_RESERVE
from e050_ghcr_probe import CDN, DENIED, ProbeError, Registry, basic_auth, require, digest
from e050_layer_stream import INDEX_LIMIT, PART, produce_image, verified_stream
from e050_restore import RESTORE_BUFFERS, prepare, restore
from ue_zip_probe import Stop

PACKAGE = "deadfallen/reflux-player-ue-584"


class PrivateRegistry(Registry):
    allowed_packages = {PACKAGE}

    def __init__(self, credentials, writing):
        super().__init__(PACKAGE)
        self.credentials = credentials
        self.scope = "pull,push" if writing else "pull"

    def refresh(self):
        _, self.token = self.authorize(self.scope, basic=self.credentials)

    def package_metadata(self, pat, *, allow_missing=False):
        url = "https://api.github.com/users/DeadFallen/packages/container/reflux-player-ue-584"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + pat,
                                                  "Accept": "application/vnd.github+json"})
        try:
            with self.opener.open(req, timeout=30) as reply:
                data = reply.read(1024**2 + 1)
        except urllib.error.HTTPError as error:
            status = error.code
            error.close()
            if status == 404 and allow_missing:
                return None
            raise ProbeError(f"Unable to check UE package metadata (HTTP {status})") from None
        require(len(data) <= 1024**2, "Unexpected package metadata size")
        return json.loads(data)

    def private_package(self, pat):
        info = self.package_metadata(pat)
        require(info.get("visibility") == "private" and info.get("repository") is None,
                "UE package must be private and separate from the public repository")

    def exchange(self, method, url, headers, data=None, *, cdn=False):
        target = urllib.parse.urlsplit(url)
        require(target.scheme == "https" and target.hostname == (CDN if cdn else "ghcr.io")
                and target.username is None and target.port in (None, 443) and not target.fragment,
                "unexpected transport destination")
        require(not cdn or "Authorization" not in headers, "credential on blob redirect")
        req = urllib.request.Request(url, data=data, headers=headers | {"Accept-Encoding": "identity"},
                                     method=method)
        try:
            return self.opener.open(req, timeout=40)
        except urllib.error.HTTPError as error:
            return error
        except urllib.error.URLError as error:
            raise ConnectionError("GHCR connection failed") from error

    @contextlib.contextmanager
    def open_blob(self, descriptor):
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", descriptor.digest)
                and 0 < descriptor.size <= PART + INDEX_LIMIT, "invalid OCI object descriptor")
        url = self.url("blobs", descriptor.digest)
        for attempt in range(2):
            with self.exchange("GET", url, {"Authorization": "Bearer " + self.token}) as reply:
                if reply.code == 401 and attempt == 0:
                    self.refresh()
                    continue
                if reply.code in (302, 307, 308):
                    location = reply.headers.get("Location", "")
                    with self.exchange("GET", location, {}, cdn=True) as blob:
                        if blob.code in (401, 403) and attempt == 0:
                            continue  # Request a fresh signed CDN URL from GHCR.
                        self.check_blob(blob, descriptor.size)
                        yield blob
                        return
                self.check_blob(reply, descriptor.size)
                yield reply
                return
        raise ProbeError("Unable to refresh blob access")

    @staticmethod
    def check_blob(reply, size):
        if reply.code == 429 or 500 <= reply.code <= 599:
            raise ConnectionError(f"Transient blob HTTP {reply.code}")
        require(reply.code == 200 and reply.headers.get("Content-Encoding", "identity") == "identity",
                f"Unable to read OCI blob (HTTP {reply.code})")
        require(reply.headers.get("Content-Length", str(size)) == str(size), "OCI blob length changed")

    def store_blob(self, descriptor, body):
        require(self.scope == "pull,push", "Read-only registry transport")
        # A long import can outlive a registry bearer. Renew before each bounded PUT.
        self.refresh()
        url = self.start_upload(descriptor.digest)
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/octet-stream",
                   "Content-Length": str(descriptor.size)}
        with self.exchange("PUT", url, headers, body) as reply:
            require(reply.code == 201 and reply.headers.get("Docker-Content-Digest") == descriptor.digest,
                    f"OCI upload not confirmed (HTTP {reply.code})")

    def manifest(self, pin):
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", pin), "malformed manifest digest")
        for attempt in range(2):
            status, _, data = self.request("GET", self.url("manifests", pin), bearer=self.token,
                                           limit=1024**2, expected=(200, *DENIED))
            if status == 200:
                return data
            if status != 401 or attempt:
                break
            self.refresh()
        raise ProbeError(f"Unable to get pinned manifest (HTTP {status})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("import-local", "restore"))
    parser.add_argument("path", type=Path, help="local ZIP for import, new engine root for restore")
    parser.add_argument("--sha256", required=True, help="trusted full ZIP digest")
    parser.add_argument("--pin", help="trusted OCI manifest digest for restore")
    args = parser.parse_args()
    writing = args.phase == "import-local"
    try:
        require(re.fullmatch(r"[a-f0-9]{64}", args.sha256), "invalid expected ZIP digest")
        require(os.environ.get("E050_UE_PRIVATE_PACKAGE_VERIFIED") == PACKAGE,
                "Missing owner verification of production package and ACL")
        require(os.environ.get("E050_UE_REGISTRY_USER"), "Missing authorized registry login")
        pat = os.environ.pop("E050_UE_REGISTRY_TOKEN", "")
        master = bytes.fromhex(os.environ.pop("E050_UE_MASTER_KEY", ""))
        require(len(master) == 32, "Expected private 32-byte UE image key")
        registry = PrivateRegistry(basic_auth(pat, os.environ["E050_UE_REGISTRY_USER"]), writing)
        # Recheck visibility with the scoped credential before contacting GHCR.
        registry.private_package(pat)
        del pat
        if writing:
            # No running master ZIP download. Admission here assumes the ZIP is already on disk.
            temp_dir = Path(os.environ.get("RUNNER_TEMP") or args.path.parent)
            budget = DiskBudget(temp_dir, reserve_bytes=UE_RESERVE, reserve_inodes=16)
            budget.check(RESTORE_BUFFERS, 2)

            def send(descriptor, stream):
                budget.check(PART, 1)
                registry.store_blob(descriptor, stream)

            with args.path.open("rb") as source:
                actual = hashlib.file_digest(source, "sha256").hexdigest()
                require(hmac.compare_digest(actual, args.sha256), "UE source ZIP digest mismatch")
                source.seek(0)
                manifest, actual = produce_image(source, master, os.urandom(32), temp_dir, send,
                                                 require_android=True)
            require(hmac.compare_digest(actual, args.sha256), "UE source ZIP changed during import")
            run = os.environ.get("GITHUB_RUN_ID", "local")
            require(re.fullmatch(r"\d+|local", run), "invalid run ID")
            registry.refresh()
            registry.push({}, manifest, "linux-584-" + run)
            print(json.dumps({"manifest": digest(manifest), "zip_sha256": actual,
                              "android_components_verified": True, **budget.record()}))
        else:
            require(args.pin, "Restore requires --pin")
            registry.refresh()
            temp_dir = args.path.parent.resolve(strict=True)
            reserve = DiskBudget(temp_dir, reserve_bytes=UE_RESERVE)
            reserve.check(RESTORE_BUFFERS, 2)
            with verified_stream(registry.manifest(args.pin), args.pin, master, registry.open_blob,
                                 temp_dir, before_layer=lambda: reserve.check(PART, 1)) as source:
                with zipfile.ZipFile(source) as archive:
                    plan = prepare(archive)
                    print(json.dumps(restore(archive, plan, args.path, lambda: source.finish(args.sha256))))
    except (DiskBudgetError, ProbeError, Stop) as error:
        parser.exit(1, f"{error}\n")
    except Exception:
        parser.exit(1, "UE OCI operation failed. Sensitive transport and ZIP details omitted.\n")


if __name__ == "__main__":
    main()
