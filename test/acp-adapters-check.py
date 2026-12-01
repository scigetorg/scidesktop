#!/usr/bin/env python3
"""Checks the Agent Client Protocol adapters the way Jupyter AI uses them:
it starts each adapter as a subprocess, verifies `initialize` and `session/new`
with the installed wrappers' default agent paths, and verifies through a
recording shim that each adapter invokes the selected CLI with its expected
argument. Called by the acp-adapters component's build test and by its tests/,
with the Jupyter environment's Python.

    acp-adapters-check.py

No message goes to a model and no credential is needed: with an empty
credential store, `session/new` returns either a session or the protocol's
authentication-required error after starting the image CLI.
"""

import json
import os
import selectors
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ADAPTERS = {
    "codex-acp": ("Codex", "codex", "CODEX_PATH", "app-server"),
    "claude-agent-acp": ("Claude Agent", "claude", "CLAUDE_CODE_EXECUTABLE", "stream-json"),
}
STDERR_TAIL_BYTES = 4096
MAX_LINE_BYTES = 1024 * 1024
FAILED = 0


def check(passed, message, detail=""):
    global FAILED
    if passed:
        print(f"  ok    {message}")
    else:
        FAILED += 1
        print(f"  FAIL  {message}{': ' + str(detail)[:300] if detail != '' else ''}")
    return passed


class _RpcChannel:
    """Nonblocking line-delimited JSON-RPC channel with concurrent stderr drain."""

    def __init__(self, process):
        self.process = process
        self.stdout_buf = bytearray()
        self.stderr_tail = bytearray()
        os.set_blocking(process.stdout.fileno(), False)
        os.set_blocking(process.stderr.fileno(), False)
        self.selector = selectors.DefaultSelector()
        self.selector.register(process.stdout, selectors.EVENT_READ, "stdout")
        self.selector.register(process.stderr, selectors.EVENT_READ, "stderr")

    def _read_stderr_once(self):
        try:
            chunk = os.read(self.process.stderr.fileno(), 4096)
        except (BlockingIOError, OSError):
            return False
        if not chunk:
            try:
                self.selector.unregister(self.process.stderr)
            except (KeyError, ValueError):
                pass
            return False
        self.stderr_tail.extend(chunk)
        if len(self.stderr_tail) > STDERR_TAIL_BYTES:
            del self.stderr_tail[:-STDERR_TAIL_BYTES]
        return True

    def _drain_stderr_briefly(self, max_chunks=16):
        for _ in range(max_chunks):
            if not self._read_stderr_once():
                break

    def _pop_line(self):
        newline = self.stdout_buf.find(b"\n")
        if newline < 0:
            return None
        line = bytes(self.stdout_buf[: newline + 1])
        del self.stdout_buf[: newline + 1]
        return line

    def request(self, request_id, method, params, timeout=60.0):
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        self.process.stdin.write((json.dumps(payload) + "\n").encode())
        self.process.stdin.flush()
        deadline = time.monotonic() + timeout
        stdout_eof = False
        while True:
            line = self._pop_line()
            if line is not None:
                if len(line) > MAX_LINE_BYTES:
                    return f"stdout frame exceeded {MAX_LINE_BYTES} bytes during {method}"
                message = json.loads(line.decode("utf-8"))
                if isinstance(message, dict) and message.get("id") == request_id:
                    return message
                if time.monotonic() >= deadline:
                    self._drain_stderr_briefly()
                    err = self.stderr_tail.decode("utf-8", errors="replace").strip()
                    return f"no answer to {method} within {int(timeout)} s: {err}"
                continue
            if len(self.stdout_buf) > MAX_LINE_BYTES:
                return f"stdout frame exceeded {MAX_LINE_BYTES} bytes during {method}"
            if stdout_eof:
                self._drain_stderr_briefly()
                err = self.stderr_tail.decode("utf-8", errors="replace").strip()
                return f"adapter exited during {method}: {err}"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._drain_stderr_briefly()
                err = self.stderr_tail.decode("utf-8", errors="replace").strip()
                return f"no answer to {method} within {int(timeout)} s: {err}"
            events = self.selector.select(timeout=remaining)
            for key, _ in events:
                if key.data == "stderr":
                    self._read_stderr_once()
                else:
                    try:
                        chunk = os.read(self.process.stdout.fileno(), 4096)
                    except BlockingIOError:
                        continue
                    except OSError:
                        stdout_eof = True
                        continue
                    if not chunk:
                        stdout_eof = True
                        try:
                            self.selector.unregister(self.process.stdout)
                        except (KeyError, ValueError):
                            pass
                    else:
                        self.stdout_buf.extend(chunk)

    def close(self):
        self.selector.close()


