# mrseq-env's part of the notebook server's configuration: tells the mrseq
# kernel the session's URL, so %tensorboard opens through jupyter-server-proxy
# instead of at the browser's own localhost.
import os
import secrets
import socket
import sys

_ext = "/opt/mrseq-env/server_ext"
if _ext not in sys.path:
    sys.path.append(_ext)

c.ServerApp.jpserver_extensions.update({"mrseq_env_base_url": True})  # noqa: F821

# The simulation notebook owns a separate window tied to the kernel's live data.
if "/opt/scidesktop" not in sys.path:
    sys.path.append("/opt/scidesktop")
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402

with socket.socket() as _sock:
    _sock.bind(("127.0.0.1", 0))
    _window_port = _sock.getsockname()[1]
os.environ["KOMAUI_NOTEBOOK_PORT"] = str(_window_port)
os.environ["KOMAUI_NOTEBOOK_TOKEN"] = secrets.token_urlsafe(32)
c.ServerProxy.servers.update({  # noqa: F821
    "komaui-notebook": {
        "port": _window_port,
        "launcher_entry": {"enabled": False},
        "request_headers_override": make_request_headers(
            {"X-KomaUI-Token": os.environ["KOMAUI_NOTEBOOK_TOKEN"]}, label="KomaUI",
        ),
        "rewrite_response": make_rewrite_response(),
    }
})
