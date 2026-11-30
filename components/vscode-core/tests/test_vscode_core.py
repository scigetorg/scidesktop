"""vscode-core installs its VS Code extensions for every user in code-server's
system extensions folder."""
from harness.vscode import VSCodeExtensionChecks


class TestVscodeCore(VSCodeExtensionChecks):
    component = "vscode-core"
