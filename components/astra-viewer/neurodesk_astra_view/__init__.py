"""Public API for the Neurodesktop ASTRA viewer."""

from pathlib import Path
import sys

# Expose the component's delta dependencies only once this package is imported,
# so unrelated /opt/conda Python processes do not inherit them on sys.path.
_DELTA_LIB = Path("/opt/astra-viewer/lib")
if _DELTA_LIB.is_dir() and str(_DELTA_LIB) not in sys.path:
    sys.path.append(str(_DELTA_LIB))

from .graph import build_graph  # noqa: E402

__all__ = ["AstraView", "build_graph"]
__version__ = "0.1.0"


def __getattr__(name):
    if name == "AstraView":
        from .widget import AstraView

        return AstraView
    raise AttributeError(name)
