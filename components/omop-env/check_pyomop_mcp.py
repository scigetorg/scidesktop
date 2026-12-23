"""Drive pyomop's MCP server over stdio, as a coding agent does.

Speaks raw JSON-RPC rather than using the MCP client, which skips stray stdout
lines that a stricter client rejects. Uses a throwaway SQLite CDM holding one
synthetic person, and no network. Run with /opt/omop-env/bin/python.
"""

import json
import queue
import subprocess
import tempfile
import threading

BIN = "/opt/omop-env/bin"
TIMEOUT = 60  # seconds, per reply


def check(command: list[str]) -> None:
    with tempfile.TemporaryDirectory() as work, subprocess.Popen(
        command, cwd=work, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as server:
        lines: queue.Queue = queue.Queue()

        def read() -> None:
            for line in server.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()

        def send(**message) -> None:
            server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            server.stdin.flush()

        def request(id: int, method: str, params: dict) -> dict:
            send(id=id, method=method, params=params)
            line = lines.get(timeout=TIMEOUT)
            assert line is not None, f"{command}: closed the connection on {method}"
            reply = json.loads(line)  # anything but JSON-RPC on stdout fails here
            assert reply["id"] == id and "result" in reply, reply
            return reply["result"]

        def call(id: int, tool: str, **arguments) -> str:
            result = request(id, "tools/call", {"name": tool, "arguments": arguments})
            assert not result.get("isError"), result
            return result["content"][0]["text"]

        try:
            hello = request(1, "initialize", {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "omop-env-check", "version": "1"},
            })
            assert hello["serverInfo"]["name"] == "pyomop-mcp-server", hello
            send(method="notifications/initialized")
            tools = {tool["name"] for tool in request(2, "tools/list", {})["tools"]}
            assert {"create_cdm", "run_sql", "check_sql"} <= tools, tools

            db = f"{work}/cdm.sqlite"
            assert "Successfully created" in call(3, "create_cdm", db_path=db)
            call(4, "run_sql", db_path=db, sql=(
                "INSERT INTO person (person_id, gender_concept_id, year_of_birth, "
                "race_concept_id, ethnicity_concept_id) VALUES (1, 8507, 1970, 0, 0)"))
            rows = call(5, "run_sql", db_path=db, sql="SELECT person_id, year_of_birth FROM person")
            assert "{'person_id': 1, 'year_of_birth': 1970}" in rows, rows
        finally:
            server.kill()
    print("PYOMOP_MCP_OK", *command, len(tools))


if __name__ == "__main__":
    check([f"{BIN}/pyomop-mcp-server"])
    check([f"{BIN}/pyomop", "--mcp-server"])
