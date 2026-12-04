# ASTRA provenance viewer's part of the notebook server's configuration:
# loads `neurodesk_astra_view.serverext` from /opt/astra-viewer/lib to serve
# `/neurodesk-astra-view/graph` and `/neurodesk-astra-view/asset/(esm|css)`
# behind Jupyter's authentication.
import sys

_lib = "/opt/astra-viewer/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

c.ServerApp.jpserver_extensions.update({"neurodesk_astra_view.serverext": True})  # noqa: F821
