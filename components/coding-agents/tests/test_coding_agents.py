"""The coding agents (components/coding-agents), as a terminal runs them: a
login shell of the notebook user, after the image's start hooks. Nothing here
talks to a model provider.

The agents write their state to the home and /tmp when they start, so the
session is a container of its own (`docker run --rm`), not the shared one.
"""
import json

import pytest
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
    start = next((i for i, line in enumerate(lines) if line.startswith("{")), len(lines))
    return lines[:start], json.loads("\n".join(lines[start:]) or "{}")


@pytest.mark.ports("coding-agents-smoke.sh", "the session runs as the notebook user")
def test_session_runs_as_the_notebook_user(printed):
    lines, _ = printed
    assert "user=jovyan" in lines, lines


@pytest.mark.ports("coding-agents-smoke.sh", "codex $(version codex) runs", "claude $(version claude-code) runs",
                   "opencode $(version opencode) runs")
@pytest.mark.parametrize("agent, entry, line", [
    ("codex", "codex", "codex=codex-cli {} at /opt/coding-agents/bin/codex"),
    ("claude", "claude-code", "claude={} (Claude Code) at /opt/coding-agents/bin/claude"),
    ("opencode", "opencode", "opencode=opencode v{} at /opt/coding-agents/bin/opencode"),
])
def test_agent_runs_at_its_manifest_version(printed, agent, entry, line):
    lines, manifest = printed
    assert entry in manifest, f"no {entry} in the manifest entry: {manifest}"
    assert line.format(manifest[entry]) in lines, lines


@pytest.mark.ports("coding-agents-smoke.sh", "a new home gets ~/${file}")
@pytest.mark.parametrize("file", DEFAULTS)
def test_new_home_gets_the_agents_settings(printed, file):
    lines, _ = printed
    assert f"default={file}" in lines, lines
