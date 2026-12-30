"""The AI Ready start page and its SVG assets, served at <base_url>ai-ready/."""

from pathlib import Path
import re

from jinja2 import Environment, FileSystemLoader, select_autoescape
from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import JupyterHandler
from jupyter_server.utils import url_path_join
from tornado.web import HTTPError, authenticated

LIB_DIR = Path(__file__).resolve().parent
UPSTREAM_ICONS = Path("/opt/ai-ready/upstream/icons")
TEMPLATES = Environment(
    loader=FileSystemLoader(str(LIB_DIR)),
    autoescape=select_autoescape(["html"]),
)

ASSETS = {
    "Nectar-logo.svg": UPSTREAM_ICONS / "Nectar-logo.svg",
    "Intersect-logo.svg": UPSTREAM_ICONS / "Intersect-logo.svg",
    "jupyterlab.svg": UPSTREAM_ICONS / "jupyterlab.svg",
    "mlflow.svg": UPSTREAM_ICONS / "mlflow.svg",
    "airflow.svg": UPSTREAM_ICONS / "airflow.svg",
    "desktop.svg": UPSTREAM_ICONS / "desktop.svg",
    "ai-ready-workshop.svg": LIB_DIR / "ai_ready_workshop.svg",
}


class AiReadyDashboard(JupyterHandler):
    @authenticated
    @authorized(action="read", resource="status")
    def get(self):
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header(
            "Content-Security-Policy",
            "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
        )
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("X-Frame-Options", "SAMEORIGIN")
        self.set_header("Cache-Control", "no-store")
        template = TEMPLATES.get_template("ai_ready_dashboard.html")
        self.finish(template.render(base_url=self.base_url))


class AiReadyAsset(JupyterHandler):
    @authenticated
    @authorized(action="read", resource="status")
    def get(self, name: str):
        path = ASSETS.get(name)
        if path is None or not path.is_file():
            raise HTTPError(404)
        self.set_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.set_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Cache-Control", "private, max-age=3600")
        self.finish(path.read_bytes())


def _jupyter_server_extension_points():
    return [{"module": "ai_ready_dashboard"}]


def _load_jupyter_server_extension(server_app):
    base = re.escape(server_app.web_app.settings["base_url"])
    server_app.web_app.add_handlers(".*$", [
        (url_path_join(base, "ai-ready") + "/?", AiReadyDashboard),
        (url_path_join(base, "ai-ready", "img", r"([A-Za-z0-9._-]+\.svg)"), AiReadyAsset),
    ])
