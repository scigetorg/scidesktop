"""vscode-coding-agents installs the Claude Code and Codex VS Code extensions for
every user in code-server's system extensions folder."""
from harness.vscode import VSCodeExtensionChecks


class TestVscodeCodingAgents(VSCodeExtensionChecks):
    component = "vscode-coding-agents"
