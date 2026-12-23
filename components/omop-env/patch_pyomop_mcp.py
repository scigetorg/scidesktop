#!/usr/bin/env python3
"""Make pyomop's bundled MCP server work over stdio (pyomop 6.5.1 with the MCP 2 SDK).

- mcp/server.py uses NotificationOptions without importing it, so every session
  ends with a NameError during initialize. Pinning MCP 1 does not help: the
  module also needs ServerRequestContext, which only MCP 2 has.
- `pyomop --mcp-server` prints its banner to stdout, which carries the JSON-RPC
  stream. The banner goes to stderr instead.

pyomop-mcp-server-http stays broken on purpose: its message endpoint also fails
on every request, and it would run any SQL it is sent, without authentication,
on every interface.

The build fails when an upstream line changes, so a pyomop update cannot carry
a stale patch: drop each edit once upstream has it.
"""

import sys
from pathlib import Path

EDITS = {
    "mcp/server.py": [
        (
            "    from mcp.server import Server, ServerRequestContext\n",
            "    from mcp.server import NotificationOptions, Server, ServerRequestContext\n",
        ),
    ],
    "main.py": [
        (
            '    click.echo("_________________________________________")\n',
            '    click.echo("_________________________________________", err=True)\n',
        ),
        (
            'by Bell Eapen ( https://nuchange.ca ) ")\n',
            'by Bell Eapen ( https://nuchange.ca ) ", err=True)\n',
        ),
        (
            '        click.echo("Starting pyomop MCP server...")\n',
            '        click.echo("Starting pyomop MCP server...", err=True)\n',
        ),
    ],
}


def patch(package: Path) -> None:
    for name, edits in EDITS.items():
        path = package / name
        source = path.read_text(encoding="utf-8")
        for before, after in edits:
            if source.count(before) != 1:
                sys.exit(f"{path}: expected exactly one {before.strip()!r}; reassess this patch")
            source = source.replace(before, after)
        path.write_text(source, encoding="utf-8")


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
