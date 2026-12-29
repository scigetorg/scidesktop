#!/usr/bin/env python3
"""Fix two start-up faults in jupyter-ai-chat-commands 0.0.4.

1. Leftover extension-template ``/get-example`` call.

``@jupyter-ai/chat-commands`` 0.0.4 still ships the JupyterLab extension
template's ``@jupyter-ai/chat-commands:plugin`` activation hook, which requests
``<baseUrl>/jupyter-ai-chat-commands/get-example`` on every JupyterLab load and
logs an error if that dummy endpoint is unreachable, while the server extension
also exposes the template ``RouteHandler`` at ``jupyter-ai-chat-commands/get-example``.
The real chat command plugins (``@jupyter-ai/core:file-command-plugin`` and
``@jupyter-ai/core:slash-command-plugin``) do not use ``get-example``.

2. Stale ``@jupyter/chat`` shared-singleton version range.

``@jupyter-ai/chat-commands`` 0.0.4 was built against ``@jupyter/chat@^0.17.0``
(encoded as ``[2,0,17,0]`` in webpack Module Federation), whereas
``jupyterlab-chat`` in Jupyter AI 3.3 ships ``@jupyter/chat`` 0.26.x. Because
0.x caret ranges only match the same minor version, JupyterLab logs
``Unsatisfied version ... from jupyterlab-chat-extension of shared singleton
module @jupyter/chat (required ~0.17.0)`` on every load, even though
``IChatCommandRegistry`` is unchanged.

Widening the shared-singleton range to ``>=0.17.0 <1`` (``[,[-1,1],[0,0,17,0],2]``
in webpack's runtime semver array format) eliminates the mismatch warning, and
removing the template ``get-example`` call and handler stops the broken dev
request while keeping ``@file:`` and ``/refresh-personas`` intact.

Both modified JS files are renamed after their new SHA-256 content hashes so
returning browsers never reuse cached unpatched copies. The build fails loudly
if the installed files are not 0.0.4, prompting reassessment on an upstream
release.

Upstream tracking: no upstream issue filed yet; track against
https://github.com/jupyter-ai-contrib/jupyter-ai-chat-commands and
https://github.com/jupyterlab/jupyter-ai.
Removal conditions:
- Remove the ``/get-example`` hunk (frontend chunk + ``extension_app.py``) once
  a released ``jupyter-ai-chat-commands`` drops the template ``get-example``
  client call and server ``RouteHandler``.
- Remove the ``@jupyter/chat`` shared-singleton range hunk once a released
  ``jupyter-ai-chat-commands`` widens its ``@jupyter/chat`` dependency to cover
  ``jupyterlab-chat`` ``0.26+``.

    python jupyter_ai_chat_commands_compat.py [prefix]
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

EXTENSION = "share/jupyter/labextensions/@jupyter-ai/chat-commands"
CHUNK_SHA256 = "97902422a9604e25c13e98fd1bc54144b6a2e9ed0dd1c33a90bb1894f3d01ff7"
ENTRY_SHA256 = "d6dcb45964a9e2b0fb60f41cfb29a19e386f4dfbe6473cff4ce23ac199d8f7c0"

ACTIVATE_BEFORE = (
    'activate:e=>{console.log("JupyterLab extension @jupyter-ai/chat-commands is activated!"),'
    'async function(e="",t={}){const r=a.ServerConnection.makeSettings(),'
    'o=n.URLExt.join(r.baseUrl,"jupyter-ai-chat-commands",e);let s;'
    'try{s=await a.ServerConnection.makeRequest(o,t,r)}catch(e){throw new a.ServerConnection.NetworkError(e)}'
    'let i=await s.text();if(i.length>0)try{i=JSON.parse(i)}catch(e){console.log("Not a JSON response body.",s)}'
    'if(!s.ok)throw new a.ServerConnection.ResponseError(s,i.message||i);return i}'
    '("get-example").then(e=>{console.log(e)}).catch(e=>{'
    'console.error(`The jupyter_ai_chat_commands server extension appears to be missing.\\n${e}`)})}'
)
ACTIVATE_AFTER = "activate:()=>{}"

CHAT_RANGE_BEFORE = '1845:()=>h("default","@jupyter/chat",!1,[2,0,17,0])'
CHAT_RANGE_AFTER = '1845:()=>h("default","@jupyter/chat",!1,[,[-1,1],[0,0,17,0],2])'

PKG_DEP_BEFORE = '"@jupyter/chat": "^0.17.0"'
PKG_DEP_AFTER = '"@jupyter/chat": ">=0.17.0 <1"'

SERVER_MARKER = "scidesktop-chat-commands-drop-template-route"
SERVER_HANDLERS_BEFORE = (
    "    handlers = [\n"
    '        (r"jupyter-ai-chat-commands/get-example/?", RouteHandler)\n'
    "    ]\n"
)
SERVER_HANDLERS_AFTER = (
    f"    # {SERVER_MARKER}\n"
    "    handlers = []\n"
)


def file_hash(sha256: str) -> str:
    """The part of a SHA-256 that webpack puts in a file name."""
    return sha256[:20]


def read_upstream(path: Path, sha256: str) -> str:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(
            f"{path} is not the jupyter-ai-chat-commands 0.0.4 file; reassess this patch"
        )
    return data.decode("utf-8")


def replace_exact(text: str, old: str, new: str, count: int) -> str:
    if text.count(old) != count:
        raise ValueError(f"expected {old!r} {count} time(s); reassess this patch")
    return text.replace(old, new)


def patch_extension(extension: Path) -> None:
    """Patch the @jupyter-ai/chat-commands federated labextension atomically."""
    static = extension / "static"
    old_chunk, old_entry = file_hash(CHUNK_SHA256), file_hash(ENTRY_SHA256)
    chunk_path = static / f"996.{old_chunk}.js"
    entry_path = static / f"remoteEntry.{old_entry}.js"
    package_path = extension / "package.json"

    chunk_text = replace_exact(
        read_upstream(chunk_path, CHUNK_SHA256), ACTIVATE_BEFORE, ACTIVATE_AFTER, 1
    )
    chunk = chunk_text.encode("utf-8")
    new_chunk = file_hash(hashlib.sha256(chunk).hexdigest())

    entry_text = read_upstream(entry_path, ENTRY_SHA256)
    entry_text = replace_exact(entry_text, CHAT_RANGE_BEFORE, CHAT_RANGE_AFTER, 1)
    # remoteEntry references the chunk hash in both the path and ?v= query.
    entry_text = replace_exact(entry_text, old_chunk, new_chunk, 2)
    entry = entry_text.encode("utf-8")
    new_entry = file_hash(hashlib.sha256(entry).hexdigest())

    package_text = package_path.read_text(encoding="utf-8")
    package_text = replace_exact(package_text, old_entry, new_entry, 1)
    package_text = replace_exact(package_text, PKG_DEP_BEFORE, PKG_DEP_AFTER, 1)

    (static / f"996.{new_chunk}.js").write_bytes(chunk)
    (static / f"remoteEntry.{new_entry}.js").write_bytes(entry)
    package_path.write_text(package_text, encoding="utf-8")
    chunk_path.unlink()
    entry_path.unlink()


def installed_server_module() -> Path:
    spec = importlib.util.find_spec("jupyter_ai_chat_commands")
    if spec is None or not spec.submodule_search_locations:
        raise ValueError("jupyter_ai_chat_commands is not installed")
    return Path(next(iter(spec.submodule_search_locations))) / "extension_app.py"


def patch_server_extension(extension_app_path: Path) -> bool:
    """Remove the leftover template get-example route from extension_app.py."""
    source = extension_app_path.read_text(encoding="utf-8")
    if SERVER_MARKER in source and SERVER_HANDLERS_BEFORE not in source:
        return False
    if source.count(SERVER_HANDLERS_BEFORE) != 1 or SERVER_MARKER in source:
        raise ValueError(
            f"{extension_app_path} handlers anchor did not match exactly once; "
            "reassess this patch"
        )
    patched = source.replace(SERVER_HANDLERS_BEFORE, SERVER_HANDLERS_AFTER, 1)
    compile(patched, str(extension_app_path), "exec")
    extension_app_path.write_text(patched, encoding="utf-8")
    return True


def main() -> int:
    prefix = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(sys.prefix)
    server_app = (
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else installed_server_module()
    )
    try:
        patch_extension(prefix / EXTENSION)
        patch_server_extension(server_app)
    except (OSError, ValueError) as exc:
        print(
            f"ERROR: failed to patch jupyter-ai-chat-commands: {exc}",
            file=sys.stderr,
        )
        return 1
    print("jupyter-ai-chat-commands compatibility patched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
