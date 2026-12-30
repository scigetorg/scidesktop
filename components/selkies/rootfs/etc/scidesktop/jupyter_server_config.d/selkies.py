# The Desktop stream and the authenticated Applications API.
import base64
import os
import secrets
import sys

if "/opt/scidesktop" not in sys.path:
    sys.path.append("/opt/scidesktop")
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402

# Desktop credential, generated per container. Pop any operator-supplied
# SELKIES_BASIC_AUTH_PASSWORD from the Jupyter Server environment so kernels,
# terminals, and desktop children do not inherit it (preserving exact bytes
# when non-empty).
_user = os.environ.get("NB_USER", "jovyan")
_raw_pw = os.environ.pop("SELKIES_BASIC_AUTH_PASSWORD", "")
_password = _raw_pw if _raw_pw.strip() else secrets.token_urlsafe(24)
_auth = base64.b64encode(f"{_user}:{_password}".encode()).decode()

# update() adds to the entries of other components; nothing here assigns the
# shared setting.
c.ServerProxy.servers.update({  # noqa: F821
    'desktop': {
        # {port} is allocated by the proxy; {base_url} carries the JupyterHub
        # per-user prefix, which selkies applies via --subfolder.
        'command': [
            '/opt/scidesktop/start_selkies.sh',
            '{port}',
            '{base_url}desktop/',
        ],
        'timeout': 180,
        # selkies serves every route under --subfolder, so the proxy must
        # forward the prefix rather than stripping it to '/'.
        'absolute_url': True,
        'environment': {
            'SELKIES_BASIC_AUTH_USER': _user,
            'SELKIES_BASIC_AUTH_PASSWORD': _password,
        },
        'request_headers_override': make_request_headers(
            {'Authorization': f'Basic {_auth}'},
            strip_cookies=True,
            label='Desktop',
        ),
        'rewrite_response': make_rewrite_response(strip_set_cookie=True),
        # jupyter-server-proxy 4.6.x LauncherEntry exposes only title (used for
        # both the card label and hover tooltip), category, path_info, enabled,
        # and icon_path. Clarify this as the standard full desktop alongside
        # Desktop (voxl) while keeping the "Desktop" prefix expected by tests.
        'launcher_entry': {
            'path_info': 'desktop',
            'title': 'Desktop (Standard)',
            'icon_path': '/opt/scidesktop/desktop.svg',
            'category': 'Scidesktop',
        },
    }
})

# One catalog for all applications. No per-package proxy servers or tiles.
c.ServerApp.jpserver_extensions.update({"desktop_app": True})  # noqa: F821
