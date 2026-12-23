"""Tornado handlers for serving the standalone Neuroglancer client."""

import asyncio
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from jupyter_core.paths import is_hidden
from jupyter_core.utils import ensure_async
from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import JupyterHandler
from jupyter_server.utils import url_path_join
from tornado.web import HTTPError, StaticFileHandler, authenticated

HERE = os.path.dirname(__file__)
STATIC_DIR = os.path.join(HERE, "static", "neuroglancer")


def _allow_same_origin_framing(csp: str) -> str:
    """Allow same-origin JupyterLab framing while preserving other CSP policies/directives.

    JupyterHub sets `Content-Security-Policy: frame-ancestors 'none'` across
    the single-user server by default. Packaged viewer pages rendered inside a
    JupyterLab iframe need `frame-ancestors 'self'` without relaxing CSP for
    the rest of the server or dropping unrelated comma-separated policies.
    """
    policies = []
    any_replaced = False
    for raw_policy in csp.split(","):
        directives = []
        replaced = False
        for raw in raw_policy.split(";"):
            directive = raw.strip()
            if not directive:
                continue
            name = directive.split(None, 1)[0].lower()
            if name == "frame-ancestors":
                if not replaced:
                    directives.append("frame-ancestors 'self'")
                    replaced = True
                    any_replaced = True
            else:
                directives.append(directive)
        if directives:
            policies.append("; ".join(directives))
    if not any_replaced:
        if policies:
            policies[0] = f"{policies[0]}; frame-ancestors 'self'"
        else:
            policies.append("frame-ancestors 'self'")
    return ", ".join(policies)


class NeuroglancerRedirectHandler(JupyterHandler):
    """Redirect /neuroglancer to /neuroglancer/ so relative asset URLs resolve."""

    @property
    def content_security_policy(self):
        return _allow_same_origin_framing(super().content_security_policy)

    @authenticated
    @authorized(action="read", resource="contents")
    def get(self):
        target = url_path_join(self.base_url, "neuroglancer/")
        if self.request.query:
            target = f"{target}?{self.request.query}"
        self.redirect(target)


class NeuroglancerStaticHandler(JupyterHandler, StaticFileHandler):
    """Authenticated, packaged Neuroglancer client assets, never user workspace files."""

    @property
    def content_security_policy(self):
        return _allow_same_origin_framing(super().content_security_policy)

    def check_xsrf_cookie(self):
        # Module scripts, Web Workers and WASM fetches use CORS/same-origin mode
        # without an X-XSRFToken header; HubOAuth otherwise rejects their
        # session cookies. Fetch Metadata is browser-controlled, and
        # authentication still runs on every request.
        if (
            self.request.method in {"GET", "HEAD"}
            and self.request.headers.get("Sec-Fetch-Site") == "same-origin"
        ):
            return
        return super().check_xsrf_cookie()

    def get_content_type(self):
        if self.absolute_path:
            if self.absolute_path.endswith(".wasm"):
                return "application/wasm"
            if self.absolute_path.endswith(".js"):
                return "application/javascript"
            if self.absolute_path.endswith(".css"):
                return "text/css"
        return super().get_content_type()

    @authenticated
    @authorized(action="read", resource="contents")
    async def get(self, path, include_body=True):
        await super().get(path, include_body)

    @authenticated
    @authorized(action="read", resource="contents")
    async def head(self, path):
        await self.get(path, include_body=False)


class TiffHandler(JupyterHandler):
    """A TIFF file of the user's as an OME-Zarr folder, decoded tile by tile:
    neuroglancer-tiff/<path>/-/<file in the folder>."""

    # At most this many tiles are decoded at once, whatever is asked for.
    pool = ThreadPoolExecutor(4, thread_name_prefix="tiff")

    def check_xsrf_cookie(self):
        """Not needed to read a file, as for /files/."""

    @authenticated
    @authorized(action="read", resource="contents")
    async def get(self, path, key):
        from . import tiff  # a second to import, so not when the server starts

        contents = self.contents_manager
        if not await ensure_async(contents.file_exists(path)):
            raise HTTPError(404)
        # Unlike /files/, links out of the served folder are not followed.
        root = os.path.realpath(contents.root_dir)
        file = os.path.realpath(contents._get_os_path(path))
        if os.path.commonpath([root, file]) != root or not os.path.isfile(file):
            self.refuse(403, "It is a link to a file outside the folder JupyterLab shows.")
            return
        if not contents.allow_hidden and is_hidden(file, root):
            raise HTTPError(404)
        try:
            body = await asyncio.get_running_loop().run_in_executor(self.pool, tiff.respond, file, key)
        except tiff.Unreadable as error:
            self.log.warning("Cannot show %s: %s", path, error)
            self.refuse(422, str(error))
            return
        if body is None:
            raise HTTPError(404)
        self.set_header("Content-Type", "application/json" if key.endswith("json") else "application/octet-stream")
        self.finish(body)

    def refuse(self, status, message):
        self.set_status(status)
        self.set_header("Content-Type", "application/json")
        self.finish(json.dumps({"message": message}))


def setup_handlers(web_app):
    """Register /neuroglancer/ (the client) and /neuroglancer-tiff/ (TIFF files)."""
    base_url = web_app.settings.get("base_url", "/")
    base_route = re.escape(url_path_join(base_url, "neuroglancer"))
    web_app.add_handlers(
        r".*",
        [
            (base_route + r"$", NeuroglancerRedirectHandler),
            (
                base_route + r"/(.*)",
                NeuroglancerStaticHandler,
                {"path": STATIC_DIR, "default_filename": "index.html"},
            ),
            (base_route + r"-tiff/(.+)/-/(zarr\.json|\d{1,3}/(?:zarr\.json|c(?:/\d{1,18})+))", TiffHandler),
        ],
    )
