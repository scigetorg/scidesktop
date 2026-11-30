"""T3 Connect (components/t3-connect) in a session under a nested URL, as
JupyterHub serves it: off, behind the login, and silent in the container log.
The page and API checks are in test/t3-connect-check.py, which the
component's build runs too. Nothing here signs in to T3 or contacts its
services.

The checks are steps of one test, in order, on a container of its own:
looking at T3 Connect starts nothing only until T3 Code is opened.

NOT TESTED: LINKING WITH A T3 ACCOUNT AND THE TUNNEL TO T3'S RELAY. THAT NEEDS
A T3 ACCOUNT AND A PERSON TO APPROVE A CODE. The component's test drives the
device authorization with a stand-in for the t3 command.
"""
import re
import time
from pathlib import Path

import pytest
from harness.probes import external_ports, http
from harness.session import TOKEN

CHECK = Path(__file__).resolve().parents[3] / "test" / "t3-connect-check.py"
BASE_URL = "/user/t3-connect-smoke/"
STARTED = 'pgrep -x cloudflared >/dev/null || pgrep -f "^/opt/t3-code/app/t3 serve " >/dev/null'


@pytest.fixture
def connect(new_session):
    return new_session(shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})


def running(s, script):
    return s.sh(script, login=False).returncode == 0


def opened_t3_code_page(s):
    """T3 Code's page, once T3 Code has started and serves it."""
    page = ""
    for _ in range(60):
        page = http(s, "/t3-code/")[1]
        if 'id="root"' in page:
            break
        time.sleep(1)
    return page


@pytest.mark.ports("t3-connect-smoke.sh",
                   "looking at T3 Connect starts nothing",
                   "T3 Code's page has a button to this session's T3 Connect page",
                   "T3 has its relay client, and no link",
                   "T3 Code opens no tunnel while Connect is off",
                   "only 8888 listens beyond loopback",
                   "no pairing token or device code is in the container log")
def test_t3_connect_session(connect):
    """In order: the page and API, which start nothing; then T3 Code opened,
    with a button to the page, its relay client and no tunnel; then only 8888
    beyond loopback and a container log free of pairing tokens."""
    run = connect.exec("/opt/conda/bin/python", "-", f"http://127.0.0.1:8888{BASE_URL}", TOKEN, user=None,
                       input=CHECK.read_text())
    assert run.returncode == 0, f"page and API checks:\n{run.stdout}{run.stderr}"
    assert not running(connect, STARTED), "looking at T3 Connect started cloudflared or T3 Code"

    # T3 Code, once opened, has the relay client and a button to the page,
    # and opens no tunnel: nothing was linked.
    page = opened_t3_code_page(connect)
    assert f'const connect = "{BASE_URL}t3-connect/";' in page, \
        f"no button to this session's T3 Connect page in: {page[-500:]}"
    status = connect.sh("t3 connect status --json").stdout
    compact = re.sub(r"[ \n]", "", status)
    assert re.search(r'"desired":false,"authenticated":false,"linked":false.*"relayClient":\{"status":"available"',
                     compact), f"T3 has its relay client, and no link (got: {status[:200]})"
    time.sleep(10)
    assert not running(connect, "pgrep -x cloudflared >/dev/null"), "T3 Code opened a tunnel while Connect is off"
    external = external_ports(connect, user=None)
    assert external == "8888", f"only 8888 listens beyond loopback (got: {external or 'none'})"

    # Neither T3's pairing token nor a device code is in the container log.
    found = re.search(r"Pairing URL|pair#token|Confirm this code|[A-Z0-9]{4}-[A-Z0-9]{4}\b.*approv", connect.logs())
    assert not found, f"in the container log: {found and found[0]}"
