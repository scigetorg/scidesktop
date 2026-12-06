# jupyterlab-myst's part of the notebook server's configuration: its server
# extension installs MySTNotebookNotary so Markdown cells with inline MyST
# expressions participate in Jupyter's notebook trust model. The federated
# JupyterLab extension itself is linked under
# /usr/local/share/jupyter/labextensions/jupyterlab-myst.
import sys

_lib = "/opt/jupyterlab-myst/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

c.ServerApp.jpserver_extensions.update({"jupyterlab_myst": True})  # noqa: F821
