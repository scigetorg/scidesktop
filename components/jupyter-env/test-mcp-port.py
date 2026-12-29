"""Jupyter AI gives its agents an address the Jupyter MCP server answers on."""
import asyncio
import os
import tempfile

from fastmcp import Client
from jupyter_ai_persona_manager.persona_manager import PersonaManager
from jupyter_server.serverapp import ServerApp
from tornado.ioloop import IOLoop
from traitlets.config import Config


class Chat:
    def get_id(self):
        return "test"

    def get_path(self):
        return "test.chat"

    def set_user(self, user):
        pass


async def main():
    home = tempfile.mkdtemp()
    os.environ["HOME"] = home
    app = ServerApp.instance()
    app.initialize(["--port=0", "--no-browser", f"--ServerApp.root_dir={home}"])
    app.io_loop = IOLoop.current()
    app.start_app()
    # Port 0 comes from the image's own configuration.
    assert app.config.MCPExtensionApp.mcp_port == 0, app.config.MCPExtensionApp
    (personas,) = app.extension_manager.extension_apps["jupyter_ai_persona_manager"]

    def servers(parent=personas, **options):
        return PersonaManager(
            parent=parent, chat=Chat(), root_dir=home, base_url="/",
            event_loop=asyncio.get_running_loop(), **options,
        ).builtin_mcp_servers

    try:
        assert servers() == [], "an address was offered before the MCP server runs"
        await app._post_start()  # starts the extensions, the MCP server among them
        (server,) = servers()
        async with Client(server["url"]) as client:
            tools = await client.list_tools()
        assert tools, "the MCP server offers no tools"
        print(f"{server['url']} offers {len(tools)} tools")
        # A configured server list and a fixed port are left alone.
        assert servers(builtin_mcp_servers=[]) == []
        fixed = Config({"MCPExtensionApp": {"mcp_port": 3456}})
        (server,) = servers(parent=None, config=fixed)
        assert server["url"] == "http://localhost:3456/mcp", server
    finally:
        await app.cleanup_extensions()


asyncio.run(asyncio.wait_for(main(), timeout=60))
print("MCP_PORT_TESTS_OK")
