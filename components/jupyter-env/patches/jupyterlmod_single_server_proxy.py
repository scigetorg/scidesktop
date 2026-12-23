#!/usr/bin/env python3
"""Stop jupyterlmod from activating jupyter-server-proxy a second time.

The JupyterLab extension of jupyterlmod 5.3.2 bundles a copy of the
jupyter-server-proxy plugin and always activates it, so that launcher cards
follow the loaded modules. It expects @jupyterhub/jupyter-server-proxy to be
disabled. These images keep that extension enabled, so the second activation
fails: `server-proxy:open` is already registered, and the layout restorer no
longer accepts trackers.

The patched extension activates its copy only when JupyterLab has no
server-proxy plugin of its own. A deployment that disables
@jupyterhub/jupyter-server-proxy still gets the cards that follow the modules.

The build fails when the installed file is not the 5.3.2 one: check whether the
new release still needs this patch.

    python jupyterlmod_single_server_proxy.py   # run with the environment's interpreter
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

CHUNK = (
    "share/jupyter/labextensions/@cmd-ntrf/jupyterlab-lmod/static/"
    "980.21dbb1daf38bcc4b9a3b.js"
)
UPSTREAM_SHA256 = "21dbb1daf38bcc4b9a3bdcb0b716dead79d2135987a1a1d740b358b9a24ce24e"

BEFORE = "return p.default.activate(e,i,t),n}"
AFTER = "return e.hasPlugin(p.default.id)||p.default.activate(e,i,t),n}"


def patch_chunk(path: Path) -> bool:
    """Patch the chunk at *path* and return whether it changed."""
    text = path.read_bytes().decode("utf-8")
    upstream = text.replace(AFTER, BEFORE)
    if hashlib.sha256(upstream.encode("utf-8")).hexdigest() != UPSTREAM_SHA256:
        raise ValueError(f"{path} is not the jupyterlmod 5.3.2 file; reassess this patch")
    patched = upstream.replace(BEFORE, AFTER)
    if patched == text:
        return False
    path.write_bytes(patched.encode("utf-8"))
    return True


def main() -> int:
    prefix = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(sys.prefix)
    try:
        changed = patch_chunk(prefix / CHUNK)
    except (OSError, ValueError) as exc:
        print(f"ERROR: failed to patch jupyterlmod: {exc}", file=sys.stderr)
        return 1
    print(f"jupyterlmod server-proxy activation {'patched' if changed else 'already patched'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
