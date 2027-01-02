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


MANIFEST_CHECK = r"""
import http.server
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import tomllib

manifest_text = pathlib.Path("/etc/scidesktop/AGENTS.md").read_text(encoding="utf-8")
marker = "# This session runs scidesktop"
assert marker in manifest_text

# /etc/codex/config.toml parses cleanly and carries the exact manifest text.
codex_sys = tomllib.loads(pathlib.Path("/etc/codex/config.toml").read_text(encoding="utf-8"))
assert codex_sys["developer_instructions"] == manifest_text

captured = []


class MockHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", "replace")
        captured.append(body)
        self.send_response(400)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":{"type":"invalid_request_error","message":"stop"}}')

    def log_message(self, *args):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

try:
    # 1. Codex includes /etc/codex/config.toml by default, and user ~/.codex/config.toml wins.
    def run_codex(user_top_toml):
        captured.clear()
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(f"{home}/.codex", exist_ok=True)
            pathlib.Path(f"{home}/.codex/config.toml").write_text(
                f"{user_top_toml}\n"
                'model = "gpt-5"\n'
                'model_provider = "mock"\n'
                "[model_providers.mock]\n"
                'name = "mock"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\n'
                'wire_api = "responses"\n',
                encoding="utf-8",
            )
            env = {**os.environ, "HOME": home, "OPENAI_API_KEY": "sk-test"}
            subprocess.run(
                ["codex", "exec", "--skip-git-repo-check", "hi"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            )
        assert captured, "codex made no request to the local mock"
        return "\n".join(captured)

    codex_default = run_codex("")
    assert marker in codex_default, "codex request missing system manifest"
    codex_override = run_codex('developer_instructions = "USER_CODEX_OVERRIDE_999"')
    assert "USER_CODEX_OVERRIDE_999" in codex_override, "user developer_instructions did not reach codex"
    assert marker not in codex_override, "system manifest unexpectedly overrode user developer_instructions"

    # 2. Claude Code loads /etc/claude-code/CLAUDE.md alongside user ~/.claude/CLAUDE.md.
    captured.clear()
    with tempfile.TemporaryDirectory() as home:
        os.makedirs(f"{home}/.claude", exist_ok=True)
        pathlib.Path(f"{home}/.claude/CLAUDE.md").write_text("USER_CLAUDE_MARKER_777\n", encoding="utf-8")
        env = {
            **os.environ,
            "HOME": home,
            "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
            "ANTHROPIC_API_KEY": "sk-ant-test",
            "DISABLE_TELEMETRY": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        subprocess.run(
            ["claude", "-p", "--no-session-persistence", "hi"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
    assert captured, "claude made no request to the local mock"
    claude_body = "\n".join(captured)
    assert marker in claude_body, "claude request missing /etc/claude-code/CLAUDE.md"
    assert "USER_CLAUDE_MARKER_777" in claude_body, "claude request dropped user ~/.claude/CLAUDE.md"

    # 3. OpenCode loads /etc/opencode/opencode.json and combines user + OPENCODE_CONFIG instructions.
    captured.clear()
    with tempfile.TemporaryDirectory() as home:
        os.makedirs(f"{home}/.config/opencode", exist_ok=True)
        user_md = f"{home}/user-extra.md"
        domain_md = f"{home}/domain-extra.md"
        pathlib.Path(user_md).write_text("USER_OPENCODE_MARKER_888\n", encoding="utf-8")
        pathlib.Path(domain_md).write_text("DOMAIN_OPENCODE_MARKER_666\n", encoding="utf-8")
        pathlib.Path(f"{home}/.config/opencode/opencode.json").write_text(
            json.dumps({
                "instructions": [user_md],
                "model": "mock/test-model",
                "provider": {
                    "mock": {
                        "npm": "@ai-sdk/openai-compatible",
                        "options": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "sk-test"},
                        "models": {"test-model": {"name": "test-model"}},
                    }
                },
            }),
            encoding="utf-8",
        )
        domain_cfg = f"{home}/domain.json"
        pathlib.Path(domain_cfg).write_text(json.dumps({"instructions": [domain_md]}), encoding="utf-8")
        env = {**os.environ, "HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "OPENCODE_CONFIG": domain_cfg}
        subprocess.run(
            ["opencode", "run", "hi"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
    assert captured, "opencode made no request to the local mock"
    opencode_body = "\n".join(captured)
    assert marker in opencode_body, "opencode request missing /etc/scidesktop/AGENTS.md"
    assert "USER_OPENCODE_MARKER_888" in opencode_body, "opencode dropped user instructions"
    assert "DOMAIN_OPENCODE_MARKER_666" in opencode_body, "opencode dropped OPENCODE_CONFIG instructions"
finally:
    server.shutdown()

print("AGENT_MANIFEST_DELIVERY_OK")
"""


def test_system_manifest_reaches_agents_without_overriding_users(new_session):
    """Offline loopback check: Codex, Claude Code and OpenCode load
    /etc/scidesktop/AGENTS.md while preserving user and domain settings."""
    s = new_session(options=["--network", "none"])
    run = s.exec("/opt/conda/bin/python", "-", input=MANIFEST_CHECK)
    assert run.returncode == 0 and "AGENT_MANIFEST_DELIVERY_OK" in run.stdout, run.stdout + run.stderr
