"""jupyterlab-geojson opens GeoJSON files from the home on a map, under the
nested URL JupyterHub serves the session at."""
from harness.viewer import ViewerChecks


class TestJupyterlabGeojson(ViewerChecks):
    component, extension = "jupyterlab-geojson", "@jupyterlab/geojson-extension"
