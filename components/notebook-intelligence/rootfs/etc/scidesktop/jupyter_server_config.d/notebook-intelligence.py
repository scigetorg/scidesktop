# Notebook Intelligence's part of the notebook server's configuration:
# loads the server extension from /opt/notebook-intelligence/lib without
# adding its dependencies to notebook kernels.
import sys

_lib = "/opt/notebook-intelligence/lib"
if _lib not in sys.path:
    sys.path.append(_lib)

c.ServerApp.jpserver_extensions.update({"notebook_intelligence": True})  # noqa: F821

# The welcome tour covers the whole page in a new browser profile. It opens from
# the "Show NBI tour" command only; NBI_TOUR_DISABLED=false brings it back.
c.NotebookIntelligence.tour_disabled = True  # noqa: F821
