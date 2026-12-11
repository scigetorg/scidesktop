# launcher-links' part of the notebook server's configuration: serves
# operator-configured external launcher tiles (via /etc/scidesktop/launcher-links.d/
# drop-ins or SCIDESKTOP_LAUNCHER_LINKS) behind the notebook server's login.
# The JupyterLab extension is linked under /usr/local/share/jupyter/labextensions.
import sys

_lib = "/opt/launcher-links/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

c.ServerApp.jpserver_extensions.update({"scidesktop_launcher_links": True})  # noqa: F821
