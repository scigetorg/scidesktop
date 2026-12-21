# AI Ready's part of the notebook server's configuration: the Airflow and
# MLflow tiles, the workshop page, and the wait for the services at shutdown.
# Sessions still open JupyterLab; the workshop page is at /ai-ready/.
import sys

# The dashboard handler and the service definitions; Jupyter imports them
# from here without a PYTHONPATH that kernels would inherit.
for _dir in ("/opt/scidesktop", "/opt/ai-ready/lib"):
    if _dir not in sys.path:
        sys.path.append(_dir)
from ai_ready_services import AIRFLOW_PORT, MLFLOW_PORT  # noqa: E402
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402
from stop_supervisor import register_supervisor_shutdown  # noqa: E402

# Airflow and MLflow listen on loopback only. The proxy checks the notebook
# server's login before it forwards a request, Airflow's admin UI included.
# Mutating cookie-authenticated requests require a same-origin Origin header;
# Airflow keeps its own session cookies while MLflow strips Jupyter cookies.
# update() adds to the entries of other components.
c.ServerProxy.servers.update({  # noqa: F821
    name: {
        "port": port,
        # Both serve under the session's own path, so the proxy keeps it.
        "absolute_url": True,
        "request_headers_override": make_request_headers(
            strip_cookies=strip_cookies,
            label=title,
        ),
        "rewrite_response": make_rewrite_response(strip_set_cookie=strip_cookies),
        "launcher_entry": {
            "enabled": True,
            "title": title,
            "icon_path": f"/opt/ai-ready/upstream/icons/{name}.svg",
            "category": "AI Ready",
        },
    }
    for name, title, port, strip_cookies in (
        ("airflow", "Airflow", AIRFLOW_PORT, False),
        ("mlflow", "MLflow", MLFLOW_PORT, True),
    )
})
# Register the dashboard as a server extension (idempotent dict update) rather
# than appending to ServerApp list traits: traitlets LazyConfigValue lists
# double exponentially across extension linking and kernel channel connects
# once jupyter_lsp duplicates ServerApp in its MRO via add_traits().
c.ServerApp.jpserver_extensions.update({"ai_ready_dashboard": True})  # noqa: F821

# Set by the start hook (40-ai-ready.sh); removed here so kernels and
# terminals do not inherit it.
register_supervisor_shutdown("AI_READY_SUPERVISOR_PID", "ai_ready_services.py", seconds=30)