def _terminate_group(process):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass
        if sig == signal.SIGTERM:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def probe_adapter(command, selector=None, image_cli=None):
    """Run `initialize` and `session/new`. When selector and image_cli are given,
    record CLI arguments via a shim; otherwise exercise the wrapper's default."""
    with tempfile.TemporaryDirectory(prefix="acp-probe-") as tmp:
        tmp_path = Path(tmp)
        codex_home = tmp_path / "codex"
        codex_home.mkdir(mode=0o700)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "CODEX_HOME": str(codex_home),
            "DISABLE_TELEMETRY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        invocation = tmp_path / "cli-arguments"
        if selector and image_cli:
            shim = tmp_path / "image-cli"
            shim.write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$@\" >> {shlex.quote(str(invocation))}\n"
                f"exec {shlex.quote(image_cli)} \"$@\"\n",
                encoding="utf-8",
            )
            shim.chmod(0o755)
            env[selector] = str(shim)

        process = subprocess.Popen(
            [command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            cwd=str(tmp_path),
            env=env,
            start_new_session=True,
        )
        channel = _RpcChannel(process)
        try:
            init = channel.request(
                1,
                "initialize",
                {"protocolVersion": 1, "clientCapabilities": {}},
            )
            if not _init_protocol_ok(init):
                return init, None, []
            session = channel.request(
                2,
                "session/new",
                {"cwd": str(tmp_path), "mcpServers": []},
            )
            args = invocation.read_text(encoding="utf-8").splitlines() if invocation.exists() else []
            return init, session, args
        except (OSError, ValueError) as error:
            err = channel.stderr_tail.decode("utf-8", errors="replace").strip()
            return f"{error}: {err}", None, []
        finally:
            channel.close()
            _terminate_group(process)


def _has_single_response_field(message):
    return (
        isinstance(message, dict)
        and message.get("jsonrpc") == "2.0"
        and (("result" in message) != ("error" in message))
    )


def _init_protocol_ok(init):
    if not _has_single_response_field(init) or "result" not in init:
        return False
    result = init.get("result")
    return (
        isinstance(result, dict)
        and type(result.get("protocolVersion")) is int
        and result.get("protocolVersion") == 1
    )


def _init_agent_ok(init, title, version):
    if not _init_protocol_ok(init):
        return False
    info = init["result"].get("agentInfo")
    return isinstance(info, dict) and info.get("title") == title and info.get("version") == version


def _session_ok(session):
    if not _has_single_response_field(session):
        return False
    if "error" in session:
        error = session.get("error")
        if not isinstance(error, dict):
            return False
        msg = error.get("message")
        return (
            type(error.get("code")) is int
            and error.get("code") == -32000
            and isinstance(msg, str)
            and (msg == "Authentication required" or msg.startswith("Authentication required:"))
        )
    result = session.get("result")
    if not isinstance(result, dict):
        return False
    session_id = result.get("sessionId")
    return isinstance(session_id, str) and bool(session_id)


os.makedirs(os.path.expanduser("~"), exist_ok=True)
manifest = json.load(open("/opt/scidesktop/manifest.d/acp-adapters.json"))
for command, (title, agent, selector, expected_arg) in ADAPTERS.items():
    found = shutil.which(command)
    if not check(found == f"/usr/local/bin/{command}", f"{command} is on the notebook server's PATH", found):
        continue
    image_cli = f"/opt/coding-agents/bin/{agent}"
    check(os.access(image_cli, os.X_OK), f"the {agent} it runs is the image's own")

    # 1. Production path: default wrapper without CODEX_PATH / CLAUDE_CODE_EXECUTABLE.
    default_init, default_session, _ = probe_adapter(command)
    check(
        _init_agent_ok(default_init, title, manifest[command]),
        f"{command} {manifest[command]} answers initialize with default launcher",
        default_init,
    )
    check(
        _session_ok(default_session),
        f"{command} starts a session or requests auth with default launcher",
        default_session,
    )

    # 2. Recording shim: confirm the adapter invokes image_cli with expected_arg.
    shim_init, shim_session, observed_args = probe_adapter(command, selector, image_cli)
    check(
        _init_agent_ok(shim_init, title, manifest[command]) and _session_ok(shim_session),
        f"{command} completes initialize and session/new via {selector}",
        (shim_init, shim_session),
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
