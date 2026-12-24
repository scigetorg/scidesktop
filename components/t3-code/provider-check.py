"""Run installed SciGent providers offline, with the normal launcher and a local Responses API."""
import http.server
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid

import websocket

import t3_code_serve as serve


class Responses(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        results = [item["output"] for item in request["input"] if item.get("type") == "custom_tool_call_output"]
        if not results:
            # Codex runs this script in its separate codex-code-mode-host program.
            self.reply({"type": "custom_tool_call", "id": "ctc_local", "call_id": "call_local", "name": "exec",
                        "status": "completed", "input": 'text("TOOL_" + (40 + 2))'})
            return
        if "TOOL_42" not in json.dumps(results[-1]):
            print("Codex tool call failed:", results[-1], file=sys.stderr, flush=True)
            self.send_error(400, "tool call failed")
            return
        message = {"type": "message", "id": "msg_local", "role": "assistant", "status": "completed",
                   "content": [{"type": "output_text", "text": "CODEX_OK", "annotations": []}]}
        self.reply(message, [
            {"type": "response.output_item.added", "output_index": 0,
             "item": {**message, "status": "in_progress", "content": []}},
            {"type": "response.output_text.delta", "item_id": message["id"], "output_index": 0,
             "content_index": 0, "delta": "CODEX_OK"},
        ])

    def reply(self, item, progress=()):
        events = [
            {"type": "response.created", "response": {"id": "resp_local", "status": "in_progress", "output": []}},
            *progress,
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": "resp_local", "status": "completed",
             "output": [item], "usage": {"input_tokens": 42, "output_tokens": 4, "total_tokens": 46}}},
        ]
        data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def call(ws, method, *, timeout=60, **payload):
    request_id = str(uuid.uuid4())
    deadline = time.monotonic() + timeout
    ws.send(json.dumps({"_tag": "Request", "id": request_id, "tag": method, "payload": payload, "headers": []}))
    while True:
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"{method} timed out"
        ws.settimeout(remaining)
        msg = json.loads(ws.recv())
        if msg["_tag"] == "Ping":
            ws.send(json.dumps({"_tag": "Pong"}))
        if msg.get("requestId") == request_id:
            assert msg["exit"]["_tag"] == "Success", method
            return msg["exit"].get("value")


def provider(ws, name, **options):
    # A fresh profile checks for updates even on sites with no Internet access.
    result = call(ws, "server.refreshProviders", timeout=30, instanceId=name,
                  refreshModels=name == "codex", **options)
    return next(p for p in result["providers"] if p["instanceId"] == name)


def check_turn(ws, home, profile):
    config = call(ws, "server.getConfig")["settings"]
    mode = config["defaultRuntimeMode"]
    assert mode == "auto-accept-edits", mode
    assert config["enableProviderUpdateChecks"] is (profile != "legacy")
    assert config["providerInstances"]["codex"]["config"]["setupMode"] == "existing"
    codex = provider(ws, "codex")
    assert codex["status"] == "ready", codex["status"]
    project, thread = str(uuid.uuid4()), str(uuid.uuid4())
    call(ws, "projects.mutate", type="project.create", commandId=str(uuid.uuid4()), projectId=project,
         title="Provider test", workspaceRoot=str(home))
    call(ws, "orchestration.launchThread", commandId=str(uuid.uuid4()), threadId=thread, projectId=project,
         title="Codex test", generateTitle=False, runtimeMode=mode, interactionMode="default",
         modelSelection={"instanceId": "codex", "model": codex["models"][0]["slug"]},
         workspaceStrategy={"type": "root"}, initialMessage={"text": "Reply with CODEX_OK.", "attachments": []})
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        view = call(ws, "orchestration.getThreadProjection", threadId=thread)
        runs = view["runs"]
        if runs:
            assert runs[-1]["status"] != "failed", "Codex turn failed"
            if runs[-1]["status"] == "completed" and any(
                item["type"] == "assistant_message" and item["text"] == "CODEX_OK" for item in view["turnItems"]
            ):
                return
        time.sleep(0.2)
    raise AssertionError("Codex did not complete a local turn")


def check_claude_sign_in(ws):
    """A browser on another machine must get Claude's sign-in link and a field for the code."""
    subscription, start = str(uuid.uuid4()), str(uuid.uuid4())
    ws.send(json.dumps({"_tag": "Request", "id": subscription, "tag": "provider.auth.subscribe",
                        "payload": {"instanceId": "claudeAgent"}, "headers": []}))
    ws.send(json.dumps({"_tag": "Request", "id": start, "tag": "provider.auth.start",
                        "payload": {"instanceId": "claudeAgent", "methodId": "claudeai",
                                    "callbackMode": "client"}, "headers": []}))
    deadline = time.monotonic() + 60
    state = {}
    while state.get("phase") != "waiting":
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"Claude sign-in stopped at: {state.get('message')}"
        ws.settimeout(remaining)
        try:
            msg = json.loads(ws.recv())
        except websocket.WebSocketTimeoutException:
            continue
        if msg["_tag"] == "Ping":
            ws.send(json.dumps({"_tag": "Pong"}))
        if msg.get("requestId") == start:
            assert msg["exit"]["_tag"] == "Success", "Claude sign-in did not start"
        if msg.get("requestId") == subscription:
            assert msg["_tag"] == "Chunk", "Claude sign-in subscription ended"
            ws.send(json.dumps({"_tag": "Ack", "requestId": subscription}))
            state = msg["values"][-1]
            assert state["phase"] in ("idle", "starting", "waiting"), state["message"]
    # The adapter opens only this exact page outside JupyterLab's sandbox.
    address = state["interaction"]["url"].split("?")[0]
    assert address == "https://claude.com/cai/oauth/authorize", f"unexpected sign-in address: {address}"
    assert state["interaction"]["acceptsCallback"], "no field for the sign-in code"
    call(ws, "provider.auth.cancel", instanceId="claudeAgent", flowId=state["flowId"])
    print("Claude sign-in shows its link and code field")


