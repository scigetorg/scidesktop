"""jupyterlab-freebrowse serves FreeBrowse at <session URL>/freebrowse/ behind
the notebook server's login, framed by JupyterLab under JupyterHub's
Content-Security-Policy."""
from harness.viewer import ViewerChecks


class TestJupyterlabFreebrowse(ViewerChecks):
    component, extension = "jupyterlab-freebrowse", "jupyterlab-freebrowse"
