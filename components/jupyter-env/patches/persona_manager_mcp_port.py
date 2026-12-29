#!/usr/bin/env python3
"""Give Jupyter AI's agents the real port of the Jupyter MCP server.

``MCPExtensionApp.mcp_port`` is 0 in this image: the OS picks a free port, and
``jupyter_server_mcp`` keeps it in ``mcp_server_instance.port``.
``jupyter-ai-persona-manager`` 0.2.2 hands the agents the configured port
instead, so they get ``http://localhost:0/mcp`` and cannot connect. With port 0
the patched code asks the MCP extension of the same Jupyter server for its
port, and offers no built-in MCP server while there is none. Other ports and
``PersonaManager.builtin_mcp_servers`` work as before.

Upstream: https://github.com/jupyterlab/jupyter-ai/issues/1557 (a fixed port
fails when it is taken). This patch can go when the persona manager itself
passes on the port the server uses. The build fails when the upstream line
changes.
"""
import importlib.util
import sys
from pathlib import Path

MARKER = "scidesktop-mcp-real-port"

LINE = '        mcp_port = self.config.get("MCPExtensionApp", {}).get("mcp_port", 3001)\n'

ADDED = f"""\
        if mcp_port == 0:  # {MARKER}
            apps = self.parent.serverapp.extension_manager.extension_apps
            for app in apps.get("jupyter_server_mcp", ()):
                if app.mcp_server_instance is not None:
                    mcp_port = app.mcp_server_instance.port
            if mcp_port == 0:
                self.log.warning("The Jupyter MCP server is not running; agents start without it.")
                return []
"""

package = importlib.util.find_spec("jupyter_ai_persona_manager").submodule_search_locations[0]
path = Path(package) / "persona_manager.py"
text = path.read_text(encoding="utf-8")
if MARKER in text:
    print(f"{path}: already patched")
    sys.exit(0)
if text.count(LINE) != 1:
    sys.exit(f"ERROR: {path}: upstream text changed; reassess the MCP port workaround")
path.write_text(text.replace(LINE, LINE + ADDED), encoding="utf-8")
print(f"{path}: agents get the MCP server's real port")
