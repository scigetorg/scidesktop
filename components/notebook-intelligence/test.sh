#!/bin/bash
set -euo pipefail
export PATH="/opt/conda/bin:${PATH}"

if test -e /opt/notebook-intelligence/lib/claude_agent_sdk/_bundled; then
    echo "vendored claude_agent_sdk/_bundled binary still present" >&2
    exit 1
fi
command -v claude >/dev/null
# Match the server's sys.path order (base /opt/conda first, NBI delta appended).
python -c 'import runpy, sys; sys.path.append("/opt/notebook-intelligence/lib"); sys.argv = ["pip", "check"]; runpy.run_module("pip", run_name="__main__")'
grep -q 'GNU GENERAL PUBLIC LICENSE' /opt/notebook-intelligence/licenses/LICENSE
grep -q 'Version 3' /opt/notebook-intelligence/licenses/LICENSE
grep -q 'modified' /opt/notebook-intelligence/licenses/SOURCE
grep -q 'https://github.com/plmbr/notebook-intelligence/tree/v' /opt/notebook-intelligence/licenses/SOURCE
test -r /opt/notebook-intelligence/licenses/patch_nbi_claude.py
test -r /opt/notebook-intelligence/licenses/patch_nbi_tokenizer.py
test -r /opt/notebook-intelligence/licenses/patch_nbi_unconfigured.py
grep -q 'scidesktop-nbi-claude-lazy-connect' /opt/notebook-intelligence/lib/notebook_intelligence/claude.py
grep -q 'scidesktop-nbi-lazy-tokenizer' /opt/notebook-intelligence/lib/notebook_intelligence/extension.py
grep -q 'scidesktop-nbi-idle-defaults' /opt/notebook-intelligence/lib/notebook_intelligence/config.py
grep -q 'scidesktop-nbi-quiet-ollama-probe' /opt/notebook-intelligence/lib/notebook_intelligence/llm_providers/ollama_llm_provider.py
test ! -e /opt/notebook-intelligence/lib/litellm/proxy/_experimental/out
test ! -e /opt/notebook-intelligence/lib/litellm/proxy/swagger
python - <<'PY'
import pathlib, sys
sys.path.append("/opt/notebook-intelligence/lib")
pycs = list(pathlib.Path("/opt/notebook-intelligence/lib").rglob("*.pyc"))
assert len(pycs) >= 80, f"expected pre-compiled startup .pyc files, found {len(pycs)}"
import litellm
resp = litellm.completion(
    model="gpt-4o",
    messages=[{"role": "user", "content": "hi"}],
    mock_response="ok",
)
assert resp.choices[0].message.content == "ok", resp
PY
python - <<'PY'
import sys
from types import SimpleNamespace

sys.path.append("/opt/notebook-intelligence/lib")
from notebook_intelligence.claude import ClaudeCodeClient

calls = []
orig = ClaudeCodeClient.connect_in_background
ClaudeCodeClient.connect_in_background = lambda self: calls.append(1)
try:
    for cfg in ({}, {"enabled": False}):
        host = SimpleNamespace(
            websocket_connector=None,
            nbi_config=SimpleNamespace(claude_settings=cfg),
        )
        ClaudeCodeClient(host, None)
    assert calls == [], f"expected no connect when disabled, got {calls}"

    enabled_host = SimpleNamespace(
        websocket_connector=None,
        nbi_config=SimpleNamespace(claude_settings={"enabled": True}),
    )
    ClaudeCodeClient(enabled_host, None)
    assert calls == [1], f"expected one connect when enabled, got {calls}"
finally:
    ClaudeCodeClient.connect_in_background = orig
PY
python - <<'PY'
import json, logging, os, pathlib, sys, tempfile
from unittest.mock import patch

sys.path.append("/opt/notebook-intelligence/lib")
from notebook_intelligence.config import NBIConfig
from notebook_intelligence.llm_providers.ollama_llm_provider import OllamaLLMProvider

# Unconfigured workspaces stay quietly idle (none) while user opt-in still works.
with tempfile.TemporaryDirectory() as home:
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = home
    try:
        cfg = NBIConfig()
        assert cfg.chat_model == {"provider": "none", "model": "none"}, cfg.chat_model
        assert cfg.inline_completion_model == {"provider": "none", "model": "none"}, cfg.inline_completion_model
        assert cfg.using_github_copilot_service is False

        user_cfg = pathlib.Path(home) / ".jupyter" / "nbi" / "config.json"
        user_cfg.parent.mkdir(parents=True, exist_ok=True)
        user_cfg.write_text(json.dumps({
            "chat_model": {"provider": "openai-compatible", "model": "gpt-4o"},
            "inline_completion_model": {"provider": "github-copilot", "model": "gpt-4o-copilot"},
        }))
        cfg.load()
        assert cfg.chat_model == {"provider": "openai-compatible", "model": "gpt-4o"}, cfg.chat_model
        assert cfg.inline_completion_model == {"provider": "github-copilot", "model": "gpt-4o-copilot"}, cfg.inline_completion_model
        assert cfg.using_github_copilot_service is True
    finally:
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home

