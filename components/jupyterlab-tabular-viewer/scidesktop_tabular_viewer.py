"""The tabular viewer's server extension, in place of upstream's.

It adds upstream's addresses to the notebook server and imports upstream's code
at the first request. Upstream imports polars, pyarrow and openpyxl while the
notebook server starts, which every session would pay for, and an import that
fails there would leave no addresses to say why.

polars, pyarrow and pandas come from the image's data kernel. The folder found
belongs to this server's Python version, so a kernel that moves to another
Python makes the viewer unavailable and cannot load a wrong build.
"""
import asyncio
import functools
import json
import sys
from importlib.machinery import PathFinder
from pathlib import Path

import tornado
from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join

KERNELS = ("/opt/datascience-env", "/opt/omop-env")
# pyarrow imports pandas for times with nanoseconds.
KERNEL_PACKAGES = ("polars", "_polars_runtime_32", "pyarrow", "pandas")
ROUTES = {
    "metadata": ("post", "ParquetMetadataHandler"),
    "data": ("post", "ParquetDataHandler"),
    "column-stats": ("post", "ColumnStatsHandler"),
    "unique-values": ("post", "UniqueValuesHandler"),
    "download": ("get", "DownloadHandler"),
}


class KernelPackages:
    """Finds KERNEL_PACKAGES, and nothing else, in the data kernel."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name not in KERNEL_PACKAGES:
            return None
        python = f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"
        return PathFinder.find_spec(name, [str(Path(kernel, python)) for kernel in KERNELS])


def upstream_routes():
    if KernelPackages not in sys.meta_path:
        sys.meta_path.append(KernelPackages)
    from jupyterlab_tabular_data_viewer_extension import routes
    return routes


def handler(method, upstream):
    @tornado.web.authenticated
    @authorized(action="read", resource="contents")
    async def respond(self):
        try:
            answer = getattr(getattr(await asyncio.to_thread(upstream_routes), upstream), method)
        except Exception:
            self.log.error("The tabular viewer cannot load its file readers", exc_info=True)
            self.set_status(503)
            self.finish(json.dumps({"error": "The table viewer is not available in this session"}))
            return
        await answer(self)

    return type(upstream, (APIHandler,), {"auth_resource": "contents", method: respond})


def _jupyter_server_extension_points():
    return [{"module": "scidesktop_tabular_viewer"}]


def _load_jupyter_server_extension(server_app):
    address = functools.partial(url_path_join, server_app.web_app.settings["base_url"],
                                "jupyterlab-tabular-data-viewer-extension")
    server_app.web_app.add_handlers(".*$", [(address(name), handler(*route)) for name, route in ROUTES.items()])
