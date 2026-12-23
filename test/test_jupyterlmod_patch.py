#!/usr/bin/env python3
"""Checkout unit tests for components/jupyter-env/patches/jupyterlmod_single_server_proxy.py.

test/browser-check.mjs checks the real extension in a built image.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
PATCHER_PATH = ROOT / "components/jupyter-env/patches/jupyterlmod_single_server_proxy.py"

spec = importlib.util.spec_from_file_location("jupyterlmod_single_server_proxy", PATCHER_PATH)
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

# The end of jupyterlmod's setup_proxy_commands, with its minified names.
UPSTREAM = "function setup(e,p,i,t,n){return p.default.activate(e,i,t),n}"

DRIVER = """
const run = (native) => {
  let activated = 0;
  const id = "@jupyterhub/jupyter-server-proxy:add-launcher-entries";
  const app = { hasPlugin: (x) => native && x === id };
  const map = setup(app, { default: { id, activate: () => { activated += 1; } } }, {}, {}, "map");
  return [activated, map];
};
console.log(JSON.stringify([run(true), run(false)]));
"""


class JupyterlmodPatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name)
        self.extension = self.prefix / patcher.EXTENSION
        self.static = self.extension / "static"
        self.static.mkdir(parents=True)

        chunk_sha = hashlib.sha256(UPSTREAM.encode()).hexdigest()
        entry = json.dumps({"path": chunk_sha[:20], "v": chunk_sha[:20]})
        entry_sha = hashlib.sha256(entry.encode()).hexdigest()
        self.chunk = self.static / f"980.{chunk_sha[:20]}.js"
        self.entry = self.static / f"remoteEntry.{entry_sha[:20]}.js"
        self.chunk.write_text(UPSTREAM, encoding="utf-8")
        self.entry.write_text(entry, encoding="utf-8")
        self.package = self.extension / "package.json"
        self.package.write_text(
            json.dumps({"jupyterlab": {"_build": {"load": f"static/{self.entry.name}"}}}),
            encoding="utf-8",
        )
        for name, value in (("CHUNK_SHA256", chunk_sha), ("ENTRY_SHA256", entry_sha)):
            patched = patch.object(patcher, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def run_main(self):
        with patch("sys.argv", ["patch", str(self.prefix)]):
            return patcher.main()

    def files(self):
        return {p.name: p.read_bytes() for p in self.extension.rglob("*") if p.is_file()}

    def loaded_chunk(self):
        """The chunk a browser reaches from package.json, and the URLs on the way."""
        load = json.loads(self.package.read_text(encoding="utf-8"))["jupyterlab"]["_build"]["load"]
        entry = json.loads((self.extension / load).read_text(encoding="utf-8"))
        self.assertEqual(entry["path"], entry["v"])
        chunk = self.static / f"980.{entry['path']}.js"
        return chunk.read_text(encoding="utf-8"), {load, chunk.name}

    def activations(self, chunk):
        out = subprocess.run(
            ["node", "-e", chunk + DRIVER], check=True, capture_output=True, text=True,
        )
        return out.stdout.strip()

    def test_bundled_copy_activates_only_without_the_native_plugin(self):
        before, old_urls = self.loaded_chunk()
        self.assertEqual(self.activations(before), '[[1,"map"],[1,"map"]]')
        self.assertEqual(self.run_main(), 0)
        after, new_urls = self.loaded_chunk()
        self.assertEqual(self.activations(after), '[[0,"map"],[1,"map"]]')
        # A browser that cached the old files must not reuse them.
        self.assertFalse(old_urls & new_urls)
        self.assertEqual(len(self.files()), 3)

    def test_changed_files_fail_and_are_left_alone(self):
        for path in (self.chunk, self.entry, self.package):
            with self.subTest(path.name):
                original = path.read_bytes()
                path.write_bytes(b"{}")
                before = self.files()
                self.assertEqual(self.run_main(), 1)
                self.assertEqual(self.files(), before)
                path.write_bytes(original)

    def test_missing_file_fails(self):
        self.entry.unlink()
        before = self.files()
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
