"""Bounded OCI layer framing for E-050.4. No registry or credentials in this module."""
from collections import namedtuple
import hashlib
import hmac
from http.client import IncompleteRead
import io
import json
import re
import struct
import tarfile
import tempfile
import zipfile

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from e050_oci_model import OCI, digest, encode
from e050_restore import prepare

PART = 512 * 1024**2
INDEX_LIMIT = 100 * 1024**2
CHUNK = 1024**2
TAG = 16
INDEX_LAYER = 2**64 - 1
ENTRY = "opt/toolchain/layer.enc"
Descriptor = namedtuple("Descriptor", "digest size")
MAX_INDEX_RANGES = 4096
INDEX_HEADER = struct.Struct(">QI")


class ShortLayer(OSError):
    pass


def encode_index(ranges, size):
    if not 0 < len(ranges) <= MAX_INDEX_RANGES:
        raise ValueError("Invalid ZIP index range count")
    out = io.BytesIO()
    for (offset, length), data in sorted(ranges.items()):
        if not (0 <= offset < size and length == len(data) and 0 < length <= size - offset):
            raise ValueError("Invalid ZIP index range")
        if out.tell() + INDEX_HEADER.size + length > INDEX_LIMIT:
            raise ValueError("ZIP index exceeds limit")
        out.write(INDEX_HEADER.pack(offset, length))
        out.write(data)
    return out.getvalue()


def decode_index(index, size):
    if not 0 < len(index) <= INDEX_LIMIT:
        raise ValueError("Invalid ZIP index length")
    ranges = {}
    pos = 0
    view = memoryview(index)
    while pos < len(index):
        if len(index) - pos < INDEX_HEADER.size:
            raise ValueError("Truncated ZIP index header")
        offset, length = INDEX_HEADER.unpack_from(index, pos)
        pos += INDEX_HEADER.size
        key = offset, length
        if not (0 <= offset < size and 0 < length <= min(size - offset, len(index) - pos)) or key in ranges:
            raise ValueError("Invalid or duplicate ZIP index range")
        if len(ranges) == MAX_INDEX_RANGES:
            raise ValueError("Invalid ZIP index range count")
        ranges[key] = view[pos:pos + length]
        pos += length
    return ranges


class IndexSource:
    """Record the bounded metadata reads required by the existing ZIP planner."""

    def __init__(self, source):
        self.source = source
        self.ranges = {}
        self.used = 0
        self.size = source.seek(0, 2)
        source.seek(0)

    def tell(self):
        return self.source.tell()

    def seek(self, offset, whence=0):
        return self.source.seek(offset, whence)

    def seekable(self):
        return True

    def read(self, size=-1):
        offset = self.tell()
        size = min(size, self.size - offset) if size >= 0 else self.size - offset
        key = (offset, size)
        if size and key not in self.ranges and (len(self.ranges) == MAX_INDEX_RANGES
                or self.used + INDEX_HEADER.size + size > INDEX_LIMIT):
            raise ValueError("ZIP index exceeds limit")
        data = self.source.read(size)
        if len(data) != size:
            raise OSError("Short input while indexing ZIP")
        if size and key not in self.ranges:
            self.ranges[key] = data
            self.used += INDEX_HEADER.size + size
        return data



def key_for_image(master, salt):
    if len(master) != 32 or len(salt) != 32:
        raise ValueError("Expected 32-byte image master key and unique random salt")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt,
                info=b"RefluxPlayer/e050-oci-layer/v1").derive(master)


def cipher(key, number, length, encrypt):
    nonce = number.to_bytes(12, "big")
    ctx = Cipher(algorithms.AES(key), modes.GCM(nonce))
    ctx = ctx.encryptor() if encrypt else ctx.decryptor()
    ctx.authenticate_additional_data(struct.pack(">QQ", number, length))
    return ctx


