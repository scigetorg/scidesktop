"""jupyterlab-niivue opens NIfTI files from the home in NiiVue, under the
nested URL JupyterHub serves the session at."""
from harness.viewer import ViewerChecks


class TestJupyterlabNiivue(ViewerChecks):
    component, extension = "jupyterlab-niivue", "@niivue/jupyter"
