"""jupyterlab-neuroglancer serves Neuroglancer at <session URL>/neuroglancer/
behind the notebook server's login. OME-Zarr stores in the home come back
unchanged from /files/, and TIFF files come back as OME-Zarr."""
from pathlib import Path

from harness.session import TOKEN
from harness.viewer import ViewerChecks

TIFF_CHECKS = Path(__file__).with_name("tiff_checks.py")


class TestJupyterlabNeuroglancer(ViewerChecks):
    component, extension = "jupyterlab-neuroglancer", "jupyterlab-neuroglancer"

    def test_tiff_reader(self, viewer_session):
        """Tiles equal what tifffile reads, and hostile files are refused."""
        run = viewer_session.exec("/opt/conda/bin/python", "-", input=TIFF_CHECKS.read_text())
        assert run.returncode == 0, run.stdout + run.stderr

    def test_tiff_links(self, viewer_session):
        """A link to a TIFF outside the served folder is followed, as
        JupyterLab's file browser does: people link shared storage into their home."""
        url = f"http://127.0.0.1:8888{viewer_session.base_url}neuroglancer-tiff/link.tif/-/zarr.json"
        run = viewer_session.sh(
            "PYTHONPATH=/opt/jupyterlab-neuroglancer/lib /opt/conda/bin/python -c "
            "'import numpy, tifffile; tifffile.imwrite(\"/tmp/outside.tif\", numpy.zeros((20, 30), \"u1\"))'; "
            f"ln -sf /tmp/outside.tif ~/link.tif; curl -s -H 'Authorization: token {TOKEN}' '{url}'; rm ~/link.tif")
        assert '"shape": [20, 30]' in run.stdout, run.stdout + run.stderr
