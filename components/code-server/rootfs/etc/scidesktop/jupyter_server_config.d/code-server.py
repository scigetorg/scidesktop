# code-server's part of the notebook server's configuration: the VS Code tile
# and the proxy entry behind it. code-server starts on first use and listens
# on a Unix socket only the user can open, so the notebook server's login is
# the only way to it; that is why its own login is off.
import os
import sys

if "/opt/scidesktop" not in sys.path:
    sys.path.append("/opt/scidesktop")
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402


def _truthy(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


_command = [
    "/opt/scidesktop/code_server_ready.py",
    "/opt/code-server/bin/code-server",
    "--auth", "none",
    "--disable-telemetry",
    "--disable-update-check",
    "--disable-getting-started-override",
]
if _truthy("SCIDESKTOP_DISABLE_DOWNLOADS") or _truthy("NEURODESKTOP_DISABLE_DOWNLOADS"):
    _command.append("--disable-file-downloads")
_command.extend([
    # The release's own extensions and those other components add
    # (components/code-server/install-extension).
    "--builtin-extensions-dir", "/usr/local/share/code-server/extensions",
    "--socket", "{unix_socket}",
    "--socket-mode", "0600",
    os.environ.get("CODE_SERVER_WORKDIR") or os.path.expanduser("~"),
])

c.ServerProxy.servers.update({  # noqa: F821
    "vscode": {
        # The launcher renames code-server's socket into place once /healthz
        # answers 200, because the proxy treats code-server's early 404 as ready.
        "command": _command,
        "unix_socket": True,
        "timeout": 60,
        "new_browser_tab": True,
        "request_headers_override": make_request_headers(
            strip_cookies=True,
            label="VS Code",
        ),
        "rewrite_response": make_rewrite_response(strip_set_cookie=True),
        "launcher_entry": {
            "path_info": "vscode",
            "title": "VS Code",
            "icon_path": "/opt/code-server/src/browser/media/favicon.svg",
            "category": "Scidesktop",
        },
    }
})
