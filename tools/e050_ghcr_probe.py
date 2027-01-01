"""E-050.1 probe for the dedicated synthetic GHCR package."""
import argparse
import base64
import hashlib
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from e050_oci_model import IndexedWindow, InvalidTag, OCI, PART, Trace, Window, digest, encode, make_image

PACKAGE = "deadfallen/e050-oci-fixture"
BOOTSTRAP_PACKAGE = "deadfallen/e050-oci-bootstrap-fixture"
PRIVATE_PACKAGE = "deadfallen/e050-oci-private-fixture"
BOOTSTRAP_KEY = hashlib.sha256(b"E-050.1 public synthetic fixture key v1").digest()
HOST = "https://ghcr.io"
CDN = "pkg-containers.githubusercontent.com"
MAX_OBJECT = 16 * 1024**2
MAX_TRAFFIC = 4 * MAX_OBJECT
DENIED = {401, 403, 404}
MANIFEST = OCI + "manifest.v1+json"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ProbeError(Exception):
    pass


def require(condition, label):
    if not condition:
        raise ProbeError(label)


def report(message):
    print("::notice::" + message)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as out:
            print("- " + message, file=out)


class Registry:
    allowed_packages = {PACKAGE, BOOTSTRAP_PACKAGE, PRIVATE_PACKAGE}

    def __init__(self, package=PACKAGE):
        require(package in self.allowed_packages, "unexpected registry package")
        self.package = package
        self.opener = urllib.request.build_opener(NoRedirect())
        self.in_bytes = self.out_bytes = self.requests = 0
        self.token = None

    def request(self, method, url, *, bearer=None, basic=None, data=None, limit=MAX_OBJECT,
                expected=(200,), cut=None, redirect=False):
        parsed = urllib.parse.urlsplit(url)
        require(parsed.scheme == "https" and parsed.hostname in {"ghcr.io", CDN}
                and parsed.username is None and parsed.port in (None, 443), "unexpected registry host")
        if parsed.hostname != "ghcr.io":
            require(method == "GET" and not bearer and not basic, "credentials outside registry")
        sent = len(data or b"")
        require(self.in_bytes + self.out_bytes + sent + limit <= MAX_TRAFFIC, "traffic budget")
        headers = {"Accept-Encoding": "identity", "Accept": MANIFEST}
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        if basic:
            headers["Authorization"] = "Basic " + basic
        if data is not None:
            headers["Content-Type"] = MANIFEST if "/manifests/" in parsed.path else "application/octet-stream"
        self.out_bytes += sent
        self.requests += 1
        req = urllib.request.Request(url, data, headers, method=method)
        try:
            response = self.opener.open(req, timeout=20)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status = response.code
            if redirect and status in (302, 307, 308):
                location = response.headers.get("Location", "")
                target = urllib.parse.urlsplit(location)
                require(target.scheme == "https" and target.hostname == CDN, "unexpected blob redirect")
                return self.request("GET", location, limit=limit, expected=expected, cut=cut)
            require(status in expected, f"unexpected HTTP {int(status)}")
            if status in DENIED:
                return status, response.headers, b""
            # Limit actual bytes even if a server omits Content-Length.
            require(response.headers.get("Content-Encoding", "identity") == "identity", "unexpected encoding")
            body = response.read(cut if cut is not None else limit + 1)
            self.in_bytes += len(body)
            require(len(body) <= limit, "response exceeds limit")
            return status, response.headers, body

    def authorize(self, scope, basic=None, anonymous=False):
        query = urllib.parse.urlencode({"service": "ghcr.io", "scope": f"repository:{self.package}:{scope}"})
        expected = (200, *DENIED) if anonymous else (200,)
        status, _, body = self.request("GET", HOST + "/token?" + query, basic=basic,
                                       limit=16384, expected=expected)
        token = json.loads(body)["token"] if status == 200 else None
        require(status != 200 or isinstance(token, str) and bool(token), "registry token missing")
        return status, token

    def url(self, kind, name):
        return f"{HOST}/v2/{self.package}/{kind}/{name}"

    def get(self, kind, name, *, cut=None):
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", name), "malformed digest")
        return self.request("GET", self.url(kind, name), bearer=self.token,
                            limit=1024**2, cut=cut, redirect=(kind == "blobs"))[2]

    def denied_objects(self, pin, blob, bearer):
        return [self.request("GET", self.url(kind, name), bearer=bearer,
                             expected=DENIED, limit=0)[0]
                for kind, name in (("manifests", pin), ("blobs", blob))]

    def check_private(self, pin, blob):
        status, token = self.authorize("pull", anonymous=True)
        statuses = self.denied_objects(pin, blob, None)
        if token:
            statuses.extend(self.denied_objects(pin, blob, token))
        report(f"anonymous_token_http={status} anonymous_object_http={'/'.join(map(str, statuses))}")

    def check_repository_denied(self, pin, blob, basic):
        status, token = self.authorize("pull", basic=basic, anonymous=True)
        statuses = self.denied_objects(pin, blob, token) if token else []
        report(f"source_repo_token_http={status} source_repo_object_http={'/'.join(map(str, statuses)) or 'not_issued'}")

    def start_upload(self, name):
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", name), "malformed blob digest")
        start = self.url("blobs", "uploads/")
        _, headers, _ = self.request("POST", start, bearer=self.token, data=b"",
                                     expected=(202,), limit=0)
        location = headers.get("Location")
        require(location, "upload location missing")
        # An HTTP relative Location is resolved against the upload request URI.
        upload = urllib.parse.urljoin(start, location)
        parsed = urllib.parse.urlsplit(upload)
        require(parsed.scheme == "https" and parsed.hostname == "ghcr.io"
                and parsed.username is None and parsed.port in (None, 443),
                "upload location outside registry origin")
        # GHCR has used the singular /blobs/upload/ form in Location.
        # Accept either spelling within the fixed package only.
        prefixes = tuple(f"/v2/{self.package}/blobs/{route}/"
                         for route in ("upload", "uploads"))
        prefix = next((p for p in prefixes if parsed.path.startswith(p)), None)
        require(prefix is not None, "upload location outside fixed package")
        session = urllib.parse.unquote(parsed.path[len(prefix):])
        require(session and session not in {".", ".."} and "/" not in session
                and "\\" not in session and "%" not in session and not parsed.fragment,
                "invalid upload session path")
        return upload + ("&" if parsed.query else "?") + urllib.parse.urlencode({"digest": name})

    def push(self, blobs, manifest, tag):
        for name, body in blobs.items():
            dest = self.start_upload(name)
            self.request("PUT", dest, data=body, bearer=self.token, expected=(201,), limit=0)
        _, headers, _ = self.request("PUT", self.url("manifests", tag), data=manifest,
                                     bearer=self.token, expected=(201,), limit=0)
        require(headers.get("Docker-Content-Digest") == digest(manifest), "published digest mismatch")


