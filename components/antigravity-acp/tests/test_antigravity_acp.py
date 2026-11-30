"""The Antigravity ACP server (components/antigravity-acp), as T3 Code
resolves and starts it: on PATH beside its harness, at the version T3 Code
expects, and answering the protocol's first message. No message goes to a
model.

The files are checked on the shared session. The server writes to /tmp
whatever its TMPDIR, so it answers in a container of its own.
"""
import uuid

import pytest
from harness.session import docker

# Each check below runs after this, with the image's Python.
PRELUDE = """
import json, os, pathlib, re, select, shutil, subprocess, sys, tempfile, time

manifest = json.loads(pathlib.Path("/opt/scidesktop/manifest.d/antigravity-acp.json").read_text())
version = manifest["antigravity-acp"]
found = shutil.which("agy_acp_server.par")
real_exe = pathlib.Path(found).resolve() if found else None
harness = real_exe.parent / "localharness_external" if found else None
"""

PATH = """
assert found == "/usr/local/bin/agy_acp_server.par", found
assert real_exe == pathlib.Path("/opt/antigravity-acp/agy_acp_server.par"), real_exe
assert os.access(real_exe, os.X_OK) and os.access(harness, os.X_OK)
"""

# T3 Code's embedded ANTIGRAVITY_RELEASE_VERSION matches the bundled binary.
T3_VERSION = """
m = re.search(rb'ANTIGRAVITY_RELEASE_VERSION = "([^"]+)"', pathlib.Path("/opt/t3-code/app/t3").read_bytes())
assert m and m.group(1).decode() == version, f"t3 expects {m.group(1).decode() if m else None}, have {version}"
"""

# T3 Code's server_environment exposes node for Antigravity sign-in without
# putting node on the user's shell PATH.
T3_NODE = """
sys.path.insert(0, "/opt/t3-code/lib")
import t3_code_serve
env = t3_code_serve.server_environment(pathlib.Path("/tmp/t3-test"))
node_in_t3 = shutil.which("node", path=env.get("PATH", ""))
assert node_in_t3 == "/opt/code-server/lib/node", node_in_t3
assert shutil.which("node") is None
"""

# A real ACP initialize handshake, in a home of its own that is removed after.
ACP_INIT = """
with tempfile.TemporaryDirectory(prefix="agy-smoke-") as tmp:
    env = dict(os.environ, HOME=tmp, TMPDIR=tmp, ANTIGRAVITY_HARNESS_PATH=str(harness))
    proc = subprocess.Popen(
        [str(real_exe), "--uid="],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=tmp, env=env,
    )
    try:
        req = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": 1, "clientInfo": {"name": "smoke", "version": "0.0.0"}, "clientCapabilities": {}},
        }
        proc.stdin.write((json.dumps(req) + "\\n").encode())
        proc.stdin.flush()
        end = time.monotonic() + 60.0
        answer = None
        while time.monotonic() < end:
            ready, _, _ = select.select([proc.stdout], [], [], max(0.1, end - time.monotonic()))
            if not ready:
                break
            line = proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if text.startswith("{"):
                msg = json.loads(text)
                if msg.get("id") == 1:
                    answer = msg
                    break
        assert answer is not None, f"no response rc={proc.poll()} stderr={proc.stderr.read(1000) if proc.poll() is not None else b''}"
        res = answer.get("result") or {}
        info = res.get("agentInfo") or {}
        assert info.get("name") == "antigravity-acp" and info.get("version") == version, answer
        assert any(m.get("id") == "oauth-personal" for m in (res.get("authMethods") or [])), answer
    finally:
        proc.kill()
        proc.wait()
"""


@pytest.mark.parametrize("check", [
    pytest.param(PATH, id="path", marks=pytest.mark.ports(
        "antigravity-acp-smoke.sh", "agy_acp_server.par on PATH resolves alongside localharness_external")),
    pytest.param(T3_VERSION, id="t3-version", marks=pytest.mark.ports(
        "antigravity-acp-smoke.sh", "antigravity-acp version matches T3 Code's embedded release table")),
    pytest.param(T3_NODE, id="t3-node", marks=pytest.mark.ports(
        "antigravity-acp-smoke.sh",
        "T3 Code server environment finds node for Antigravity sign-in without polluting shell PATH")),
])
def test_antigravity_acp_files(session, check):
    """With the image's Python, as the image's own user."""
    run = session.exec("/opt/conda/bin/python", "-", user=None, input=PRELUDE + check)
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.ports("antigravity-acp-smoke.sh", "agy_acp_server.par answers ACP initialize with oauth-personal")
def test_antigravity_acp_answers_initialize(ref):
    """With the image's Python as the entrypoint, as the image's own user."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    try:
        run = docker("run", "--rm", "-i", "--name", name, "--entrypoint", "/opt/conda/bin/python", ref, "-",
                     input=PRELUDE + PATH + ACP_INIT, check=False, timeout=300)
    finally:
        docker("rm", "-f", name, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
