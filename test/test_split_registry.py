#!/usr/bin/env python3
"""Unit tests for .github/scripts/split-registry."""

import hashlib
from importlib.machinery import SourceFileLoader
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github/scripts/split-registry"


def load_module():
    loader = SourceFileLoader("split_registry", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


sr = load_module()


def put_blob(v2: Path, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    path = v2 / "blobs" / "sha256" / digest[:2] / digest / "data"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return digest


def link_digest(repo: Path, kind: str, digest: str) -> Path:
    link = repo / kind / "sha256" / digest / "link"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.write_text(f"sha256:{digest}", encoding="utf-8")
    return link


def make_image(v2: Path, name: str, config_bytes: bytes, layer_digests: list[str]) -> tuple[str, str]:
    repo = v2 / "repositories" / name
    cfg_d = put_blob(v2, config_bytes)
    link_digest(repo, "_layers", cfg_d)
    for d in layer_digests:
        link_digest(repo, "_layers", d)
    manifest = json.dumps({
        "schemaVersion": 2,
        "config": {"digest": f"sha256:{cfg_d}"},
        "layers": [{"digest": f"sha256:{d}"} for d in layer_digests],
    }).encode("utf-8")
    man_d = put_blob(v2, manifest)
    link_digest(repo, "_manifests/revisions", man_d)
    return cfg_d, man_d


class TestSplitRegistry(unittest.TestCase):
    def test_splits_shared_and_unique_blobs_without_reading_layers(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "registry"
            out = Path(tmp) / "out"
            v2 = reg / "docker" / "registry" / "v2"

            shared_layer = put_blob(v2, b"\x1f\x8b\x08\x00shared-layer-binary")
            only_a_layer = put_blob(v2, b"\x1f\x8b\x08\x00only-a-layer-binary")
            only_b_layer = put_blob(v2, b"\x1f\x8b\x08\x00only-b-layer-binary")

            cfg_a, man_a = make_image(v2, "img-a", b'{"architecture":"amd64","id":"a"}', [shared_layer, only_a_layer])
            cfg_b, man_b = make_image(v2, "img-b", b'{"architecture":"amd64","id":"b"}', [shared_layer, only_b_layer])

            layer_blobs = {
                v2 / "blobs" / "sha256" / d[:2] / d / "data"
                for d in (shared_layer, only_a_layer, only_b_layer)
            }
            orig_read_bytes = Path.read_bytes
            read_paths = []

            def tracking_read_bytes(self):
                read_paths.append(self)
                return orig_read_bytes(self)

            with patch.object(Path, "read_bytes", tracking_read_bytes):
                sr.main(str(reg), str(out), ["img-a", "img-b"])

            # Layer blobs must never be read into memory.
            self.assertEqual(set(read_paths) & layer_blobs, set())

            def blob_in(bucket, digest):
                return out / bucket / "docker" / "registry" / "v2" / "blobs" / "sha256" / digest[:2] / digest / "data"

            # Shared layer goes exclusively to common.
            self.assertTrue(blob_in("common", shared_layer).is_file())
            self.assertFalse(blob_in("img-a", shared_layer).exists())
            self.assertFalse(blob_in("img-b", shared_layer).exists())

            # Unique blobs go exclusively to their owning image.
            for d in (only_a_layer, cfg_a, man_a):
                self.assertTrue(blob_in("img-a", d).is_file())
                self.assertFalse(blob_in("common", d).exists())
                self.assertFalse(blob_in("img-b", d).exists())
            for d in (only_b_layer, cfg_b, man_b):
                self.assertTrue(blob_in("img-b", d).is_file())
                self.assertFalse(blob_in("common", d).exists())
                self.assertFalse(blob_in("img-a", d).exists())

    def test_rejects_manifest_naming_unlinked_blob(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "registry"
            out = Path(tmp) / "out"
            v2 = reg / "docker" / "registry" / "v2"

            unlinked = put_blob(v2, b"orphan-layer")
            cfg_d = put_blob(v2, b'{"id":"cfg"}')
            repo = v2 / "repositories" / "img-a"
            link_digest(repo, "_layers", cfg_d)
            man_d = put_blob(v2, json.dumps({
                "config": {"digest": f"sha256:{cfg_d}"},
                "layers": [{"digest": f"sha256:{unlinked}"}],
            }).encode())
            link_digest(repo, "_manifests/revisions", man_d)

            with self.assertRaises(SystemExit) as ctx:
                sr.main(str(reg), str(out), ["img-a"])
            self.assertIn("does not link", str(ctx.exception))

    def test_rejects_malformed_manifest_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "registry"
            out = Path(tmp) / "out"
            v2 = reg / "docker" / "registry" / "v2"

            bad_man = put_blob(v2, b"not-json")
            repo = v2 / "repositories" / "img-a"
            link_digest(repo, "_manifests/revisions", bad_man)

            with self.assertRaises(SystemExit) as ctx:
                sr.main(str(reg), str(out), ["img-a"])
            self.assertIn("not valid JSON", str(ctx.exception))

    def test_rejects_missing_and_symlink_blobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "registry"
            out = Path(tmp) / "out"
            v2 = reg / "docker" / "registry" / "v2"

            layer = put_blob(v2, b"layer-bytes")
            make_image(v2, "img-a", b"{}", [layer])
            blob_path = v2 / "blobs" / "sha256" / layer[:2] / layer / "data"
            blob_path.unlink()
            with self.assertRaises(SystemExit) as ctx:
                sr.main(str(reg), str(out), ["img-a"])
            self.assertIn("missing or not a regular file", str(ctx.exception))

            target = Path(tmp) / "outside"
            target.write_bytes(b"outside")
            blob_path.symlink_to(target)
            with self.assertRaises(SystemExit) as ctx:
                sr.main(str(reg), str(out), ["img-a"])
            self.assertIn("missing or not a regular file", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
