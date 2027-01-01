"""code-server (components/code-server) behind the VS Code tile, in a session
of its own under a nested URL with JupyterHub's service prefix, as JupyterHub
serves it. The tile's address is opened the way a browser would, from inside
the container.

Only test_first_request_starts_code_server opens the tile: code-server not
running before it is part of what it checks.
"""
import json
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


def test_tile_and_icon(code_server):
    code, body = http(code_server, "/server-proxy/servers-info", user=None)
    assert code == "200" and '"name": "vscode"' in body, f"servers-info: HTTP {code}: {body[-500:]}"
    code, body = http(code_server, "/server-proxy/icon/vscode", user=None)
    assert code == "200" and "<svg" in body, f"the tile's icon: HTTP {code}: {body[:200]}"


def test_first_request_starts_code_server(code_server):
    """In order: nothing runs until the tile is opened; the first request
    starts code-server and is answered by the editor, not by an error from a
    server still starting; Coder's promo override is off while Workspace Trust
    stays on; code-server listens on no TCP port."""
    assert not running(code_server), "code-server runs before the tile is opened"
    code, body = http(code_server, "/vscode/", "-L", timeout=90, user=None)
    assert code == "200" and "vscode-workbench-web-configuration" in body, \
        f"the first request opens the editor (HTTP {code}): {body[-500:]}"
    assert "isEnabledCoderGettingStarted&quot;:false" in body, \
        "Coder getting-started promotional override must be disabled"
    assert "enableWorkspaceTrust&quot;:true" in body, \
        "VS Code Workspace Trust must remain enabled"
    code, body = http(code_server, "/vscode/healthz", user=None)
    assert code == "200" and '"status"' in body, f"code-server through the proxy: HTTP {code}: {body[-500:]}"
    assert running(code_server), "no code-server process of the notebook user"
    cmdline = code_server.sh(
        'pgrep -u jovyan -af "^/opt/code-server/lib/node /opt/code-server"',
        user=None, login=False,
    ).stdout
    assert "--disable-getting-started-override" in cmdline, cmdline
    assert "--disable-workspace-trust" not in cmdline, cmdline
    probe = code_server.exec("/opt/conda/bin/python", "-c", LISTENERS, user=None).stdout.split()
    assert len(probe) == 2 and probe[0] == "OK" and int(probe[1]) >= 1, \
        f"code-server opens no TCP port (probe: {' '.join(probe) or 'FAIL'})"


def test_editor_needs_the_login(code_server):
    """A redirect is to the notebook server's login: code-server's own
    redirect (to its folder) means the request reached it."""
    answer = code_server.exec("curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
                              f"http://127.0.0.1:8888{BASE_URL}vscode/", user=None).stdout.split()
    assert refused(*(answer + ["", ""])[:2]), f"a request without the login: HTTP {' '.join(answer)}"


def test_new_home_gets_settings(code_server):
    raw = code_server.sh(
        'cat "${HOME}/.local/share/code-server/User/settings.json"',
        user=None, login=False,
    )
    assert raw.returncode == 0 and raw.stdout.strip(), "no code-server settings in the new home"
    settings = json.loads(raw.stdout)
    assert settings.get("chat.disableAIFeatures") is True, settings
    assert settings.get("chat.defaultToCopilotHarness") is False, settings
    assert settings.get("chat.editor.preferCopilotHarness") is False, settings
    assert settings.get("workbench.startupEditor") == "none", settings
    assert settings.get("workbench.secondarySideBar.defaultVisibility") == "hidden", settings
    assert settings.get("workbench.welcomePage.walkthroughs.openOnInstall") is False, settings
    assert settings.get("workbench.welcomePage.experimentalOnboarding") is False, settings
    assert not any(k.startswith("security.workspace.trust") for k in settings), settings
    assert "/home/jovyan" not in raw.stdout, "default settings must not globally trust /home/jovyan"
    excludes = settings.get("files.exclude", {})
    for hidden in ("**/.ipynb_checkpoints", "**/.cache", "**/.local", "**/.vscode-oss-shared"):
        assert excludes.get(hidden) is True, (hidden, excludes)
    for kept in (".gitignore", ".env", ".bashrc", ".profile", ".config", ".ssh"):
        assert not any(kept in pat for pat in excludes), (kept, excludes)
    marker = code_server.sh(
        'test -f "${HOME}/.local/share/code-server/User/.scidesktop-defaults-v1"',
        user=None, login=False,
    )
    assert marker.returncode == 0, "migration marker missing in new home"


def test_root_hook_seeds_settings_as_the_notebook_user(code_server):
    code_server.out(r"""
set -euo pipefail
export XDG_DATA_HOME
XDG_DATA_HOME="$(mktemp -d)"
trap 'rm -rf "${XDG_DATA_HOME}"' EXIT
chown "${NB_USER}" "${XDG_DATA_HOME}"
/usr/local/bin/before-notebook.d/26-code-server
for file in settings.json .scidesktop-defaults-v1; do
    test "$(stat -c %U "${XDG_DATA_HOME}/code-server/User/${file}")" = "${NB_USER}"
done
""", user="0", login=False)


def test_returning_user_settings_migration(code_server):
    """On startup an existing home gets missing defaults once, preserving later edits."""
    script = r"""
set -euo pipefail
tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT
mkdir -p "${tmp}/.local/share/code-server/User"
cat > "${tmp}/.local/share/code-server/User/settings.json" <<'EOF'
{
    "update.mode": "none",
    "extensions.autoUpdate": false,
    "remote.autoForwardPorts": false,
    "remote.restoreForwardedPorts": false,
    "terminal.integrated.inheritEnv": true
}
EOF
# The installed launcher must ignore user modules during migration.
echo 'raise RuntimeError("imported json from PYTHONPATH")' > "${tmp}/json.py"
HOME="${tmp}" XDG_DATA_HOME="" PYTHONPATH="${tmp}" /usr/local/bin/before-notebook.d/26-code-server
test -f "${tmp}/.local/share/code-server/User/.scidesktop-defaults-v1"
/opt/conda/bin/python3 -I - "${tmp}/.local/share/code-server/User/settings.json" <<'PY'
import json, sys
p = sys.argv[1]
with open(p, encoding="utf-8") as f:
    data = json.load(f)
assert data["update.mode"] == "none"
assert data["chat.disableAIFeatures"] is True
assert data["workbench.startupEditor"] == "none"
assert not any(k.startswith("security.workspace.trust") for k in data)
# Simulate user re-enabling Copilot (VS Code deletes chat.disableAIFeatures).
del data["chat.disableAIFeatures"]
with open(p, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4)
PY
HOME="${tmp}" XDG_DATA_HOME="" /usr/local/bin/before-notebook.d/26-code-server
/opt/conda/bin/python3 -I - "${tmp}/.local/share/code-server/User/settings.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data = json.load(f)
assert "chat.disableAIFeatures" not in data, data
PY
"""
    code_server.out(script, login=False)
