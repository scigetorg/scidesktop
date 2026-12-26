"""jupyterlab-h5web opens HDF5 and NetCDF-4 files from the home, under the
nested URL JupyterHub serves the session at."""
from harness.envs import run_kernels
from harness.viewer import ViewerChecks


class TestJupyterlabH5web(ViewerChecks):
    component, extension = "jupyterlab-h5web", "jupyterlab-h5web"

    def test_kernels_do_not_see_it(self, viewer_session):
        """The component's packages are on the notebook server's import path only."""
        (out,) = run_kernels(viewer_session, (
            "python3", "from importlib.util import find_spec; print(find_spec('jupyterlab_h5web'), find_spec('h5grove'))"))
        assert out.strip() == "None None"
