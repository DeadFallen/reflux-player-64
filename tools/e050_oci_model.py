"""Offline E-050 experiment. Synthetic input only, no registry, secrets or UE.
Run with python3 -B tools/e050_oci_model.py (requires cryptography).
"""
import argparse
import collections
import hashlib
import io
import json
import random
import tarfile
import zipfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ue_zip_probe import dry_run

PART = 256 * 1024  # deliberately small to force boundaries
OCI = "application/vnd.oci.image."
VERSION = b'{"MajorVersion":5,"MinorVersion":8,"PatchVersion":4}'


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def make_image(source, key):
    """Model the OCI objects in memory on the producer side only."""
    objects = {}

    def add(data, kind):
        name = digest(data)
        objects[name] = data
        return dict(mediaType=OCI + kind, digest=name, size=len(data))

    layers = []
    cipher = AESGCM(key)  # fresh key for each image, one frame per test layer
    for i, pos in enumerate(range(0, len(source), PART)):
        block = source[pos:pos + PART]
        encrypted = cipher.encrypt(i.to_bytes(12, "big"), block, encode([i, len(source)]))
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            entry = tarfile.TarInfo(f"opt/toolchain/{i:05d}.enc")
            entry.size = len(encrypted)
            tar.addfile(entry, io.BytesIO(encrypted))
        layers.append(add(out.getvalue(), "layer.v1.tar"))
    config = dict(os="linux", architecture="amd64",
                  rootfs=dict(type="layers", diff_ids=[x["digest"] for x in layers]),
                  config=dict(Labels={"test.zip.size": str(len(source))}))
    manifest = encode(dict(schemaVersion=2, mediaType=OCI + "manifest.v1+json",
                           config=add(encode(config), "config.v1+json"), layers=layers))
    return objects, manifest


class Window:
    """Pull complete blobs from a mock registry, expose seek/read to zipfile."""
    def __init__(self, get, manifest, pin, key):
        if digest(manifest) != pin:
            raise ValueError("manifest")
        self.get = get
        self.cipher = AESGCM(key)
        self.pos = self.used = self.peak = self.calls = 0
        self.cache = collections.OrderedDict()
        doc = json.loads(manifest)
        self.layers = doc["layers"]
        self.size = int(json.loads(self.blob(doc["config"]))["config"]["Labels"]["test.zip.size"])
        if len(self.layers) != (self.size + PART - 1) // PART:
            raise ValueError("layer count")

    def blob(self, desc):
        data = self.get(desc["digest"])
        self.used += len(data)
        if len(data) != desc["size"] or digest(data) != desc["digest"]:
            raise ValueError("blob")
        return data

    def load(self, i):
        if i not in self.cache:
            if len(self.cache) == 2:
                self.cache.popitem(last=False)
            raw = self.blob(self.layers[i])
            self.calls += 1
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
                entry, = tar.getmembers()
                expected = min(PART, self.size - i * PART)
                if (entry.name != f"opt/toolchain/{i:05d}.enc" or not entry.isreg()
                        or entry.size != expected + 16):
                    raise ValueError("layout")
                encrypted = tar.extractfile(entry).read()
            self.cache[i] = self.cipher.decrypt(i.to_bytes(12, "big"), encrypted,
                                                encode([i, self.size]))
            self.peak = max(self.peak, sum(map(len, self.cache.values())))
        self.cache.move_to_end(i)
        return self.cache[i]

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence] + offset
        if not 0 <= pos <= self.size:
            raise ValueError("offset")
        self.pos = pos
        return pos

    def read(self, n=-1):
        output = bytearray()
        end = self.size if n < 0 else min(self.size, self.pos + n)
        while self.pos < end:
            i, j = divmod(self.pos, PART)
            length = min(PART - j, end - self.pos)
            output.extend(self.load(i)[j:j + length])
            self.pos += length
        return bytes(output)


def fixture():
    out = io.BytesIO()
    payload = random.Random(584).randbytes(5 * PART + 71)
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("Engine/Build/Build.version", VERSION)
        archive.writestr("Engine/Build/InstalledBuild.txt", b"")
        archive.writestr("Engine/model.bin", payload, compress_type=zipfile.ZIP_DEFLATED)
        for i in range(65536 - 3):
            archive.writestr(f"Engine/stub/{i}", b"")
    return out.getvalue(), payload


class Trace(io.BytesIO):
    """Record only the ranges needed to parse the ZIP central directory."""
    def __init__(self, source):
        super().__init__(source)
        self.ranges = []

    def read(self, n=-1):
        start = self.tell()
        data = super().read(n)
        if data:
            self.ranges.append((start, data))
        return data


class IndexedWindow(Window):
    """The producer's trusted small index is separate from the bulk layers."""
    def load(self, i):
        if i not in self.cache:
            if i != self.calls:
                raise ValueError("non-sequential image read")
            self.archive_hash.update(super().load(i))
        return self.cache[i]

    def read(self, n=-1):
        end = self.size if n < 0 else min(self.pos + n, self.size)
        for start, data in self.ranges:
            if start <= self.pos and end <= start + len(data):
                result = data[self.pos - start:end - start]
                self.pos = end
                return result
        return super().read(n)


