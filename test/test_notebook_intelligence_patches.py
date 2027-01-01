#!/usr/bin/env python3
"""Checkout unit tests for Notebook Intelligence build-time patches."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
NBI_DIR = ROOT / "components" / "notebook-intelligence"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


patcher = _load("patch_nbi_unconfigured", NBI_DIR / "patch_nbi_unconfigured.py")

UPSTREAM_CONFIG = """\
class NBIConfig(dict):
    @property
    def chat_model(self):
        raw = self.get('chat_model', {'provider': 'github-copilot', 'model': 'gpt-4.1'})
        return raw

    @property
    def inline_completion_model(self):
        raw = self.get('inline_completion_model', {'provider': 'github-copilot', 'model': 'gpt-4o-copilot'})
        return raw
"""

UPSTREAM_OLLAMA = """\
import logging

log = logging.getLogger(__name__)

class OllamaLLMProvider:
    def update_chat_model_list(self, error):
        try:
            raise error
        except Exception as e:
            log.warning(f"Failed to update supported Ollama models: {e}")
"""


class PatchNbiUnconfiguredTest(unittest.TestCase):
    def _seed(self, root: Path) -> Path:
        (root / "llm_providers").mkdir(parents=True)
        (root / "config.py").write_text(UPSTREAM_CONFIG, encoding="utf-8")
        (root / "llm_providers" / "ollama_llm_provider.py").write_text(
            UPSTREAM_OLLAMA, encoding="utf-8"
        )
        return root

    def test_idle_defaults_respect_explicit_models_after_reapplying_patch(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = self._seed(Path(td))
            patcher.patch_nbi_unconfigured(pkg)
            patched = {p: p.read_bytes() for p in pkg.rglob("*.py")}
            patcher.patch_nbi_unconfigured(pkg)
            self.assertEqual({p: p.read_bytes() for p in pkg.rglob("*.py")}, patched)

            config = _load("config", pkg / "config.py").NBIConfig
            idle = {"provider": "none", "model": "none"}
            chosen = {"provider": "ollama", "model": "local"}
            chat = config(chat_model=chosen)
            self.assertEqual(chat.chat_model, chosen)
            self.assertEqual(chat.inline_completion_model, idle)
            inline = config(inline_completion_model=chosen)
            self.assertEqual(inline.chat_model, idle)
            self.assertEqual(inline.inline_completion_model, chosen)

    def test_ollama_only_demotes_connection_failures(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = self._seed(Path(td))
            patcher.patch_nbi_unconfigured(pkg)
            module = _load("ollama", pkg / "llm_providers" / "ollama_llm_provider.py")
            provider = module.OllamaLLMProvider()
            with self.assertLogs(module.log, level="DEBUG") as messages:
                provider.update_chat_model_list(ConnectionRefusedError("offline"))
                provider.update_chat_model_list(ValueError("invalid response"))
            self.assertEqual([r.levelname for r in messages.records], ["DEBUG", "WARNING"])
            self.assertIn("offline", messages.output[0])
            self.assertIn("invalid response", messages.output[1])

    def test_fails_atomically_on_anchor_drift(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = self._seed(Path(td))
            (pkg / "llm_providers" / "ollama_llm_provider.py").write_text(
                "# upstream changed\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                patcher.patch_nbi_unconfigured(pkg)
            # config.py must remain untouched when ollama_llm_provider.py fails validation.
            self.assertEqual(
                (pkg / "config.py").read_text(encoding="utf-8"), UPSTREAM_CONFIG
            )


if __name__ == "__main__":
    unittest.main()