def original():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(zipfile.ZipInfo("synthetic.bin"), random.Random(501).randbytes(PART + 4096))
    return out.getvalue()


def keys(master, salt):
    derived = HKDF(algorithm=hashes.SHA256(), length=64, salt=salt,
                   info=b"reflux/e050-ghcr-fixture/v1").derive(master)
    return derived[:32], derived[32:]


def image(source, bulk_key, idx_key):
    trace = Trace(source)
    with zipfile.ZipFile(trace) as z:
        z.infolist()
    index = encode([[offset, base64.b64encode(data).decode("ascii")] for offset, data in trace.ranges])
    blobs, manifest = make_image(source, bulk_key)
    index_objects, index_manifest = make_image(index, idx_key)
    doc = json.loads(manifest)
    index_doc = json.loads(index_manifest)
    index_layer, = index_doc["layers"]
    require(len(doc["layers"]) == 2, "wrong fixture layer count")
    doc["layers"].append(index_layer)
    blobs[index_layer["digest"]] = index_objects[index_layer["digest"]]
    config = json.loads(blobs.pop(doc["config"]["digest"]))
    config["rootfs"]["diff_ids"].append(index_layer["digest"])
    config["config"]["Labels"]["test.index.size"] = str(len(index))
    raw = encode(config)
    doc["config"].update(digest=digest(raw), size=len(raw))
    blobs[digest(raw)] = raw
    final = encode(doc)
    require(sum(map(len, blobs.values())) + len(final) <= MAX_OBJECT, "fixture exceeds 16 MiB")
    return blobs, final


