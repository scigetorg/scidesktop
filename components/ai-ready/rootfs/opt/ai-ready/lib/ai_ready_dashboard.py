"""The AI Ready start page and its SVG assets, served at <base_url>ai-ready/."""

from pathlib import Path

from jupyter_server.base.handlers import JupyterHandler
from tornado.web import HTTPError, authenticated

LIB_DIR = Path(__file__).resolve().parent
UPSTREAM_ICONS = Path("/opt/ai-ready/upstream/icons")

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
    def get(self):
        self.finish(self.render_template("ai_ready_dashboard.html"))


class AiReadyAsset(JupyterHandler):
    @authenticated
    def get(self, name: str):
        path = ASSETS.get(name)
        if path is None or not path.is_file():
            raise HTTPError(404)
        self.set_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.set_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Cache-Control", "private, max-age=3600")
        self.finish(path.read_bytes())


default_handlers = [
    (r"/ai-ready/?", AiReadyDashboard),
    (r"/ai-ready/img/([A-Za-z0-9._-]+\.svg)", AiReadyAsset),
]
