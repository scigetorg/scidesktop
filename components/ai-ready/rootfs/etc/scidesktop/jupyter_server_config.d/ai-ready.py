# AI Ready's part of the notebook server's configuration: the Airflow and
# MLflow tiles, the workshop page, and the wait for the services at shutdown.
# Sessions still open JupyterLab; the workshop page is at /ai-ready/.
import os
import sys

# The dashboard handler and the service definitions; Jupyter imports them
# from here without a PYTHONPATH that kernels would inherit.
for _dir in ("/opt/scidesktop", "/opt/ai-ready/lib"):
    if _dir not in sys.path:
        sys.path.append(_dir)
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402
from stop_supervisor import register_supervisor_shutdown  # noqa: E402

# The start hook exports the directory containing both service sockets.
# Mutating cookie-authenticated requests require a same-origin Origin header;
# Airflow receives and sets only its own `_token` cookie (never Jupyter's
# session cookies), while MLflow strips cookies completely.
# update() adds to the entries of other components.
c.ServerProxy.servers.update({  # noqa: F821
    name: {
        "unix_socket": os.path.join(os.environ.get("AI_READY_RUNTIME", "/nonexistent"), name + ".sock"),
        # Both serve under the session's own path, so the proxy keeps it.
        "absolute_url": True,
        # The proxy sends a request's headers and body in two writes. A service
        # told to close the connection does so right after its answer, so one
        # that refuses from the headers alone would break the second write, and
        # the proxy would show HTTP 500 instead of the answer.
        "request_headers_override": make_request_headers(
            {"Connection": "keep-alive"},
            strip_cookies=allow_cookies is None,
            allow_cookies=allow_cookies,
            label=title,
        ),
        "rewrite_response": make_rewrite_response(
            strip_set_cookie=allow_cookies is None,
            allow_cookies=allow_cookies,
        ),
        "launcher_entry": {
            "enabled": True,
            "title": title,
            "icon_path": f"/opt/ai-ready/upstream/icons/{name}.svg",
            "category": "AI Ready",
        },
    }
    for name, title, allow_cookies in (
        ("airflow", "Airflow", ("_token",)),
        ("mlflow", "MLflow", None),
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
