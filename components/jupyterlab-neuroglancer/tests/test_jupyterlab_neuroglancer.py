"""jupyterlab-neuroglancer serves Neuroglancer at <session URL>/neuroglancer/
behind the notebook server's login, and OME-Zarr stores in the home come back
unchanged from /files/."""
from harness.viewer import ViewerChecks


class TestJupyterlabNeuroglancer(ViewerChecks):
    component, extension = "jupyterlab-neuroglancer", "jupyterlab-neuroglancer"
