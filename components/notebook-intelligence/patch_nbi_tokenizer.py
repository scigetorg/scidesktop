#!/usr/bin/env python3
"""Defer Notebook Intelligence's tiktoken warmup until first chat request.

In notebook-intelligence 6.3.0, NotebookIntelligenceExtension.initialize_settings()
unconditionally calls warm_tokenizer_encoding(), which spawns the
`nbi-tokenizer-warmup` daemon thread at server start. That thread fetches and
loads tiktoken's ~200k-token gpt-4o BPE table into ~69 MiB of permanent
anonymous RAM in every Jupyter session even when Notebook Intelligence is never
opened, and makes an outbound download attempt on every boot.

`chat_history_budget._get_encoding()` already calls `warm_tokenizer_encoding()`
lazily on first chat budgeting call (falling back cleanly to UTF-8 size
estimation while loading). Removing the eager startup call avoids both the idle
memory cost and startup network traffic while preserving lazy warmup on use.

Remove this patch once upstream plmbr/notebook-intelligence stops warming the
tokenizer eagerly during extension initialization.
"""

from pathlib import Path
import sys

MARKER = "scidesktop-nbi-lazy-tokenizer"

BEFORE = (
    "\n    def initialize_settings(self):\n"
    "        warm_tokenizer_encoding()\n"
)

AFTER = (
    "\n    def initialize_settings(self):\n"
    f"        # {MARKER}: modified by scidesktop (patch_nbi_tokenizer.py, 2026-12-26)\n"
    "        # Defer tiktoken warmup until chat_history_budget._get_encoding() is\n"
    "        # first called so idle sessions avoid ~69 MiB RAM and boot network I/O.\n"
    "        pass\n"
)


def patch_extension(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    if source.count(AFTER) == 1 and BEFORE not in source:
        return False
    if source.count(BEFORE) != 1 or MARKER in source:
        raise ValueError(
            "NotebookIntelligenceExtension.initialize_settings anchor changed; "
            "reassess the lazy-tokenizer patch"
        )
    patched = source.replace(BEFORE, AFTER, 1)
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8")
    return True


if __name__ == "__main__":
    patch_extension(Path(sys.argv[1]))
