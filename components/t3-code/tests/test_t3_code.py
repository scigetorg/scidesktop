"""T3 Code (components/t3-code) in a session on a home volume, under a nested
URL as JupyterHub serves it. The checks of T3 Code through the notebook server
are in test/t3-code-check.py, which the component's build runs too; they run
before and after a stop, and what the first run created must survive it.
Nothing here talks to a model provider.

The checks are steps of one test, in order, on a container of its own: T3
Code waiting for its first request is only true before the first run, and
the stop ends the session the later steps check.
"""
import re
import uuid
from pathlib import Path

import pytest
from harness.probes import external_ports
from harness.session import TOKEN, Session, defer_sigterm, docker

CHECK = Path(__file__).resolve().parents[3] / "test" / "t3-code-check.py"
BASE_URL = "/user/t3-code-smoke/"
STATE = "${HOME}/.t3/userdata"
# Prints the PID of the T3 server the notebook user runs, if there is one.
T3_PID = 'pgrep -u jovyan -f "^/opt/t3-code/app/t3 serve "'


@pytest.fixture
def t3(ref):
    """The session, its home a Docker volume of its own."""
    volume = f"sdtest-home-{uuid.uuid4().hex[:8]}"
    s = Session(ref, shm_size="2g", volumes=[f"{volume}:/home/jovyan"], base_url=BASE_URL,
                env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        docker("volume", "create", volume)
        yield s.run()
    finally:
        with defer_sigterm():
            s.remove()
            docker("volume", "rm", "-f", volume, check=False)


def in_session(s, script):
    """A bash script as the container's own user; whether it exited 0, and what it printed."""
    run = s.sh(script, user=None, login=False)
    return run.returncode == 0, run.stdout.strip()


def session_checks(s, when):
    """Through the notebook server, as a browser behind the Hub would reach it:
    Jupyter's Python has the websocket client."""
    run = s.exec("/opt/conda/bin/python", "-", f"http://127.0.0.1:8888{BASE_URL}", TOKEN, user=None,
                 input=CHECK.read_text())
    assert run.returncode == 0, f"session checks ({when}):\n{run.stdout}{run.stderr}"


def first_session(s):
    assert not in_session(s, T3_PID)[0], "T3 Code started before its first request"
    session_checks(s, "first")
    assert in_session(s, T3_PID)[1], "no T3 Code process of the notebook user"
    external = external_ports(s, user=None)
    assert external == "8888", f"only 8888 listens externally (got: {external or 'none'})"
    assert in_session(s, f"""[ -s {STATE}/statev2.sqlite ] && [ -s {STATE}/settings.json ] \\
        && [ "$(stat -c %a ${{HOME}}/.t3)" = 700 ] \\
        && [ "$(stat -c %a ${{HOME}}/.t3/jupyter-proxy-session.json)" = 600 ]""")[0], \
        "T3 Code keeps its state in the home, private to the user"


SEEDS_CODING_AGENTS = """
import json, pathlib
s = json.loads((pathlib.Path.home() / ".t3/userdata/settings.json").read_text())
pi = s.get("providerInstances", {})
assert pi.get("codex", {}).get("config", {}).get("binaryPath") == "/opt/coding-agents/bin/codex", pi
assert pi.get("codex", {}).get("config", {}).get("setupMode") == "existing", pi
assert pi.get("opencode", {}).get("enabled") is True, pi
assert pi.get("opencode", {}).get("config", {}).get("binaryPath") == "/opt/coding-agents/bin/opencode", pi
"""

SEEDS_ANTIGRAVITY = """
import json, pathlib
s = json.loads((pathlib.Path.home() / ".t3/userdata/settings.json").read_text())
pi = s.get("providerInstances", {})
assert pi.get("antigravity") == {"driver": "antigravity", "enabled": True}, pi
"""


def seeded_providers(s):
    """The bundled agents T3 Code is set up for, where the image has them."""
    if in_session(s, "test -r /opt/scidesktop/manifest.d/coding-agents.json")[0]:
        assert in_session(s, "test -r /etc/scidesktop/t3-code/settings.d/20-coding-agents.json")[0], \
            "no /etc/scidesktop/t3-code/settings.d/20-coding-agents.json"
        run = s.exec("/opt/conda/bin/python", "-c", SEEDS_CODING_AGENTS, user=None)
        assert run.returncode == 0, f"T3 Code seeds bundled Codex and OpenCode: {run.stderr}"
    if in_session(s, "test -r /opt/scidesktop/manifest.d/antigravity-acp.json")[0]:
        run = s.exec("/opt/conda/bin/python", "-c", SEEDS_ANTIGRAVITY, user=None)
        assert run.returncode == 0, f"T3 Code turns on the bundled Antigravity provider: {run.stderr}"


def clean_stop(s):
    """A stop ends T3 Code cleanly: it removes its runtime file and closes its
    database. The grace period is the one the AI Ready images need."""
    code = s.stop(grace=40)
    log = s.logs()
    assert code == 0, f"the session stops on request (exit code {code})"
    assert not re.search(r"Pairing URL|pair#token", log), "T3's pairing token is in the container log"
    # T3's client puts a WebSocket ticket in the URL, and the proxy logs the
    # URLs it connects to: the log names the connection, not the ticket.
    assert "wsTicket=[redacted]" in log and not re.search(r"wsTicket=[^\[]", log), \
        "T3's WebSocket tickets are in the container log, or no connection is"
    s.start()
    assert in_session(s, f"[ ! -e {STATE}/server-runtime.json ] && [ ! -e {STATE}/statev2.sqlite-wal ]")[0], \
        "T3 Code did not shut down cleanly when the container stopped"


@pytest.mark.ports("t3-code-smoke.sh",
                   "T3 Code waits for its first request",
                   "T3 Code runs as the notebook user",
                   "only 8888 listens externally",
                   "T3 Code keeps its state in the home, private to the user",
                   "T3 Code seeds bundled Codex (existing CLI mode) and OpenCode",
                   "T3 Code turns on the bundled Antigravity provider",
                   "the session stops on request",
                   "T3's pairing token stays out of the container log",
                   "T3's WebSocket tickets stay out of the container log",
                   "T3 Code shut down cleanly when the container stopped",
                   "the restarted session is the same T3 environment",
                   "the proxy's earlier T3 session was revoked")
def test_t3_code_session(t3):
    """In order: T3 Code waits for its first request, then serves; its state
    survives a clean stop, and the restarted session is the same T3
    environment with the proxy's earlier T3 session revoked."""
    first_session(t3)
    seeded_providers(t3)
    environment = in_session(t3, f"cat {STATE}/environment-id")[1]
    clean_stop(t3)
    session_checks(t3, "again")
    assert environment and in_session(t3, f"cat {STATE}/environment-id")[1] == environment, \
        "the restarted session is not the same T3 environment"
    sessions = in_session(t3, "t3 auth session list --json")[1].count('"sessionId"')
    assert sessions == 1, f"the proxy's earlier T3 session was not revoked ({sessions} sessions)"
