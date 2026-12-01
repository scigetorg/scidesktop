# voxl browser desktop streaming: a private Xvfb + IceWM desktop streamed as
# H.264 over one WebSocket.
import os
import secrets

_voxl_token = secrets.token_urlsafe(32)

c.ServerProxy.servers.update({  # noqa: F821
    'desktop-voxl': {
        'command': ['/opt/voxl/voxl.sh', '{port}'],
        'environment': {'VOXL_PASSWORD': _voxl_token},
        'timeout': 60,
        'request_headers_override': {
            'Authorization': f'Bearer {_voxl_token}',
        },
        'launcher_entry': {
            'enabled': os.access('/opt/voxl/bin/voxl', os.X_OK),
            'path_info': 'desktop-voxl/',
            'title': 'Desktop (voxl)',
            'icon_path': '/opt/voxl/voxl.svg',
            'category': 'Scidesktop',
        },
    },
})