class EncodedLayer:
    def __init__(self, source, key, number, length):
        self.source = source
        self.ctx = cipher(key, number, length, True)
        self.left = length
        self.tag = None

    def read(self, size):
        count = min(self.left, size)
        data = self.source.read(count)
        if len(data) != count:
            raise OSError("Short input while creating OCI layer")
        self.left -= count
        out = self.ctx.update(data)
        if size > count:
            if self.tag is None:
                self.ctx.finalize()
                self.tag = self.ctx.tag
            out += self.tag[:size-count]
            self.tag = self.tag[size-count:]
        return out


class HashedStream:
    def __init__(self, stream, limit=None):
        self.stream = stream
        self.digest = hashlib.sha256()
        self.size = 0
        self.limit = limit

    def read(self, size):
        # A tar reader may request a block bigger than the remaining bytes.
        allowed = min(size, self.limit - self.size)
        data = self.stream.read(allowed)
        if len(data) != allowed:
            raise ShortLayer("Short OCI layer")
        self.digest.update(data)
        self.size += len(data)
        return data

    def write(self, data):
        if self.stream.write(data) != len(data):
            raise OSError("Short write while creating OCI layer")
        self.digest.update(data)
        self.size += len(data)

    def descriptor(self):
        return Descriptor("sha256:" + self.digest.hexdigest(), self.size)


