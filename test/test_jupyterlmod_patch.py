#!/usr/bin/env python3
"""Checkout unit tests for components/jupyter-env/patches/jupyterlmod_single_server_proxy.py.

test/browser-check.mjs checks the real extension in a built image.
"""
from __future__ import annotations

import hashlib
import importlib.util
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
        self.chunk = self.prefix / patcher.CHUNK
        self.chunk.parent.mkdir(parents=True)

    def run_main(self):
        with patch("sys.argv", ["patch", str(self.prefix)]):
            return patcher.main()

    def activations(self):
        out = subprocess.run(
            ["node", "-e", self.chunk.read_text(encoding="utf-8") + DRIVER],
            check=True, capture_output=True, text=True,
        )
        return out.stdout.strip()

    def test_bundled_copy_activates_only_without_the_native_plugin(self):
        self.chunk.write_text(UPSTREAM, encoding="utf-8")
        self.assertEqual(self.activations(), '[[1,"map"],[1,"map"]]')
        digest = hashlib.sha256(UPSTREAM.encode()).hexdigest()
        with patch.object(patcher, "UPSTREAM_SHA256", digest):
            self.assertEqual(self.run_main(), 0)
            self.assertEqual(self.activations(), '[[0,"map"],[1,"map"]]')
            once = self.chunk.read_bytes()
            self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.chunk.read_bytes(), once)

    def test_other_release_fails_and_is_left_alone(self):
        self.chunk.write_text(UPSTREAM, encoding="utf-8")
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.chunk.read_text(encoding="utf-8"), UPSTREAM)

    def test_missing_file_fails(self):
        self.assertEqual(self.run_main(), 1)


if __name__ == "__main__":
    unittest.main()
