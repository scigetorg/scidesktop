"""code-server (components/code-server) behind the VS Code tile, in a session
of its own under a nested URL with JupyterHub's service prefix, as JupyterHub
serves it. The tile's address is opened the way a browser would, from inside
the container.

Only test_first_request_starts_code_server opens the tile: code-server not
running before it is part of what it checks.
"""
from urllib.parse import urlsplit

import pytest
from harness.probes import http
from harness.session import Session

BASE_URL = "/user/code-server-smoke/"
RUNNING = 'pgrep -u jovyan -f "^/opt/code-server/lib/node /opt/code-server"'

# Each process started from /opt/code-server, and the TCP ports it listens on,
# matched by socket inode, so other services of the session (ai-ready's
# PostgreSQL, Airflow and MLflow) cannot race the check.
LISTENERS = r"""
import glob, os
listen_inodes = {}
for path in ("/proc/net/tcp", "/proc/net/tcp6"):
    with open(path) as f:
        for line in f.readlines()[1:]:
            parts = line.split()
            if parts[3] == "0A":
                listen_inodes[parts[9]] = int(parts[1].split(":")[1], 16)
pids = 0
found = []
self_pid = os.getpid()
for pid_dir in glob.glob("/proc/[0-9]*"):
    if int(os.path.basename(pid_dir)) == self_pid:
        continue
    try:
        argv = open(os.path.join(pid_dir, "cmdline"), "rb").read().split(b"\x00")
    except OSError:
        continue
    if not any(a.startswith(b"/opt/code-server") for a in argv[:2]):
        continue
    try:
        fd_entries = os.listdir(os.path.join(pid_dir, "fd"))
    except OSError:
        continue
    pids += 1
    for fd_name in fd_entries:
        try:
            target = os.readlink(os.path.join(pid_dir, "fd", fd_name))
        except OSError:
            continue
        if target.startswith("socket:[") and target.endswith("]"):
            inode = target[8:-1]
            if inode in listen_inodes:
                found.append(str(listen_inodes[inode]))
print(f"OK {pids} " + ",".join(sorted(set(found))))
"""


@pytest.fixture(scope="module")
def code_server(ref):
    s = Session(ref, shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        yield s.run(timeout=120)
    finally:
        s.remove()


def refused(code, target):
    """Refused by the notebook server: 401, 403, or a redirect to its own
    login page."""
    return code in ("401", "403") or (
        code == "302" and urlsplit(target)[:3] == ("http", "127.0.0.1:8888", f"{BASE_URL}login"))


def running(s):
    return s.sh(RUNNING, user=None, login=False).returncode == 0


@pytest.mark.ports("code-server-smoke.sh", "the VS Code tile is in the launcher", "the tile has its icon")
def test_tile_and_icon(code_server):
    code, body = http(code_server, "/server-proxy/servers-info", user=None)
    assert code == "200" and '"name": "vscode"' in body, f"servers-info: HTTP {code}: {body[-500:]}"
    code, body = http(code_server, "/server-proxy/icon/vscode", user=None)
    assert code == "200" and "<svg" in body, f"the tile's icon: HTTP {code}: {body[:200]}"


@pytest.mark.ports("code-server-smoke.sh", "code-server does not run before the tile is opened",
                   "the first request opens the editor", "code-server answers through the proxy",
                   "code-server runs as the notebook user",
                   "code-server opens no TCP port (${cs_pids} code-server PID(s) inspected)")
def test_first_request_starts_code_server(code_server):
    """In order: nothing runs until the tile is opened; the first request
    starts code-server and is answered by the editor, not by an error from a
    server still starting; code-server listens on no TCP port."""
    assert not running(code_server), "code-server runs before the tile is opened"
    code, body = http(code_server, "/vscode/", "-L", timeout=90, user=None)
    assert code == "200" and "vscode-workbench-web-configuration" in body, \
        f"the first request opens the editor (HTTP {code}): {body[-500:]}"
    code, body = http(code_server, "/vscode/healthz", user=None)
    assert code == "200" and '"status"' in body, f"code-server through the proxy: HTTP {code}: {body[-500:]}"
    assert running(code_server), "no code-server process of the notebook user"
    probe = code_server.exec("/opt/conda/bin/python", "-c", LISTENERS, user=None).stdout.split()
    assert len(probe) == 2 and probe[0] == "OK" and int(probe[1]) >= 1, \
        f"code-server opens no TCP port (probe: {' '.join(probe) or 'FAIL'})"


@pytest.mark.ports("code-server-smoke.sh", "a request without the login is refused (HTTP ${code})")
def test_editor_needs_the_login(code_server):
    """A redirect is to the notebook server's login: code-server's own
    redirect (to its folder) means the request reached it."""
    answer = code_server.exec("curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
                              f"http://127.0.0.1:8888{BASE_URL}vscode/", user=None).stdout.split()
    assert refused(*(answer + ["", ""])[:2]), f"a request without the login: HTTP {' '.join(answer)}"


@pytest.mark.ports("code-server-smoke.sh", "a new home gets code-server's settings")
def test_new_home_gets_settings(code_server):
    assert code_server.sh('[ -s "${HOME}/.local/share/code-server/User/settings.json" ]',
                          user=None, login=False).returncode == 0, "no code-server settings in the new home"