def linear_pass(source, objects, manifest, pin, key):
    # The model passes the index in memory. A real package must authenticate it.
    trace = Trace(source)
    with zipfile.ZipFile(trace) as z:
        assert len(z.infolist()) == 65536
    reader = IndexedWindow(objects.__getitem__, manifest, pin, key)
    reader.ranges = trace.ranges
    reader.archive_hash = hashlib.sha256()
    with zipfile.ZipFile(reader) as archive:
        assert reader.calls == 0
        for member in sorted(archive.infolist(), key=lambda item: item.header_offset):
            with archive.open(member) as f:
                while f.read(32768):
                    pass  # consume through EOF to verify CRC, without writing any files
    # Include the directory tail in the whole-object checksum, even if not extracted.
    before_tail = reader.calls
    for i in range(reader.calls, len(reader.layers)):
        reader.load(i)
    assert reader.archive_hash.digest() == hashlib.sha256(source).digest()
    assert reader.calls == len(reader.layers)
    print("index_raw_bytes=%d ordered_member_fetches=%d including_tail=%d"
          % (sum(len(b) for _, b in trace.ranges), before_tail, reader.calls))


def test_large_offsets():
    # Virtual prefix with no corresponding allocation. Only the synthetic tail exists.
    count = 299959
    length = 39819212076
    stub = "Engine/Source/synthetic/" + "v" * 91 + "/"
    paths = (len("Engine/Build/Build.version") + len("Engine/Build/InstalledBuild.txt")
             + (count - 2) * (len(stub) + 6))
    # Local + central + ZIP64 offset extra per entry, then ZIP64 and legacy trailers.
    tail_size = (30 + 46 + 12) * count + 2 * paths + len(VERSION) + 56 + 20 + 22
    base = length - tail_size

    class VirtualTail(io.BytesIO):
        size = length
        used = 0

        def tell(self):
            return base + super().tell()

        def seek(self, offset, whence=0):
            pos = (0, self.tell(), self.size)[whence] + offset
            if pos < base or pos > length:
                raise ValueError("outside synthetic tail")
            return base + super().seek(pos - base)

        def read(self, n=-1):
            data = super().read(n)
            self.used += len(data)
            return data

    with VirtualTail() as stream:
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("Engine/Build/Build.version", VERSION)
            archive.writestr("Engine/Build/InstalledBuild.txt", b"")
            for i in range(count - 2):
                archive.writestr(stub + f"{i:06d}", b"")
        del archive
        assert stream.tell() == length and base > 2**32
        report = dry_run(stream)
        assert report["build"]["ue584"] and report["bytes"]["files"] == count
        print("virtual_bytes=%d entries=%d first_offset=%d metadata=%d"
              % (length, count, base, stream.used))


def main():
    source, payload = fixture()
    assert b"PK\x06\x06" in source[-120:]  # ZIP64 EOCD, >65535 entries
    key = AESGCM.generate_key(bit_length=256)
    objects, manifest = make_image(source, key)
    pin = digest(manifest)
    window = Window(objects.__getitem__, manifest, pin, key)
    report = dry_run(window)
    assert report["build"]["ue584"] and report["build"]["marker"]
    assert report["bytes"]["files"] == 65536
    with zipfile.ZipFile(window) as archive:
        with archive.open("Engine/model.bin") as reader:
            h = hashlib.sha256()
            while chunk := reader.read(32768):
                h.update(chunk)
            assert h.digest() == hashlib.sha256(payload).digest()
    assert window.peak <= 2 * PART
    linear_pass(source, objects, manifest, pin, key)
    # Damage a descriptor target, change the manifest, remove a layer, try a wrong key.
    def corrupt(name):
        data = objects[name]
        return data if name != window.layers[0]["digest"] else bytes([data[0] ^ 1]) + data[1:]

    for get, doc, secret, error in (
        (corrupt, manifest, key, ValueError),
        (objects.__getitem__, manifest + b" ", key, ValueError),
        (objects.__getitem__, manifest, AESGCM.generate_key(bit_length=256), InvalidTag),
        (lambda name: objects[name] if name != window.layers[0]["digest"] else b"", manifest, key, ValueError),
    ):
        try:
            Window(get, doc, pin, secret).read(1)
        except error:
            continue
        raise AssertionError("invalid input accepted")
    print("entries=65536 zip_bytes=%d layers=%d cache_peak_bytes=%d layer_fetches=%d "
          "wire_model_bytes=%d rejected=4" % (len(source), len(window.layers), window.peak,
                                              window.calls, window.used))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--large-offsets", action="store_true")
    args = parser.parse_args()
    main()
    if args.large_offsets:
        test_large_offsets()