def model_manifest(layers, size):
    config = encode({"config": {"Labels": {"test.zip.size": str(size)}}})
    return config, encode({"config": {"digest": digest(config), "size": len(config)}, "layers": layers})


def recovery(fetch, manifest, pin, bulk_key, idx_key, source, broken):
    require(digest(manifest) == pin, "manifest digest mismatch")
    doc = json.loads(manifest)
    require(doc["mediaType"] == MANIFEST and len(doc["layers"]) == 3, "unexpected fixture manifest")
    config_desc = doc["config"]
    config = fetch(config_desc["digest"])
    require(digest(config) == config_desc["digest"] and len(config) == config_desc["size"],
            "config mismatch")
    labels = json.loads(config)["config"]["Labels"]
    size = int(labels["test.index.size"])
    require(0 < size <= PART and int(labels["test.zip.size"]) == len(source), "unexpected fixture dimensions")
    local, index_doc = model_manifest(doc["layers"][2:], size)
    index_window = Window(lambda name: local if name == digest(local) else fetch(name),
                          index_doc, digest(index_doc), idx_key)
    ranges = [(offset, base64.b64decode(raw, validate=True)) for offset, raw in json.loads(index_window.read())]
    require(all(0 <= start <= start + len(data) <= len(source)
                and data == source[start:start+len(data)] for start, data in ranges), "index mismatch")
    local, bulk_doc = model_manifest(doc["layers"][:2], len(source))
    local_pin = digest(local)

    def reader(transform=lambda data: data, key=bulk_key):
        first = doc["layers"][0]["digest"]

        def get(name):
            if name == local_pin:
                return local
            return transform(fetch(name)) if name == first else fetch(name)

        window = IndexedWindow(get, bulk_doc, digest(bulk_doc), key)
        window.archive_hash = hashlib.sha256()
        return window

    first = doc["layers"][0]["digest"]
    for mode, build, expected in (
        ("wrong_key", lambda: reader(key=bytes(x ^ 1 for x in bulk_key)), InvalidTag),
        ("modified_layer", lambda: reader(lambda data: bytes([data[0] ^ 1]) + data[1:]), ValueError),
    ):
        try:
            build().load(0)
        except expected:
            report(mode + "=rejected")
        else:
            raise ProbeError(mode + " accepted")

    clipped = broken(first)
    require(0 < len(clipped) < doc["layers"][0]["size"], "interruption fixture mismatch")
    interrupted = IndexedWindow(lambda name: local if name == local_pin else clipped,
                                bulk_doc, digest(bulk_doc), bulk_key)
    interrupted.archive_hash = hashlib.sha256()
    try:
        interrupted.load(0)
    except ValueError:
        require(not interrupted.cache and interrupted.calls == 0, "partial layer cached")
        report(f"simulated_cutoff=rejected partial_bytes={len(clipped)}")
    else:
        raise ProbeError("partial layer accepted")

    recovered = reader()
    recovered.ranges = ranges
    with zipfile.ZipFile(recovered) as archive:
        with archive.open("synthetic.bin") as extracted:
            while extracted.read(32768):
                pass
    for i in range(recovered.calls, len(recovered.layers)):
        recovered.load(i)
    require(recovered.archive_hash.digest() == hashlib.sha256(source).digest(), "recovered ZIP mismatch")
    report(f"restore=verified zip_sha256=verified zip_crc=verified full_read_after_cutoff=verified zip_bytes={len(source)} cache_peak_bytes={recovered.peak} "
          f"data_layers={recovered.calls} index_layers={index_window.calls}")


