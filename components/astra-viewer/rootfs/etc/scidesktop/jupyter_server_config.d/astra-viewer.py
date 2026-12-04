# ASTRA provenance viewer's part of the notebook server's configuration:
# loads `neurodesk_astra_view.serverext` from /opt/astra-viewer/pkg to serve
# `/neurodesk-astra-view/graph` and `/neurodesk-astra-view/asset/(esm|css)`
# behind Jupyter's authentication.
import sys

_pkg = "/opt/astra-viewer/pkg"
if _pkg not in sys.path:
    sys.path.append(_pkg)

c.ServerApp.jpserver_extensions.update({"neurodesk_astra_view.serverext": True})  # noqa: F821
