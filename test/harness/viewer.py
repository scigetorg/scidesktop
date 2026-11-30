"""The checks of an image that copies a JupyterLab viewer component
(components/jupyterlab-<viewer>/tests/), in viewer_session: a session under a
nested URL with JupyterHub's Content-Security-Policy, as JupyterHub serves it.

    class TestJupyterlabNiivue(ViewerChecks):
        component, extension = "jupyterlab-niivue", "@niivue/jupyter"

What JupyterLab needs to open a file in the viewer is checked by
test/viewer-check.py, which the component's build runs too.

NOT TESTED: THE VIEWER DRAWING THE IMAGE. THAT NEEDS A BROWSER WITH WEBGL,
WHICH THIS TEST DOES NOT HAVE. What JupyterLab needs to open a file in the
viewer is checked here.
"""
import re
from pathlib import Path

import pytest
from harness.session import TOKEN

VIEWER_CHECK = Path(__file__).resolve().parent.parent / "viewer-check.py"


class ViewerChecks:
    component = None    # the component, as viewer-check.py names it
    extension = None    # the JupyterLab extension it ships

    @pytest.mark.ports("viewer-smoke.sh", "JupyterLab lists the viewer's extension as enabled")
    def test_extension_is_enabled(self, viewer_session):
        """Under the system labextensions folder, as `jupyter labextension list` shows it."""
        run = viewer_session.sh("jupyter labextension list 2>&1")
        lines = run.stdout.splitlines()
        start = next((i for i, line in enumerate(lines) if line.startswith("/usr/local/share/jupyter/labextensions")),
                     None)
        assert start is not None, run.stdout
        listed = [line for line in lines[start:start + 41] if line.split()[:1] == [self.extension]]
        assert any(re.search("enabled.*OK", line) for line in listed), run.stdout

    def test_viewer_checks(self, viewer_session):
        """The extension is offered and served, the viewer's own files are
        served behind the login, and a NIfTI file saved in the home comes back
        unchanged from the address the viewer downloads it from."""
        run = viewer_session.exec("/opt/conda/bin/python", "-", f"http://127.0.0.1:8888{viewer_session.base_url}",
                                  TOKEN, self.component, user=None, input=VIEWER_CHECK.read_text())
        assert run.returncode == 0, run.stdout + run.stderr
