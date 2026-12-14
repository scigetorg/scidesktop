"""Exercise the same native agy ACP handshake in the assembled image as in the component."""
import uuid
from pathlib import Path

from harness.session import docker

CHECK = Path(__file__).resolve().parents[1] / "test.py"

# T3 Code's server_environment exposes node for Antigravity sign-in without
# putting node on the user's shell PATH.
T3_NODE = """
import pathlib, shutil, sys
sys.path.insert(0, "/opt/t3-code/lib")
import t3_code_serve
env = t3_code_serve.server_environment(pathlib.Path("/tmp/t3-test"))
node_in_t3 = shutil.which("node", path=env.get("PATH", ""))
assert node_in_t3 == "/opt/code-server/lib/node", node_in_t3
assert shutil.which("node") is None
"""

def test_t3_node(session):
    run = session.exec("/opt/conda/bin/python", "-", user=None, input=T3_NODE)
    assert run.returncode == 0, run.stdout + run.stderr


def test_antigravity_acp_answers_initialize(ref):
    """With the image's Python as the entrypoint, as the image's own user."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    try:
        run = docker("run", "--rm", "-i", "--name", name, "--entrypoint", "/opt/conda/bin/python", ref, "-",
                     input=CHECK.read_text(), check=False, timeout=300)
    finally:
        docker("rm", "-f", name, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
