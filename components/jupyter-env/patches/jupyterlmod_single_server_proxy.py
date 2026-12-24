#!/usr/bin/env python3
"""Fix two start-up faults in jupyterlmod's JupyterLab extension.

1. A second activation of jupyter-server-proxy.

The JupyterLab extension of jupyterlmod 5.3.2 bundles a copy of the
jupyter-server-proxy plugin and always activates it, so that launcher cards
follow the loaded modules. It expects @jupyterhub/jupyter-server-proxy to be
disabled. These images keep that extension enabled, so the second activation
fails: `server-proxy:open` is already registered, and the layout restorer no
longer accepts trackers.

The patched extension activates its copy only when JupyterLab has no
server-proxy plugin of its own. A deployment that disables
@jupyterhub/jupyter-server-proxy still gets the cards that follow the modules.

2. No Software Modules tab after one lost request.

The extension asks the server for its launcher pins and module map before it
adds the tab. It handles an HTTP error, but not a request that fails, for
example because the network changes while the page loads. The patched extension
then continues with the same empty defaults as after an HTTP error. Drop this
part with the first release that has
https://github.com/cmd-ntrf/jupyter-lmod/pull/89.

JupyterLab lets browsers keep extension files for a year, so the two files that
change are renamed after their new contents, as webpack does. Otherwise a
returning browser would keep running the unpatched copy.

The build fails when an installed file is not the 5.3.2 one: check whether the
new release still needs this patch.

    python jupyterlmod_single_server_proxy.py   # run with the environment's interpreter
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

EXTENSION = "share/jupyter/labextensions/@cmd-ntrf/jupyterlab-lmod"
CHUNK_SHA256 = "21dbb1daf38bcc4b9a3bdcb0b716dead79d2135987a1a1d740b358b9a24ce24e"
ENTRY_SHA256 = "f16cc41636f997010d23fb83cf039d333d3309ab5dda331ed5042eb5b465bca0"

NO_API = 'console.log("jupyter-{lmod/tmod}: could not communicate with jupyter-{lmod/tmod} API.")'
PINS = (
    'const o=await fetch(u.PageConfig.getBaseUrl()+"module/launcher-pins",{headers:y._head_auth});'
    f"o.ok?s=(await o.json()).launcher_pins.map((e=>e.toLowerCase())):{NO_API};"
)
MODULE_MAP = (
    'const a=await fetch(u.PageConfig.getBaseUrl()+"module/launcher-module-map",{headers:y._head_auth});'
    f"a.ok?n=(await a.json()).launcher_module_map:({NO_API},n={{}});"
)
LOST = NO_API[:-1] + ",e)"
# (upstream code, patched code), each found once in the chunk.
EDITS = (
    ("return p.default.activate(e,i,t),n}", "return e.hasPlugin(p.default.id)||p.default.activate(e,i,t),n}"),
    (PINS, f"try{{{PINS}}}catch(e){{{LOST}}}"),
    (MODULE_MAP, f"try{{{MODULE_MAP}}}catch(e){{{LOST},n={{}}}}"),
)


def file_hash(sha256: str) -> str:
    """The part of a SHA-256 that webpack puts in a file name."""
    return sha256[:20]


def read_upstream(path: Path, sha256: str) -> str:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"{path} is not the jupyterlmod 5.3.2 file; reassess this patch")
    return data.decode("utf-8")


def replace(text: str, old: str, new: str, count: int) -> str:
    if text.count(old) != count:
        raise ValueError(f"expected {old!r} {count} time(s); reassess this patch")
    return text.replace(old, new)


def patch_extension(extension: Path) -> None:
    static = extension / "static"
    old_chunk, old_entry = file_hash(CHUNK_SHA256), file_hash(ENTRY_SHA256)
    chunk_path = static / f"980.{old_chunk}.js"
    entry_path = static / f"remoteEntry.{old_entry}.js"
    package_path = extension / "package.json"

    # Check and build everything before writing anything.
    text = read_upstream(chunk_path, CHUNK_SHA256)
    for old, new in EDITS:
        text = replace(text, old, new, 1)
    chunk = text.encode("utf-8")
    new_chunk = file_hash(hashlib.sha256(chunk).hexdigest())
    # The entry names the chunk in its path and in its ?v= query.
    entry = replace(read_upstream(entry_path, ENTRY_SHA256), old_chunk, new_chunk, 2).encode("utf-8")
    new_entry = file_hash(hashlib.sha256(entry).hexdigest())
    package = replace(package_path.read_text(encoding="utf-8"), old_entry, new_entry, 1)

    (static / f"980.{new_chunk}.js").write_bytes(chunk)
    (static / f"remoteEntry.{new_entry}.js").write_bytes(entry)
    package_path.write_text(package, encoding="utf-8")
    chunk_path.unlink()
    entry_path.unlink()


def main() -> int:
    prefix = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(sys.prefix)
    try:
        patch_extension(prefix / EXTENSION)
    except (OSError, ValueError) as exc:
        print(f"ERROR: failed to patch jupyterlmod: {exc}", file=sys.stderr)
        return 1
    print("jupyterlmod start-up patched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
