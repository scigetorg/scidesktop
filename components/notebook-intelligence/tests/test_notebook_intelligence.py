"""Notebook Intelligence (components/notebook-intelligence) loads cleanly, in
a session of its own with the notebook server published on a host port, as a
browser reaches it."""
import json
import re
import time
import urllib.error
import urllib.request

import pytest
from harness.session import TOKEN, Session, docker


@pytest.fixture(scope="module")
def nbi(ref):
    """(the session, the notebook server's URL on the host), once Jupyter
    answers there. The session's own home: `jupyter` records a migration in
    it, and the notebook user's settings there are what it lists."""
    s = Session(ref, options=["-p", "127.0.0.1::8888"])
    try:
        s.launch()
        url = f"http://{docker('port', s.name, '8888/tcp').stdout.split()[0]}"
        deadline = time.monotonic() + 120
        while get(url, "/api", token=None)[0] != 200:
            assert time.monotonic() < deadline, f"jupyter did not respond on {url}:\n{s.logs()[-4000:]}"
            time.sleep(1)
        yield s, url
    finally:
        s.remove()


def get(url, path, token=TOKEN):
    """(HTTP status, body) of a GET from the host; status 0 if none came."""
    request = urllib.request.Request(url + path, headers={"Authorization": f"token {token}"} if token else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()
    except (OSError, ValueError):
        return 0, ""


@pytest.mark.ports("notebook-intelligence-smoke.sh", "JupyterLab page loads @plmbr/notebook-intelligence")
def test_jupyterlab_page_loads_the_extension(nbi):
    code, page = get(nbi[1], "/lab")
    assert code == 200 and '"name": "@plmbr/notebook-intelligence"' in page, f"HTTP {code}: {page[-500:]}"


@pytest.mark.ports("notebook-intelligence-smoke.sh", "@plmbr/notebook-intelligence labextension enabled OK")
def test_labextension_is_enabled(nbi):
    run = nbi[0].sh("jupyter labextension list 2>&1")
    assert re.search("@plmbr/notebook-intelligence .*enabled.*OK", run.stdout), run.stdout


@pytest.mark.ports("notebook-intelligence-smoke.sh", "/notebook-intelligence/capabilities returns valid JSON")
def test_capabilities_are_valid_json(nbi):
    code, body = get(nbi[1], "/notebook-intelligence/capabilities")
    try:
        capabilities = json.loads(body)
    except ValueError:
        capabilities = None
    assert code == 200 and isinstance(capabilities, dict) and capabilities, f"HTTP {code}: {body[:120]}"


@pytest.mark.ports("notebook-intelligence-smoke.sh", "vendored claude_agent_sdk/_bundled binary removed")
def test_vendored_claude_binary_is_removed(nbi):
    bundled = "/opt/notebook-intelligence/lib/claude_agent_sdk/_bundled"
    assert nbi[0].exec("test", "-e", bundled, user=None).returncode != 0, f"{bundled} still present"


def test_claude_cli_not_spawned_when_disabled(nbi):
    """Patched NBI must not spawn an idle `claude` CLI subprocess on startup."""
    code, _ = get(nbi[1], "/notebook-intelligence/capabilities")
    assert code == 200
    marker = nbi[0].exec(
        "grep", "-q", "scidesktop-nbi-claude-lazy-connect",
        "/opt/notebook-intelligence/lib/notebook_intelligence/claude.py",
        user=None,
    )
    assert marker.returncode == 0, "claude.py is missing the lazy-connect patch"
    time.sleep(1.0)
    probe = nbi[0].exec("pgrep", "-x", "claude", user=None)
    assert probe.returncode == 1, (
        f"expected no idle claude process (pgrep rc=1), got rc={probe.returncode}: {probe.stdout}"
    )
