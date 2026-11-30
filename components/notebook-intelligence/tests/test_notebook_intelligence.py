"""Notebook Intelligence (components/notebook-intelligence) loads cleanly, on
the shared session."""
import json
import re

import pytest
from harness.probes import http


@pytest.mark.ports("notebook-intelligence-smoke.sh", "JupyterLab page loads @plmbr/notebook-intelligence")
def test_jupyterlab_page_loads_the_extension(session):
    code, page = http(session, "/lab")
    assert code == "200" and '"name": "@plmbr/notebook-intelligence"' in page, f"HTTP {code}: {page[-500:]}"


@pytest.mark.ports("notebook-intelligence-smoke.sh", "@plmbr/notebook-intelligence labextension enabled OK")
def test_labextension_is_enabled(session):
    """In a home of the test's own: `jupyter` records a migration in the home
    it runs in, and the session's home has no Jupyter settings to list."""
    run = session.sh('home=$(mktemp -d); HOME="${home}" jupyter labextension list 2>&1; rm -rf "${home}"')
    assert re.search("@plmbr/notebook-intelligence .*enabled.*OK", run.stdout), run.stdout


@pytest.mark.ports("notebook-intelligence-smoke.sh", "/notebook-intelligence/capabilities returns valid JSON")
def test_capabilities_are_valid_json(session):
    code, body = http(session, "/notebook-intelligence/capabilities")
    try:
        capabilities = json.loads(body)
    except ValueError:
        capabilities = None
    assert code == "200" and isinstance(capabilities, dict) and capabilities, f"HTTP {code}: {body[:120]}"


@pytest.mark.ports("notebook-intelligence-smoke.sh", "vendored claude_agent_sdk/_bundled binary removed")
def test_vendored_claude_binary_is_removed(session):
    bundled = "/opt/notebook-intelligence/lib/claude_agent_sdk/_bundled"
    assert session.exec("test", "-e", bundled, user=None).returncode != 0, f"{bundled} still present"
