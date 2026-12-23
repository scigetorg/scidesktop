# The tabular viewer's part of the notebook server's configuration: the server
# extension that reads Parquet, .xlsx and SQLite files. The JupyterLab
# extension itself is found under /usr/local/share/jupyter/labextensions.
import sys

# The extension is imported from the component's folder without a PYTHONPATH
# that kernels would inherit.
_lib = "/opt/jupyterlab-tabular-viewer/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

# Not upstream's own server extension, which imports polars and pyarrow while
# the notebook server starts.
c.ServerApp.jpserver_extensions.update({"scidesktop_tabular_viewer": True})  # noqa: F821