def layer_size(length):
    member = tarfile.BLOCKSIZE + ((length + TAG + 511) // 512) * 512
    return ((member + 1024 + tarfile.RECORDSIZE - 1) // tarfile.RECORDSIZE) * tarfile.RECORDSIZE


def write_layer(source, output, key, number, length):
    if not 0 < length <= (INDEX_LIMIT if number == INDEX_LAYER else PART):
        raise ValueError("OCI layer payload is out of bounds")
    writer = HashedStream(output)
    with tarfile.open(fileobj=writer, mode="w|", format=tarfile.USTAR_FORMAT) as tar:
        entry = tarfile.TarInfo(ENTRY)
        entry.size = length + TAG
        tar.addfile(entry, EncodedLayer(source, key, number, length))
    return writer.descriptor()


def read_layer(source, output, descriptor, key, number, length):
    """Output stays private and must be discarded on any verification error."""
    if (not 0 < length <= (INDEX_LIMIT if number == INDEX_LAYER else PART)
            or descriptor.size != layer_size(length)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", descriptor.digest)):
        raise ValueError("Invalid OCI layer descriptor")
    reader = HashedStream(source, descriptor.size)
    with tarfile.open(fileobj=reader, mode="r|") as tar:
        entry = tar.next()
        if entry is None or entry.name != ENTRY or not entry.isreg() or entry.size != length + TAG:
            raise ValueError("Unexpected OCI layer tar layout")
        ctx = cipher(key, number, length, False)
        with tar.extractfile(entry) as encoded:
            remaining = length
            while remaining:
                count = min(remaining, CHUNK)
                encrypted = encoded.read(count)
                if len(encrypted) != count:
                    raise ShortLayer("Truncated OCI ciphertext")
                plain = ctx.update(encrypted)
                if output.write(plain) != len(plain):
                    raise OSError("Short write while restoring OCI layer")
                remaining -= count
            ctx.finalize_with_tag(encoded.read(TAG))
        if tar.next() is not None:
            raise ValueError("Additional OCI layer entries")
    while reader.read(CHUNK):
        pass
    if not hmac.compare_digest(reader.descriptor().digest, descriptor.digest):
        raise ValueError("OCI layer digest mismatch")
    if source.read(1):
        raise ValueError("OCI layer response exceeds its descriptor")
    output.seek(0)


def oci_descriptor(blob):
    return {"mediaType": OCI + "layer.v1.tar", "digest": blob.digest, "size": blob.size}


class StreamZip:
    """Read ZIP metadata from authenticated ranges and stream the other reads in order."""

    def __init__(self, open_blob, layers, key, size, index, temporary, *, part=PART,
                 before_layer=lambda: None):
        if not 0 < part <= PART or size <= 0 or len(layers) != (size + part - 1) // part:
            raise ValueError("OCI image does not match ZIP size")
        self.open_blob, self.layers, self.key = open_blob, layers, key
        self.size, self.index, self.temporary, self.part = size, index, temporary, part
        self.before_layer = before_layer
        self.pos = self.next_layer = 0
        self.archive_hash = hashlib.sha256()
        self.current = None

    def close(self):
        if self.current is not None:
            self.current.close()
            self.current = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def load(self, number):
        if number < self.next_layer - 1:
            raise ValueError("Unindexed backward ZIP read")
        while self.next_layer <= number:
            self.close()
            i = self.next_layer
            length = min(self.part, self.size - i * self.part)
            for attempt in range(2):
                self.before_layer()
                stage = tempfile.TemporaryFile(dir=self.temporary)
                try:
                    with self.open_blob(self.layers[i]) as source:
                        read_layer(source, stage, self.layers[i], self.key, i, length)
                    self.check_index(stage, i * self.part, length)
                    stage.seek(0)
                    while chunk := stage.read(CHUNK):
                        self.archive_hash.update(chunk)
                except (ShortLayer, IncompleteRead, ConnectionError, TimeoutError):
                    stage.close()
                    if attempt != 0:
                        raise
                except BaseException:
                    stage.close()
                    raise
                else:
                    break
            self.current = stage
            self.next_layer += 1
        return self.current

    def check_index(self, stage, start, length):
        for (offset, size), data in self.index.items():
            first, last = max(offset, start), min(offset + size, start + length)
            if first < last:
                stage.seek(first - start)
                expected = data[first - offset:last - offset]
                for pos in range(0, len(expected), CHUNK):
                    block = expected[pos:pos + CHUNK]
                    if stage.read(len(block)) != block:
                        raise ValueError("ZIP index contradicts authenticated data layer")

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence] + offset
        if not 0 <= pos <= self.size:
            raise ValueError("ZIP seek out of bounds")
        self.pos = pos
        return pos

    def read(self, size=-1):
        end = self.size if size < 0 else min(self.pos + size, self.size)
        size = end - self.pos
        if size > INDEX_LIMIT:
            raise ValueError("ZIP read exceeds metadata bound")
        data = self.index.get((self.pos, size))
        if data is not None:
            self.pos = end
            return bytes(data)
        out = io.BytesIO()
        while self.pos < end:
            number, offset = divmod(self.pos, self.part)
            count = min(self.part - offset, end - self.pos)
            file = self.load(number)
            file.seek(offset)
            block = file.read(count)
            if len(block) != count:
                raise OSError("Short verified layer read")
            out.write(block)
            self.pos += count
        return out.getvalue()

    def finish(self, expected):
        self.load(len(self.layers) - 1)
        if not hmac.compare_digest(self.archive_hash.hexdigest(), expected):
            raise ValueError("ZIP SHA-256 mismatch")


def object_descriptor(data, kind):
    return {"mediaType": OCI + kind, "digest": digest(data), "size": len(data)}


def produce_image(source, master, salt, temp_dir, store, *, part=PART, require_android=False):
    """Send one bounded encrypted layer at a time to store(descriptor, file)."""
    if not 0 < part <= PART:
        raise ValueError("Invalid layer size")
    traced = IndexSource(source)
    with zipfile.ZipFile(traced) as archive:
        prepare(archive, require_android=require_android)
    raw_index = encode_index(traced.ranges, traced.size)
    archive_hash = hashlib.sha256()
    key = key_for_image(master, salt)
    layers = []

    def store_layer(stream, number, length):
        with tempfile.TemporaryFile(dir=temp_dir) as output:
            descriptor = write_layer(stream, output, key, number, length)
            output.seek(0)
            store(descriptor, output)
        layers.append(oci_descriptor(descriptor))

    class Input:
        def read(self, length):
            data = source.read(length)
            archive_hash.update(data)
            return data

    source.seek(0)
    for i, start in enumerate(range(0, traced.size, part)):
        store_layer(Input(), i, min(part, traced.size - start))
    if source.read(1):
        raise ValueError("ZIP grew during image creation")
    store_layer(io.BytesIO(raw_index), INDEX_LAYER, len(raw_index))

    config = encode({"os": "linux", "architecture": "amd64",
                     "rootfs": {"type": "layers", "diff_ids": [layer["digest"] for layer in layers]},
                     "config": {"Labels": {"reflux.e050.format": "v1", "reflux.e050.salt": salt.hex(),
                                           "reflux.e050.zip_size": str(traced.size),
                                           "reflux.e050.part_size": str(part),
                                           "reflux.e050.index_size": str(len(raw_index))}}})
    cfg = object_descriptor(config, "config.v1+json")
    store(Descriptor(cfg["digest"], cfg["size"]), io.BytesIO(config))
    manifest = encode({"schemaVersion": 2, "mediaType": OCI + "manifest.v1+json",
                       "layers": layers, "config": cfg})
    # Caller publishes the manifest only after it accepts the source hash.
    return manifest, archive_hash.hexdigest()


def verified_stream(manifest, pin, master, open_blob, temp_dir, *, before_layer=lambda: None):
    """Build a bounded reader from a pinned manifest and authenticated index."""
    if len(manifest) > INDEX_LIMIT or not hmac.compare_digest(digest(manifest), pin):
        raise ValueError("OCI manifest digest mismatch")
    document = json.loads(manifest)
    if document.get("schemaVersion") != 2 or document.get("mediaType") != OCI + "manifest.v1+json":
        raise ValueError("Invalid OCI image manifest")
    raw_layers = document["layers"]
    if len(raw_layers) < 2 or any(d.get("mediaType") != OCI + "layer.v1.tar" for d in raw_layers):
        raise ValueError("Invalid OCI image layers")
    layers = [Descriptor(d["digest"], d["size"]) for d in raw_layers]
    cfg = document["config"]
    if (cfg.get("mediaType") != OCI + "config.v1+json" or not 0 < cfg["size"] <= INDEX_LIMIT
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", cfg["digest"])):
        raise ValueError("Invalid OCI image config descriptor")
    with open_blob(Descriptor(cfg["digest"], cfg["size"])) as file:
        data = file.read(cfg["size"])
        if len(data) != cfg["size"] or digest(data) != cfg["digest"] or file.read(1):
            raise ValueError("OCI image config digest mismatch")
    config = json.loads(data)
    if (config.get("os") != "linux" or config.get("architecture") != "amd64"
            or config.get("rootfs") != {"type": "layers", "diff_ids": [d.digest for d in layers]}):
        raise ValueError("OCI config does not match the Linux layer layout")
    labels = config["config"]["Labels"]
    if labels.get("reflux.e050.format") != "v1":
        raise ValueError("Unknown OCI transport format")
    size, part, index_size = (int(labels[f"reflux.e050.{field}"]) for field in
                              ("zip_size", "part_size", "index_size"))
    if not 0 < part <= PART or size <= 0 or len(layers) - 1 != (size + part - 1) // part:
        raise ValueError("OCI image does not match ZIP size")
    key = key_for_image(master, bytes.fromhex(labels["reflux.e050.salt"]))
    index = io.BytesIO()
    before_layer()
    with open_blob(layers[-1]) as file:
        read_layer(file, index, layers[-1], key, INDEX_LAYER, index_size)
    metadata = decode_index(index.getvalue(), size)
    return StreamZip(open_blob, layers[:-1], key, size, metadata, temp_dir, part=part,
                     before_layer=before_layer)
