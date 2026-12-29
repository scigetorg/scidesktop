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
class NBIConfig:
    @property
    def chat_model(self):
        raw = self.get('chat_model', {'provider': 'github-copilot', 'model': 'gpt-4.1'})
        return apply_string_overrides(
            raw, self._string_overrides, CHAT_MODEL_OVERRIDES
        )

    @property
    def inline_completion_model(self):
        raw = self.get('inline_completion_model', {'provider': 'github-copilot', 'model': 'gpt-4o-copilot'})
        return apply_string_overrides(
            raw, self._string_overrides, INLINE_COMPLETION_MODEL_OVERRIDES
        )
"""

UPSTREAM_OLLAMA = """\
class OllamaLLMProvider:
    def update_chat_model_list(self):
        try:
            pass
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

    def test_patches_defaults_and_ollama_probe_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            pkg = self._seed(Path(td))
            self.assertTrue(patcher.patch_nbi_unconfigured(pkg))
            self.assertFalse(patcher.patch_nbi_unconfigured(pkg))

            cfg = (pkg / "config.py").read_text(encoding="utf-8")
            self.assertIn("{'provider': 'none', 'model': 'none'}", cfg)
            self.assertNotIn("github-copilot", cfg)
            self.assertIn(patcher.CONFIG_MARKER, cfg)

            ollama = (pkg / "llm_providers" / "ollama_llm_provider.py").read_text(encoding="utf-8")
            self.assertIn("isinstance(e, ConnectionError)", ollama)
            self.assertIn("log.debug(", ollama)
            self.assertIn("log.warning(", ollama)
            self.assertIn(patcher.OLLAMA_MARKER, ollama)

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

    def test_dockerfile_ships_gpl_license_notice_for_patch(self):
        dockerfile = (NBI_DIR / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("patch_nbi_unconfigured.py", dockerfile)
        self.assertIn("/out/opt/notebook-intelligence/licenses/patch_nbi_unconfigured.py", dockerfile)


if __name__ == "__main__":
    unittest.main()
