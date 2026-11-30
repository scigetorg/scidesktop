"""The checks of an image that copies a VS Code extensions component
(components/vscode-*/tests/), in vscode_session: a session on a fresh home with
no network. The extensions are there for it without a download and without a
copy in the home, and the VS Code tile starts code-server on the folder that
holds them.

    class TestVscodeNiivue(VSCodeExtensionChecks):
        component = "vscode-niivue"

The extension files are checked by test/vscode-extensions-check.py, which the
component's build runs too.

NOT TESTED: VS CODE LISTING AND STARTING THE EXTENSIONS IN A BROWSER.
code-server lists only a user's own extensions on the command line
(--list-extensions), not those of its system folder, and an extension runs
only when a browser connects. The files code-server reads are checked here.
"""
from pathlib import Path

import pytest
from harness.probes import http

EXTENSIONS_CHECK = Path(__file__).resolve().parent.parent / "vscode-extensions-check.py"


class VSCodeExtensionChecks:
    component = None    # the component, as its manifest entry is named

    def test_extensions_are_installed_for_every_user(self, vscode_session):
        """Each extension of the component's manifest entry, at its version,
        readable and not writable, accepting this code-server's VS Code."""
        run = vscode_session.exec("/opt/conda/bin/python", "-", self.component, input=EXTENSIONS_CHECK.read_text())
        assert run.returncode == 0, run.stdout + run.stderr

    @pytest.mark.ports("vscode-extensions-smoke.sh", "the VS Code tile opens the editor",
                       "code-server runs on the system extensions folder", "no extension is copied into the home")
    def test_tile_runs_code_server_on_the_system_extensions(self, vscode_session):
        code, body = http(vscode_session, "/vscode/", "-L", timeout=90)
        assert code == "200", f"HTTP {code}: {body[-500:]}"
        command = vscode_session.sh('pgrep -u jovyan -af "^/opt/code-server/lib/node /opt/code-server"',
                                    login=False).stdout
        assert "--builtin-extensions-dir /usr/local/share/code-server/extensions" in command, command
        copied = vscode_session.sh('ls "${HOME}/.local/share/code-server/extensions" 2>/dev/null'
                                   ' | grep -v "^extensions.json$"', login=False).stdout
        assert not copied.strip(), f"extensions in the home: {copied}"