# Unreachable local Ollama logs at DEBUG, not WARNING.
import ollama
records = []
class _Capture(logging.Handler):
    def emit(self, record):
        records.append((record.levelno, record.getMessage()))
logger = logging.getLogger("notebook_intelligence.llm_providers.ollama_llm_provider")
handler = _Capture()
logger.addHandler(handler)
orig_level = logger.level
logger.setLevel(logging.DEBUG)
try:
    class _BrokenClient:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def list(self): raise ConnectionError("Failed to connect to Ollama")
    with patch.object(ollama, "Client", _BrokenClient):
        OllamaLLMProvider().update_chat_model_list()
    assert not any(lvl >= logging.WARNING for lvl, _ in records), records
    assert any(lvl == logging.DEBUG and "Ollama" in msg for lvl, msg in records), records
finally:
    logger.removeHandler(handler)
    logger.setLevel(orig_level)
PY
labs=$(jupyter labextension list 2>&1)
grep -q '@plmbr/notebook-intelligence .*enabled.*OK' <<<"${labs}"
cfg=$(jupyter server --show-config 2>/dev/null)
grep -q "'notebook_intelligence': True" <<<"${cfg}"

python - <<'PY'
import json, os, socket, subprocess, tempfile, time, urllib.request

with tempfile.TemporaryDirectory() as home, tempfile.TemporaryFile(mode="w+") as log:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    env = {**os.environ, "HOME": home}
    proc = subprocess.Popen(
        [
            "jupyter", "server", "--no-browser", "--ip=127.0.0.1", f"--port={port}",
            "--ServerApp.port_retries=0", "--MCPExtensionApp.mcp_port=0",
            "--IdentityProvider.token=nbi-test", "--ServerApp.open_browser=False",
            f"--ServerApp.root_dir={home}",
        ],
        env=env, stdout=log, stderr=subprocess.STDOUT, text=True,
    )
    try:
        url = f"http://127.0.0.1:{port}/notebook-intelligence/capabilities"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                log.seek(0)
                raise RuntimeError(f"jupyter server exited early ({proc.returncode}):\n{log.read()}")
            try:
                req = urllib.request.Request(url, headers={"Authorization": "token nbi-test"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    assert resp.status == 200, resp.status
                    data = json.loads(resp.read().decode())
                    assert isinstance(data, dict) and data, data
                    print("NBI capabilities keys:", sorted(data.keys()))
                    break
            except Exception:
                time.sleep(0.5)
        else:
            log.seek(0)
            raise RuntimeError(f"timed out waiting for {url}\n--- server log ---\n{log.read()}")

        assert data["tour_disabled"] is True, "the welcome tour opens by itself"
        assert data["chat_model"] == {"provider": "none", "model": "none"}, data["chat_model"]
        assert data["inline_completion_model"] == {"provider": "none", "model": "none"}, data["inline_completion_model"]
        assert data["using_github_copilot_service"] is False, data["using_github_copilot_service"]
        provider_ids = {p["id"] for p in data.get("llm_providers", [])}
        assert {"github-copilot", "openai-compatible", "litellm-compatible", "ollama"} <= provider_ids, provider_ids
        log.seek(0)
        startup_log = log.read()
        assert "Failed to update supported Ollama models" not in startup_log, startup_log

        # Outside the readiness loop so a regression fails immediately with the
        # child-process details rather than being masked as an HTTP timeout.
        time.sleep(1.0)
        claude_children = []
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                stat_fields = open(f"/proc/{entry}/stat").read().rsplit(")", 1)[1].split()
                if int(stat_fields[1]) != proc.pid:
                    continue
                argv = open(f"/proc/{entry}/cmdline", "rb").read().split(b"\0")
                exe = os.path.basename(argv[0].decode("utf-8", "replace")) if argv else ""
                if exe == "claude":
                    claude_children.append(" ".join(a.decode("utf-8", "replace") for a in argv if a))
            except OSError:
                continue
        assert not claude_children, f"unexpected idle claude child: {claude_children}"
        # Tokenizer warmup must stay deferred until first chat request.
        comms = []
        for tid in os.listdir(f"/proc/{proc.pid}/task"):
            try:
                comms.append(open(f"/proc/{proc.pid}/task/{tid}/comm").read().strip())
            except OSError:
                pass
        assert not any("nbi-tokenizer" in c for c in comms), f"unexpected tokenizer warmup thread: {comms}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
PY
