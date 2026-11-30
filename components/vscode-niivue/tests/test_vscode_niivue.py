"""vscode-niivue installs the NiiVue VS Code extension for every user in
code-server's system extensions folder."""
from harness.vscode import VSCodeExtensionChecks


class TestVscodeNiivue(VSCodeExtensionChecks):
    component = "vscode-niivue"
