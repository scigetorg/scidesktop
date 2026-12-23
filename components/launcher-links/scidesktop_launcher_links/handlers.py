"""Tornado handler for JupyterLab launcher links (drop-ins, webapps, and env)."""

from __future__ import annotations

import asyncio
import json
import re

from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join
from tornado.web import authenticated

from .links import (
    ALLOWED_ICONS,
    DEFAULT_WEBAPPS,
    FLAVOUR_ENV,
    FLAVOUR_WEBAPPS,
    LINKS_DIR,
    LINKS_ENV,
    WEBAPPS_DISABLE_VALUES,
    WEBAPPS_URL_ENV,
    collect_links,
    is_url_reachable,
    resolve_webapps_target,
    warm_webapps_connectivity,
)

__all__ = [
    "ALLOWED_ICONS",
    "DEFAULT_WEBAPPS",
    "FLAVOUR_ENV",
    "FLAVOUR_WEBAPPS",
    "LINKS_DIR",
    "LINKS_ENV",
    "WEBAPPS_DISABLE_VALUES",
    "WEBAPPS_URL_ENV",
    "LauncherLinksHandler",
    "collect_links",
    "is_url_reachable",
    "resolve_webapps_target",
    "setup_handlers",
    "warm_webapps_connectivity",
]


class LauncherLinksHandler(APIHandler):
    """Return the validated external launcher links configured for this session."""

    @authenticated
    @authorized(action="read", resource="status")
    async def get(self):
        self.set_header("Cache-Control", "no-store")
        links = await asyncio.to_thread(collect_links, log=self.log)
        self.finish(json.dumps({"links": links}))


def setup_handlers(web_app, log=None):
    warm_webapps_connectivity(log=log)
    base_url = web_app.settings.get("base_url", "/")
    route = re.escape(url_path_join(base_url, "scidesktop-launcher-links", "links")) + r"$"
    web_app.add_handlers(r".*", [(route, LauncherLinksHandler)])
