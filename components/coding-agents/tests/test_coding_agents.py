"""The coding agents (components/coding-agents), as a terminal runs them: a
login shell of the notebook user, after the image's start hooks. Nothing here
talks to a model provider.

The agents write their state to the home and /tmp when they start, so the
session is a container of its own (`docker run --rm`), not the shared one.
"""
import json
import re

import pytest
from harness.probes import http
from harness.session import run_once

SESSION = """
    echo "user=$(id -un)"
    for agent in codex claude opencode; do
        echo "${agent}=$("${agent}" --version 2>/dev/null | head -n 1) at $(readlink -f "$(command -v "${agent}")")"
    done
    for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
        [ -s "${HOME}/${file}" ] && echo "default=${file}"
    done
    cat /opt/scidesktop/manifest.d/coding-agents.json"""

DEFAULTS = (".codex/config.toml", ".claude/settings.json", ".config/opencode/opencode.json")


@pytest.fixture(scope="module")
def printed(ref):
    """What the session printed: its lines, and the component's manifest entry."""
    run = run_once(ref, SESSION)
    lines = run.stdout.splitlines()
    # Only the entry's own line: a service that starts late can print after it.
    return lines, json.loads(next((line for line in lines if line.startswith("{")), "{}"))


def test_session_runs_as_the_notebook_user(printed):
    lines, _ = printed
    assert "user=jovyan" in lines, lines


@pytest.mark.parametrize("agent, entry, line", [
    ("codex", "codex", "codex=codex-cli {} at /opt/coding-agents/bin/codex"),
    ("claude", "claude-code", "claude={} (Claude Code) at /opt/coding-agents/bin/claude"),
    ("opencode", "opencode", "opencode=opencode v{} at /opt/coding-agents/bin/opencode"),
])
def test_agent_runs_at_its_manifest_version(printed, agent, entry, line):
    lines, manifest = printed
    assert entry in manifest, f"no {entry} in the manifest entry: {manifest}"
    assert line.format(manifest[entry]) in lines, lines


@pytest.mark.parametrize("file", DEFAULTS)
def test_new_home_gets_the_agents_settings(printed, file):
    lines, _ = printed
    assert f"default={file}" in lines, lines


AGENTS = "~/.local/share/scidesktop/agents"


@pytest.mark.parametrize("user", [None, "root"])
def test_start_checks_for_updates_as_the_notebook_user(new_session, user):
    # Without a network: the check must not break an agent.
    s = new_session(user=user, options=["--network", "none"], env={"SCIDESKTOP_AGENT_UPDATES": "yes"})
    owner = s.out(f"for _ in $(seq 20); do [ -e {AGENTS}/update.log ] && break; sleep 0.5; done;"
                  f" stat -c %U {AGENTS}/update.log")
    assert owner == "jovyan"
    assert "(Claude Code)" in s.out("claude --version")
    # The start does not wait for the check, which begins after ten seconds or more.
    s.out("SCIDESKTOP_AGENT_UPDATES=yes timeout 5 /usr/local/bin/before-notebook.d/48-coding-agents")


def test_an_administrator_can_recall_the_releases_in_a_home(new_session):
    s = new_session()
    s.out(f"mkdir -p {AGENTS} && printf '#!/bin/sh\\necho \"99.0.0 (Claude Code)\"\\n' > {AGENTS}/claude"
          f" && chmod +x {AGENTS}/claude")
    assert s.out("claude --version") == "99.0.0 (Claude Code)"
    s.exec("/usr/local/bin/before-notebook.d/48-coding-agents", user="root",
           env={"SCIDESKTOP_AGENT_UPDATES": "image"})
    assert s.out("claude --version") != "99.0.0 (Claude Code)"


def test_updates_can_be_turned_off(new_session):
    s = new_session()    # SCIDESKTOP_AGENT_UPDATES=no, as every session of the tests
    s.out(f"[ ! -e {AGENTS} ]")


def test_a_new_chat_has_opencode_selected(session):
    """JupyterLab's page names the agent, and Jupyter AI offers one with that ID."""
    _, page = http(session, "/lab")
    default = re.search(r'"jupyter_ai_default_persona": "([^"]*)"', page)
    assert default, "/lab names no default agent"
    offered = session.out("""/opt/conda/bin/python - <<'EOF'
from importlib.metadata import entry_points
(entry,) = entry_points(group="jupyter_ai.personas", name="opencode-acp")
persona = entry.load()
print("::".join(("jupyter-ai-personas", persona.__module__.split(".")[0], persona.__name__)))
EOF""")
    assert default[1] == offered.splitlines()[-1]
