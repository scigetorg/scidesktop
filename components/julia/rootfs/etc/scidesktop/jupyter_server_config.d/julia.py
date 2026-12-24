# KomaUI launcher tile and proxy entry for JupyterLab: starts KomaUI's Bonito
# web UI on demand on a loopback port allocated by jupyter-server-proxy and
# forwards <base_url>komaui/ behind the notebook server's login.
import secrets
import sys

if "/opt/scidesktop" not in sys.path:
    sys.path.append("/opt/scidesktop")
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402

# Bonito's HTTP listener accepts TCP. The proxy supplies the same session
# header for page requests, assets and WebSocket upgrades.
_komaui_token = secrets.token_urlsafe(32)
c.ServerProxy.servers.update({  # noqa: F821
    "komaui": {
        "command": ["/opt/julia/bin/komaui-server", "{port}", "{base_url}komaui"],
        "timeout": 120,
        "environment": {"KOMAUI_TOKEN": _komaui_token},
        "request_headers_override": make_request_headers(
            {"X-KomaUI-Token": _komaui_token},
            strip_cookies=True,
            label="KomaUI",
        ),
        "rewrite_response": make_rewrite_response(strip_set_cookie=True),
        "new_browser_tab": True,
        "launcher_entry": {
            "enabled": True,
            "path_info": "komaui/",
            "title": "KomaUI",
            "icon_path": "/opt/julia/komaui.svg",
            "category": "MR Sequence Development",
        },
    }
})