def probe(home, endpoint, profile):
    codex = home / ".codex"
    codex.mkdir()
    (codex / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": "sk-local-fixture-only"}))
    defaults = Path("/etc/scidesktop/home-defaults/.codex/config.toml").read_text()
    (codex / "config.toml").write_text(
        'model_provider = "local_test"\n' + defaults +
        '\n[model_providers.local_test]\nname = "Test"\nwire_api = "responses"\n'
        f'requires_openai_auth = true\nbase_url = "{endpoint}"\n'
    )
    base = home / ".t3"
    # Seed a profile with explicit preferences separately, so the turn below
    # exercises T3's defaults without ever replacing the user's choices.
    custom = home / "custom"
    custom_settings = custom / "userdata/settings.json"
    custom_settings.parent.mkdir(parents=True)
    choices = {"defaultRuntimeMode": "approval-required", "enableProviderUpdateChecks": False,
               "providerInstances": {"antigravity": {"driver": "antigravity", "enabled": False}}}
    custom_settings.write_text(json.dumps(choices))
    serve.apply_settings_defaults(custom)
    kept = json.loads(custom_settings.read_text())
    assert kept["defaultRuntimeMode"] == "approval-required" and not kept["enableProviderUpdateChecks"]
    assert kept["providerInstances"]["antigravity"] == choices["providerInstances"]["antigravity"]
    if profile == "legacy":
        settings = {"enableProviderUpdateChecks": False,
                    "providers": {"codex": {"binaryPath": "/opt/coding-agents/bin/codex"}}}
        (base / "userdata").mkdir(parents=True)
        (base / "userdata/settings.json").write_text(json.dumps(settings))
    elif profile == "neurodesktop":
        settings = {
            "providerInstances": {
                "codex": {"driver": "codex", "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/codex"}},
                "claudeAgent": {"driver": "claudeAgent", "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/claude"}},
                "opencode": {"driver": "opencode", "enabled": True, "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/opencode"}},
                "antigravity": {"driver": "antigravity", "enabled": True, "config": {"binaryPath": "/opt/antigravity-acp/agy_acp_server.par"}},
            }
        }
        (base / "userdata").mkdir(parents=True)
        (base / "userdata/settings.json").write_text(json.dumps(settings))
    scratch = home / "scratch"
    scratch.mkdir()
    env = dict(HOME=str(home), PATH=os.environ["PATH"], SHELL="/bin/bash", TMPDIR=str(scratch),
               CODEX_HOME=str(codex), OPENAI_BASE_URL=endpoint)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable, serve.__file__, str(port)], cwd=home, env=env, start_new_session=True)
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            assert proc.poll() is None, "T3 exited before startup"
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/.well-known/t3/environment", timeout=1) as f:
                    protocol = json.load(f)["orchestrationProtocolVersion"]
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError("T3 did not start")
        token = json.loads((base / serve.SESSION_FILE).read_text())["token"]
        ws = websocket.create_connection(f"ws://127.0.0.1:{port}/ws?orchestrationProtocol={protocol}",
                                         header={"Authorization": f"Bearer {token}"}, timeout=60)
        try:
            check_turn(ws, home, profile)
            if profile != "legacy":
                for name in ("claudeAgent", "opencode", "antigravity"):
                    agent = provider(ws, name)
                    # T3 caches a missing version when either agy probe exceeds
                    # five seconds. A fresh workspace scan clears that cache.
                    for _ in range(3):
                        if not (name == "antigravity" and agent["enabled"] and agent["installed"]
                                and agent["status"] == "warning" and agent["version"] is None):
                            break
                        print("Retrying Antigravity version discovery with a fresh workspace scan", flush=True)
                        agent = provider(ws, name, cwd=str(home), fresh=True)
                    assert agent["enabled"] and agent["installed"] and agent["version"], (name, agent)
                    if name == "claudeAgent":
                        assert agent["setup"]["canAuthenticate"], name
                        assert agent["message"].startswith("Claude Code is not signed in."), agent
                    elif name == "antigravity":
                        assert agent["setup"]["canAuthenticate"], name
                        assert agent["status"] == "warning" and "installed" in agent["message"], agent
                    print(name, agent["version"], "installed")
            if profile == "fresh":
                check_claude_sign_in(ws)
            print("Codex turn completed with", profile, "provider settings")
        finally:
            ws.close()
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


if __name__ == "__main__":
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Responses) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for profile in ("fresh", "legacy", "neurodesktop"):
                with tempfile.TemporaryDirectory() as tmp:
                    probe(Path(tmp), f"http://127.0.0.1:{server.server_port}/v1", profile)
        finally:
            server.shutdown()
