#!/usr/bin/env python3
"""Checks the Agent Client Protocol adapters the way Jupyter AI uses them:
it starts each as a subprocess, speaks `initialize` and `session/new` to it,
and verifies through an executable shim that the adapter invokes the image's
own agent binary. Called by the acp-adapters component's build test and by
its tests/, with the Jupyter environment's Python.

    acp-adapters-check.py

No message goes to a model and no credential is needed: with an empty
credential store, `session/new` returns either a session or the protocol's
authentication-required error after invoking the image CLI.
"""

import json
import os
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ADAPTERS = {
    "codex-acp": ("Codex", "codex", "CODEX_PATH", "app-server"),
    "claude-agent-acp": ("Claude Agent", "claude", "CLAUDE_CODE_EXECUTABLE", "stream-json"),
}
FAILED = 0


def check(passed, message, detail=""):
    global FAILED
    if passed:
        print(f"  ok    {message}")
    else:
        FAILED += 1
        print(f"  FAIL  {message}{': ' + str(detail)[:300] if detail != '' else ''}")
    return passed


def _request(process, request_id, method, params):
    payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
    process.stdin.write((json.dumps(payload) + "\n").encode())
    process.stdin.flush()
    while True:
        if not select.select([process.stdout], [], [], 60)[0]:
            return f"no answer to {method} within 60 s"
        line = process.stdout.readline()
        if not line:
            err = process.stderr.read(400) if process.poll() is not None else b""
            return f"adapter exited during {method}: {err.decode(errors='replace')}"
        message = json.loads(line)
        if message.get("id") == request_id:
            return message


def probe_adapter(command, selector, image_cli):
    """Run `initialize` and `session/new` through a recording shim for image_cli."""
    with tempfile.TemporaryDirectory(prefix="acp-probe-") as tmp:
        tmp_path = Path(tmp)
        codex_home = tmp_path / "codex"
        codex_home.mkdir(mode=0o700)
        invocation = tmp_path / "cli-arguments"
        shim = tmp_path / "image-cli"
        shim.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$@\" >> {shlex.quote(str(invocation))}\n"
            f"exec {shlex.quote(image_cli)} \"$@\"\n",
            encoding="utf-8",
        )
        shim.chmod(0o755)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "CODEX_HOME": str(codex_home),
            "DISABLE_TELEMETRY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            selector: str(shim),
        }
        process = subprocess.Popen(
            [command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(tmp_path),
            env=env,
            start_new_session=True,
        )
        try:
            init = _request(
                process,
                1,
                "initialize",
                {"protocolVersion": 1, "clientCapabilities": {}},
            )
            if not isinstance(init, dict) or "error" in init:
                return init, None, []
            session = _request(
                process,
                2,
                "session/new",
                {"cwd": str(tmp_path), "mcpServers": []},
            )
            args = invocation.read_text(encoding="utf-8").splitlines() if invocation.exists() else []
            return init, session, args
        except (OSError, ValueError) as error:
            err = process.stderr.read(400) if process.poll() is not None else b""
            return f"{error}: {err.decode(errors='replace')}", None, []
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=5)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()


def _session_ok(session):
    if not isinstance(session, dict):
        return False
    if "error" in session:
        error = session["error"]
        msg = error.get("message", "")
        return error.get("code") == -32000 and (
            msg == "Authentication required" or msg.startswith("Authentication required:")
        )
    return bool(session.get("result", {}).get("sessionId"))


os.makedirs(os.path.expanduser("~"), exist_ok=True)
manifest = json.load(open("/opt/scidesktop/manifest.d/acp-adapters.json"))
for command, (title, agent, selector, expected_arg) in ADAPTERS.items():
    found = shutil.which(command)
    if not check(found == f"/usr/local/bin/{command}", f"{command} is on the notebook server's PATH", found):
        continue
    image_cli = f"/opt/coding-agents/bin/{agent}"
    check(os.access(image_cli, os.X_OK), f"the {agent} it runs is the image's own")
    init, session, observed_args = probe_adapter(command, selector, image_cli)
    info = init.get("result", {}).get("agentInfo", {}) if isinstance(init, dict) else {}
    check(
        info.get("title") == title and info.get("version") == manifest[command],
        f"{command} {manifest[command]} answers the protocol's first message",
        init,
    )
    check(
        _session_ok(session),
        f"{command} starts a credential-free session or requests authentication",
        session,
    )
    check(
        expected_arg in observed_args,
        f"{command} invokes {image_cli} with {expected_arg!r}",
        observed_args,
    )

# Jupyter AI offers a persona when importing it raises nothing.
try:
    from jupyter_ai_acp_client.acp_personas import claude, codex  # noqa: F401
    check(True, "Jupyter AI's Codex and Claude personas have what they require")
except Exception as error:  # PersonaRequirementsUnmet, or an import that broke
    check(False, "Jupyter AI's Codex and Claude personas have what they require", error)

node = subprocess.run(["/opt/code-server/lib/node", "--version"], capture_output=True, text=True).stdout.strip()
check(node.startswith("v2"), f"the adapters share code-server's Node.js ({node})", node)
check(shutil.which("node") is None and shutil.which("npm") is None, "no node or npm command is added to PATH")

sys.exit(1 if FAILED else 0)
