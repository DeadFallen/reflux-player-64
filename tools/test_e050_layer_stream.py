"""Small OCI stream fixtures. No registry, install keys or engine downloads."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from cryptography.exceptions import InvalidTag
from e050_layer_stream import (
    Descriptor, INDEX_LAYER, IndexSource, StreamZip, decode_index, encode_index,
    key_for_image, layer_size, produce_image, read_layer, verified_stream, write_layer,
)
from e050_restore import prepare, restore
from test_e050_restore import fixture


class LayerTest(unittest.TestCase):
    def setUp(self):
        self.key = key_for_image(bytes(32), bytes(range(32)))
        self.source = fixture()
        traced = IndexSource(io.BytesIO(self.source))
        with zipfile.ZipFile(traced) as archive:
            prepare(archive)
        self.index = encode_index(traced.ranges, len(self.source))

    def layer(self, raw, number):
        target = io.BytesIO()
        desc = write_layer(io.BytesIO(raw), target, self.key, number, len(raw))
        self.assertEqual(desc.size, layer_size(len(raw)))
        return desc, target.getvalue()

    def test_roundtrip_index_and_restore_retries_without_hashing_partial_bytes(self):
        part = 128
        layers = [self.layer(self.source[start:start + part], i)
                  for i, start in enumerate(range(0, len(self.source), part))]
        idx, data = self.layer(self.index, INDEX_LAYER)
        restored_index = io.BytesIO()
        read_layer(io.BytesIO(data), restored_index, idx, self.key, INDEX_LAYER, len(self.index))
        index = decode_index(restored_index.read(), len(self.source))
        blobs = dict(layers)
        requests = []

        def fetch(descriptor):
            requests.append(descriptor)
            raw = blobs[descriptor]
            return io.BytesIO(raw[:600] if len(requests) == 1 else raw)

        expected = hashlib.sha256(self.source).hexdigest()
        with tempfile.TemporaryDirectory() as work:
            dest = Path(work) / "engine"
            with StreamZip(fetch, [d for d, _ in layers], self.key, len(self.source), index,
                           work, part=part) as reader, zipfile.ZipFile(reader) as archive:
                plan = prepare(archive)
                self.assertEqual(requests, [])  # All planner reads came from the index.
                restore(archive, plan, dest, lambda: reader.finish(expected), reserve_bytes=0, buffers=0)
            self.assertTrue((dest / "Engine/Binaries/Linux/Tool").is_file())
            self.assertFalse((dest / "Templates/Unused").exists())
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(requests[1:], [desc for desc, _ in layers])

    def test_fails_closed_on_tag_digest_and_index_tampering(self):
        raw = b"streaming" * 2048
        desc, data = self.layer(raw, 0)
        with self.assertRaises(InvalidTag):
            read_layer(io.BytesIO(data), io.BytesIO(), desc, bytes(32), 0, len(raw))
        with self.assertRaisesRegex(ValueError, "digest"):
            read_layer(io.BytesIO(data), io.BytesIO(), Descriptor("sha256:" + "0" * 64, desc.size),
                       self.key, 0, len(raw))
        bad = data[:516] + bytes([data[516] ^ 1]) + data[517:]
        with self.assertRaises(InvalidTag):
            read_layer(io.BytesIO(bad), io.BytesIO(), desc, self.key, 0, len(raw))
        with self.assertRaisesRegex(ValueError, "index"):
            decode_index(self.index + b"bad", len(self.source))

    def test_pinned_manifest_roundtrip_and_config_tampering(self):
        archive = self.source
        master = bytes(32)
        blobs = {}
        def store(descriptor, source):
            data = source.read()
            self.assertEqual(len(data), descriptor.size)
            self.assertEqual("sha256:" + hashlib.sha256(data).hexdigest(), descriptor.digest)
            blobs[descriptor] = data
        requests = []
        def fetch(descriptor):
            requests.append(descriptor)
            return io.BytesIO(blobs[descriptor])
        with tempfile.TemporaryDirectory() as work:
            manifest, expected = produce_image(io.BytesIO(archive), master, bytes(range(32)), work,
                                               store, part=256)
            pin = "sha256:" + hashlib.sha256(manifest).hexdigest()
            with self.assertRaisesRegex(ValueError, "manifest digest"):
                verified_stream(manifest + b" ", pin, master, fetch, work)
            self.assertEqual(requests, [])
            with verified_stream(manifest, pin, master, fetch, work) as reader:
                self.assertEqual(len(requests), 2)  # config, authenticated index
                with zipfile.ZipFile(reader) as z:
                    plan = prepare(z)
                    self.assertEqual(len(requests), 2)
                    dest = Path(work) / "complete"
                    restore(z, plan, dest, lambda: reader.finish(expected), reserve_bytes=0, buffers=0)
                self.assertEqual(len(requests), len(blobs))
            config = requests[0]
            blobs[config] = b"x" + blobs[config][1:]
            with self.assertRaisesRegex(ValueError, "config digest"):
                verified_stream(manifest, pin, master, fetch, work)

    def test_rejects_index_that_disagrees_with_authenticated_archive(self):
        desc, blob = self.layer(self.source, 0)
        altered = {(0, 1): b"Q"}
        with tempfile.TemporaryDirectory() as work, StreamZip(
                lambda _: io.BytesIO(blob), [desc], self.key, len(self.source), altered, work) as reader:
            with self.assertRaisesRegex(ValueError, "index contradicts"):
                reader.finish(hashlib.sha256(self.source).hexdigest())

    def test_final_zip_digest_is_mandatory(self):
        desc, blob = self.layer(self.source, 0)
        with tempfile.TemporaryDirectory() as work:
            dest = Path(work) / "engine"
            with StreamZip(lambda _: io.BytesIO(blob), [desc], self.key, len(self.source),
                           decode_index(self.index, len(self.source)), work) as reader:
                with zipfile.ZipFile(reader) as archive:
                    plan = prepare(archive)
                    with self.assertRaisesRegex(ValueError, "SHA-256"):
                        restore(archive, plan, dest, lambda: reader.finish("0" * 64),
                                reserve_bytes=0, buffers=0)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
