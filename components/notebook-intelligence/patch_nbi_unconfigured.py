#!/usr/bin/env python3
"""Keep Notebook Intelligence quietly idle until a user configures a provider.

In notebook-intelligence 6.3.0:
1. ``NBIConfig.chat_model`` and ``NBIConfig.inline_completion_model`` default
   to GitHub Copilot (``github-copilot`` / ``gpt-4.1`` and ``gpt-4o-copilot``)
   when neither env nor user config sets a model. On a fresh workspace with no
   configured provider, this marks ``using_github_copilot_service=True``,
   runs GitHub Copilot credential checks and status-updater hooks on startup,
   shows a "not logged in to GitHub Copilot" status indicator, and prompts for
   Copilot login instead of staying neutrally idle. Changing the fallback
   defaults to ``{"provider": "none", "model": "none"}`` leaves chat and inline
   completions quietly idle while preserving full opt-in configuration (for
   GitHub Copilot, OpenAI-compatible, LiteLLM, Ollama, Claude Code, or ACP) in
   ``~/.jupyter/nbi/config.json`` or via ``NBI_*`` operator env overrides.
   Note: because the unconfigured fallback is ``{"provider": "none", "model": "none"}``,
   operators using ``NBI_CHAT_MODEL_*`` or ``NBI_INLINE_COMPLETION_MODEL_*`` env
   overrides must set both provider and model ID together.
2. ``OllamaLLMProvider.update_chat_model_list()`` is invoked during every
   initial ``GET /notebook-intelligence/capabilities`` call and logs a
   ``WARNING`` whenever no local Ollama daemon is listening on port 11434.
   Demoting ``ConnectionError`` (unreachable local daemon) to ``DEBUG`` keeps
   startup logs clean while preserving model discovery whenever Ollama is
   running and keeping warnings for non-connection errors.

Upstream tracking:
- Default ``github-copilot`` fallback context:
  https://github.com/plmbr/notebook-intelligence/issues/489 and
  https://github.com/plmbr/notebook-intelligence/pull/490 (no dedicated upstream
  issue filed yet for defaulting unconfigured workspaces to ``none``).
- Ollama startup enumeration context:
  https://github.com/plmbr/notebook-intelligence/issues/427 and
  https://github.com/plmbr/notebook-intelligence/pull/428 (no dedicated upstream
  issue filed yet for demoting unreachable default Ollama probes to ``DEBUG``).
Removal conditions:
- Remove the idle-default hunk once Notebook Intelligence defaults to
  unconfigured/``none`` or supports clean non-patched system defaults without
  colliding with ``jupyter-env``'s ``/opt/conda``.
- Remove the Ollama hunk once Notebook Intelligence logs unreachable default
  Ollama probes at ``DEBUG``.
"""

from pathlib import Path
import sys

CONFIG_MARKER = "scidesktop-nbi-idle-defaults"
OLLAMA_MARKER = "scidesktop-nbi-quiet-ollama-probe"

CHAT_MODEL_BEFORE = (
    "    @property\n"
    "    def chat_model(self):\n"
    "        raw = self.get('chat_model', {'provider': 'github-copilot', 'model': 'gpt-4.1'})\n"
)

CHAT_MODEL_AFTER = (
    "    @property\n"
    "    def chat_model(self):\n"
    f"        # {CONFIG_MARKER}: modified by scidesktop (patch_nbi_unconfigured.py, 2026-12-29)\n"
    "        raw = self.get('chat_model', {'provider': 'none', 'model': 'none'})\n"
)

INLINE_MODEL_BEFORE = (
    "    @property\n"
    "    def inline_completion_model(self):\n"
    "        raw = self.get('inline_completion_model', {'provider': 'github-copilot', 'model': 'gpt-4o-copilot'})\n"
)

INLINE_MODEL_AFTER = (
    "    @property\n"
    "    def inline_completion_model(self):\n"
    f"        # {CONFIG_MARKER}: modified by scidesktop (patch_nbi_unconfigured.py, 2026-12-29)\n"
    "        raw = self.get('inline_completion_model', {'provider': 'none', 'model': 'none'})\n"
)

OLLAMA_WARN_BEFORE = (
    "        except Exception as e:\n"
    '            log.warning(f"Failed to update supported Ollama models: {e}")\n'
)

OLLAMA_WARN_AFTER = (
    "        except Exception as e:\n"
    f"            # {OLLAMA_MARKER}: modified by scidesktop (patch_nbi_unconfigured.py, 2026-12-29)\n"
    "            if isinstance(e, ConnectionError):\n"
    '                log.debug(f"Ollama host unreachable while listing models: {e}")\n'
    "            else:\n"
    '                log.warning(f"Failed to update supported Ollama models: {e}")\n'
)


def patch_nbi_unconfigured(package_dir: Path) -> bool:
    package_dir = Path(package_dir)
    config_path = package_dir / "config.py"
    ollama_path = package_dir / "llm_providers" / "ollama_llm_provider.py"

    config_seams = (
        ("chat_model default", CHAT_MODEL_BEFORE, CHAT_MODEL_AFTER),
        ("inline_completion_model default", INLINE_MODEL_BEFORE, INLINE_MODEL_AFTER),
    )
    ollama_seams = (
        ("ollama unreachable warning", OLLAMA_WARN_BEFORE, OLLAMA_WARN_AFTER),
    )

    # Validate both files before writing either so failures stay atomic.
    pending: list[tuple[Path, str]] = []
    for path, marker, seams in (
        (config_path, CONFIG_MARKER, config_seams),
        (ollama_path, OLLAMA_MARKER, ollama_seams),
    ):
        source = path.read_text(encoding="utf-8")
        if marker in source and all(before not in source for _, before, _ in seams):
            continue
        if marker in source:
            raise ValueError(f"partial {marker} patch detected in {path}")
        patched = source
        for name, before, after in seams:
            if patched.count(before) != 1:
                raise ValueError(
                    f"{name} anchor did not match exactly once in {path}; "
                    "reassess patch_nbi_unconfigured.py"
                )
            patched = patched.replace(before, after, 1)
        compile(patched, str(path), "exec")
        pending.append((path, patched))

    for path, patched in pending:
        path.write_text(patched, encoding="utf-8")
    return bool(pending)


if __name__ == "__main__":
    patch_nbi_unconfigured(Path(sys.argv[1]))
