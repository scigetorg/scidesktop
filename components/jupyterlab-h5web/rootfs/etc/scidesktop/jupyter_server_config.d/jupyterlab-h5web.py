# The HDF5 viewer's part of the notebook server's configuration: its server
# extension, which reads the file a user opens and sends the part on screen.
# The JupyterLab extension itself is found under
# /usr/local/share/jupyter/labextensions.
import sys

# The extension is imported from the component's folder without a PYTHONPATH
# that kernels would inherit, after /opt/conda, whose packages win.
_lib = "/opt/jupyterlab-h5web/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

c.ServerApp.jpserver_extensions.update({"jupyterlab_h5web": True})  # noqa: F821
