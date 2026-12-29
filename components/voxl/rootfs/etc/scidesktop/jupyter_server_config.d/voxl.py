# voxl browser desktop streaming: a private Xvfb + IceWM desktop streamed as
# H.264 over one WebSocket.
import os
import secrets
import sys

if "/opt/scidesktop" not in sys.path:
    sys.path.append("/opt/scidesktop")
from proxy_hardening import make_request_headers, make_rewrite_response  # noqa: E402

_voxl_token = secrets.token_urlsafe(32)

c.ServerProxy.servers.update({  # noqa: F821
    'desktop-voxl': {
        'command': ['/opt/voxl/voxl.sh', '{port}'],
        'environment': {'VOXL_PASSWORD': _voxl_token},
        'timeout': 60,
        'request_headers_override': make_request_headers(
            {'Authorization': f'Bearer {_voxl_token}'},
            strip_cookies=True,
            label='Desktop (voxl)',
        ),
        'rewrite_response': make_rewrite_response(strip_set_cookie=True),
        # jupyter-server-proxy 4.6.x LauncherEntry exposes only title (used for
        # both the card label and hover tooltip). Distinguish voxl as the
        # low-latency alternative while keeping the "Desktop (voxl)" prefix.
        'launcher_entry': {
            'enabled': os.access('/opt/voxl/bin/voxl', os.X_OK),
            'path_info': 'desktop-voxl/',
            'title': 'Desktop (voxl) — Low-Latency',
            'icon_path': '/opt/voxl/voxl.svg',
            'category': 'Scidesktop',
        },
    },
})