def verify_access(registry, pin, first, *, bootstrap):
    if bootstrap:
        # Fixed, generated fixture with public test key only. Transport can
        # succeed even if this package is public; this is never a privacy gate.
        require(registry.package == BOOTSTRAP_PACKAGE, "bootstrap package mismatch")
        report("privacy_acceptance=pending synthetic_transport_only=true")
    else:
        registry.check_private(pin, first)


def basic_auth(token, login):
    require(token and login, "missing registry credentials")
    return base64.b64encode((login + ":" + token).encode()).decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("publish", "restore", "bootstrap-publish", "bootstrap-restore",
                                         "private-seed", "private-restore"))
    mode = parser.parse_args().mode
    bootstrap = mode.startswith("bootstrap-")
    private = mode.startswith("private-")
    start = time.monotonic()
    package = PRIVATE_PACKAGE if private else BOOTSTRAP_PACKAGE if bootstrap else PACKAGE
    registry = Registry(package)
    try:
        if bootstrap or private:
            master = BOOTSTRAP_KEY
        else:
            require(os.environ.get("E050_PACKAGE_APPROVED") == PACKAGE, "owner package ACL attestation missing")
            master = bytes.fromhex(os.environ.pop("E050_TEST_KEY", ""))
            require(len(master) == 32, "test key must contain 32 random bytes")
        token = os.environ.pop("E050_REGISTRY_TOKEN", "")
        login = os.environ.get("E050_REGISTRY_USER") if private else os.environ.get("GITHUB_ACTOR")
        basic = basic_auth(token, login)
        source = original()
        if mode in {"publish", "bootstrap-publish", "private-seed"}:
            salt = os.urandom(32)
            blobs, manifest = image(source, *keys(master, salt))
            pin = digest(manifest)
            _, registry.token = registry.authorize("pull,push", basic=basic)
            require(registry.token, "publish authorization missing")
            tag = ("bootstrap-" if bootstrap else "synthetic-") + str(int(os.environ["GITHUB_RUN_ID"]))
            registry.push(blobs, manifest, tag)
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print(f"pin={pin}\nsalt={salt.hex()}", file=out)
            if private:
                report(f"fixture_salt={salt.hex()}")
            report(f"published={pin} image_bytes={sum(map(len, blobs.values())) + len(manifest)}")
        else:
            salt = bytes.fromhex(os.environ["E050_SALT"])
            pin = os.environ["E050_PIN"]
            _, registry.token = registry.authorize("pull", basic=basic)
            require(registry.token and len(salt) == 32, "restore authorization or salt missing")
            manifest = registry.get("manifests", pin)
            require(digest(manifest) == pin, "manifest pin mismatch")
            first = json.loads(manifest)["layers"][0]["digest"]
            require(re.fullmatch(r"sha256:[0-9a-f]{64}", first), "malformed blob digest")
            verify_access(registry, pin, first, bootstrap=bootstrap)
            if private:
                source_basic = basic_auth(os.environ.pop("E050_SOURCE_REPO_TOKEN", ""),
                                          os.environ.get("GITHUB_ACTOR"))
                registry.check_repository_denied(pin, first, source_basic)
            recovery(lambda name: registry.get("blobs", name), manifest, pin, *keys(master, salt),
                     source, lambda name: registry.get("blobs", name, cut=64))
    except ProbeError as error:
        print(f"::error::{error}")
        return 1
    except Exception:
        print("::error::GHCR transport, fixture or configuration failure")
        return 1
    finally:
        report(f"requests={registry.requests} body_sent_bytes={registry.out_bytes} "
              f"body_read_bytes={registry.in_bytes} seconds={time.monotonic() - start:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
