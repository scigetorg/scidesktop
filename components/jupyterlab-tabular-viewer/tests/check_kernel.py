"""The data kernel's packages load in the notebook server's Python, and polars
and pyarrow are versions the viewer asks for. pip cannot check that: they are in
two folders. The viewer asks for pandas too, below 3, but never imports it; only
pyarrow does, for times with nanoseconds (tests/test_jupyterlab_tabular_viewer.py)."""
import importlib.metadata
import sys

from packaging.requirements import Requirement

sys.path.append("/opt/jupyterlab-tabular-viewer/lib")
import scidesktop_tabular_viewer as viewer  # noqa: E402

viewer.upstream_routes()
wanted = {r.name: r.specifier for r in map(Requirement, importlib.metadata.requires(
    "jupyterlab-tabular-data-viewer-extension")) if r.name in ("polars", "pyarrow")}
assert len(wanted) == 2, wanted
for name, versions in wanted.items():
    found = __import__(name)
    assert found.__file__.startswith(viewer.KERNELS), found.__file__
    assert found.__version__ in versions, f"{name} {found.__version__} is not {versions}"
    print(f"{name} {found.__version__} from {found.__file__}")
