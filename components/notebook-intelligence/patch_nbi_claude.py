#!/usr/bin/env python3
"""Gate Notebook Intelligence's Claude startup handshake on Claude Code mode.

In notebook-intelligence 6.3.0, AIServiceManager.initialize() unconditionally
constructs ClaudeCodeChatParticipant, whose ClaudeCodeClient.__init__() calls
connect_in_background() even when Claude Code mode is disabled. That spawns an
idle ~165 MiB `claude` CLI subprocess in every Jupyter Server session.

Matching upstream update_client(), gate that constructor handshake on
`self._host.nbi_config.claude_settings.get('enabled', False)` so disabled
sessions avoid spawning `claude` while enabled sessions keep background warmup
and on-demand connect via update_client() / _ensure_connected().
"""

from pathlib import Path
import sys

MARKER = "scidesktop-nbi-claude-lazy-connect"

BEFORE = (
    "\n        # Connect on a background thread so JupyterLab's startup path isn't\n"
    "        # blocked by the synchronous SDK handshake (#163). Callers that need\n"
    "        # to wait for readiness (e.g. _ensure_connected from a chat request)\n"
    "        # still call connect() directly and get the blocking behavior.\n"
    "        self.connect_in_background()\n"
)

AFTER = (
    f"\n        # {MARKER}: modified by scidesktop (patch_nbi_claude.py, 2026-12-04)\n"
    "        # Only warm up the Claude CLI subprocess when Claude Code mode is enabled;\n"
    "        # update_client() and _ensure_connected() connect on demand otherwise.\n"
    "        if self._host.nbi_config.claude_settings.get('enabled', False):\n"
    "            self.connect_in_background()\n"
)


def patch_claude(path: Path) -> bool:
    source = path.read_text(encoding="utf-8")
    if source.count(AFTER) == 1 and BEFORE not in source:
        return False
    if source.count(BEFORE) != 1 or MARKER in source:
        raise ValueError(
            "ClaudeCodeClient background-connect anchor changed; "
            "reassess the lazy-connect patch"
        )
    patched = source.replace(BEFORE, AFTER, 1)
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8")
    return True


if __name__ == "__main__":
    patch_claude(Path(sys.argv[1]))
