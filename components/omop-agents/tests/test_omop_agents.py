"""The OMOP coding-agent defaults and opt-in MCP scaffolding (components/omop-agents).

- A new home, offline, receives OMOP AGENTS.md for Codex, Claude Code, and
  OpenCode, keeps coding-agents' own settings intact, and keeps MCP wiring
  disabled by default (fail-closed).
- Opting in via OMOP_AGENTS_ENABLE=1 with a valid HTTPS endpoint generates
  private 0600 configs with env-var placeholders only (never literal secrets)
  and sets OPENCODE_CONFIG.
- Switching from another domain image on a persistent home (foreign UID)
  refreshes dangling /opt/neurodesk-agents/AGENTS.md symlinks while keeping
  user files and custom symlinks.
"""
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from harness.session import docker, run_once

INSTRUCTIONS = (".codex/AGENTS.md", ".claude/CLAUDE.md", ".config/opencode/AGENTS.md")
SETTINGS = (".codex/config.toml", ".claude/settings.json", ".config/opencode/opencode.json")

NEW_HOME = """
    for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
        cmp -s "${HOME}/${file}" /opt/omop-agents/AGENTS.md && echo "instructions=${file}"
    done
    for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
        cmp -s "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}" && echo "settings=${file}"
    done
    for text in omop-env-check Groundworkers "OHDSI Study Agent" "OMOP CDM v5.5"; do
        grep -q "${text}" /opt/omop-agents/AGENTS.md && echo "mentions=${text}"
    done
    [ -z "${OPENCODE_CONFIG:-}" ] && echo "mcp_default_off=ok"
"""


@pytest.fixture(scope="module")
def new_home(ref):
    return run_once(
        ref,
        NEW_HOME,
        options=[
            "--network", "none",
            "-e", "SCIDESKTOP_SLURM=no",
            "-e", "OMOP_GROUNDWORKERS_MCP_URL=https://groundworkers.example.org/mcp",
        ],
    ).stdout.splitlines()


@pytest.mark.parametrize("file", INSTRUCTIONS)
def test_new_home_gets_the_instructions(new_home, file):
    assert f"instructions={file}" in new_home, new_home


@pytest.mark.parametrize("file", SETTINGS)
def test_agents_own_settings_are_unchanged(new_home, file):
    assert f"settings={file}" in new_home, new_home


@pytest.mark.parametrize("text", ["omop-env-check", "Groundworkers", "OHDSI Study Agent", "OMOP CDM v5.5"])
def test_instructions_document(new_home, text):
    assert f"mentions={text}" in new_home, new_home


def test_mcp_wiring_is_off_by_default(new_home):
    assert "mcp_default_off=ok" in new_home, new_home


def test_mcp_opt_in_generates_placeholder_only_config(ref):
    script = """
set -e
[ -n "${OPENCODE_CONFIG:-}" ] && [ -r "${OPENCODE_CONFIG}" ]
! grep -q "secret-smoke-token" "${OPENCODE_CONFIG}"
grep -q "{env:OMOP_GROUNDWORKERS_API_KEY}" "${OPENCODE_CONFIG}"
omop-mcp-status --json
"""
    run = run_once(
        ref,
        script,
        options=[
            "--network", "none",
            "-e", "SCIDESKTOP_SLURM=no",
            "-e", "OMOP_AGENTS_ENABLE=1",
            "-e", "OMOP_GROUNDWORKERS_MCP_URL=https://groundworkers.example.org/mcp",
            "-e", "OMOP_GROUNDWORKERS_API_KEY=secret-smoke-token",
        ],
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "secret-smoke-token" not in run.stdout
    rep = json.loads(run.stdout[run.stdout.index("{"):])
    assert rep["enabled"] is True
    gw = next(s for s in rep["servers"] if s["name"] == "groundworkers")
    assert gw["configured"] is True and gw["origin"] == "https://groundworkers.example.org"


def test_mcp_opt_in_root_startup_drops_privileges(ref):
    """Starting as UID 0 runs 47-omop-agents.sh via run-as-user so generated
    MCP configs are owned by NB_USER (never root)."""
    script = """
set -e
[ "$(id -u)" != "0" ]
[ -n "${OPENCODE_CONFIG:-}" ] && [ -r "${OPENCODE_CONFIG}" ]
[ "$(stat -c %u "${OPENCODE_CONFIG}")" = "$(id -u)" ]
[ "$(stat -c %a "${OPENCODE_CONFIG}")" = "600" ]
echo ROOT_AGENTS_OK
"""
    run = run_once(
        ref,
        script,
        options=[
            "--network", "none",
            "--user", "0",
            "-e", "SCIDESKTOP_SLURM=no",
            "-e", "OMOP_AGENTS_ENABLE=1",
            "-e", "OMOP_GROUNDWORKERS_MCP_URL=https://groundworkers.example.org/mcp",
        ],
    )
    assert run.returncode == 0 and "ROOT_AGENTS_OK" in run.stdout, run.stdout + run.stderr


def test_mcp_stdio_groundworkers_opt_in_with_ro_assets(ref):
    """OMOP_AGENTS_ENABLE=1 + OMOP_GROUNDWORKERS_TRANSPORT=stdio with a
    root-owned read-only /omop/agent-assets mount generates local stdio MCP
    configs for OpenCode and Claude pointing at /opt/omop-agents/bin/omop-groundworkers-mcp."""
    assets = Path(tempfile.mkdtemp(prefix="sdtest-omop-assets-"))
    try:
        cfg = assets / "omop-config.toml"
        cfg.write_text('[groundworkers]\nmcp_transport = "stdio"\n')
        cfg.chmod(0o444)
        assets.chmod(0o555)
        script = """
set -e
[ -n "${OPENCODE_CONFIG:-}" ] && [ -r "${OPENCODE_CONFIG}" ]
[ "${OMOP_AGENT_ASSETS_DIR}" = "/omop/agent-assets" ]
[ "${OA_CONFIG_PATH}" = "/omop/agent-assets/omop-config.toml" ]
[ "${APPTAINERENV_OA_CONFIG_PATH}" = "/omop/agent-assets/omop-config.toml" ]
omop-mcp-status --json
"""
        run = run_once(
            ref,
            script,
            options=[
                "--network", "none",
                "--user", "12345:100",
                "-e", "HOME=/tmp/stdio-home",
                "-e", "SCIDESKTOP_SLURM=no",
                "-e", "OMOP_AGENTS_ENABLE=1",
                "-e", "OMOP_GROUNDWORKERS_TRANSPORT=stdio",
                "-v", f"{assets}:/omop/agent-assets:ro",
            ],
        )
        assert run.returncode == 0, run.stdout + run.stderr
        rep = json.loads(run.stdout[run.stdout.index("{"):])
        gw = next(s for s in rep["servers"] if s["name"] == "groundworkers")
        assert gw["transport"] == "stdio" and gw["configured"] is True, rep
        assert gw["config_path"] == "/omop/agent-assets/omop-config.toml", rep
    finally:
        try:
            assets.chmod(0o755)
            (assets / "omop-config.toml").chmod(0o644)
        except OSError:
            pass
        shutil.rmtree(assets, ignore_errors=True)


SWITCHED = """
    [ "$(readlink "${HOME}/.codex/AGENTS.md")" = "/opt/omop-agents/AGENTS.md" ] && echo "switch_refreshed=ok"
    [ "$(cat "${HOME}/.claude/CLAUDE.md")" = "custom-user-claude" ] && echo "switch_kept_file=ok"
    [ "$(readlink "${HOME}/.config/opencode/AGENTS.md")" = "/tmp/custom-nonexistent-agents.md" ] \\
        && echo "switch_kept_custom_link=ok"
"""


@pytest.fixture(scope="module")
def switched(ref):
    home = Path(tempfile.mkdtemp(prefix="sdtest-omop-switch-"))
    try:
        home.chmod(0o777)
        for folder in (".codex", ".claude", ".config", ".config/opencode"):
            (home / folder).mkdir()
            (home / folder).chmod(0o777)
        (home / ".codex/AGENTS.md").symlink_to("/opt/neurodesk-agents/AGENTS.md")
        (home / ".claude/CLAUDE.md").write_text("custom-user-claude\n")
        (home / ".claude/CLAUDE.md").chmod(0o644)
        (home / ".config/opencode/AGENTS.md").symlink_to("/tmp/custom-nonexistent-agents.md")
        run = run_once(
            ref,
            SWITCHED,
            options=[
                "--network", "none",
                "--user", "12345:100",
                "-e", "HOME=/home/jovyan",
                "-e", "SCIDESKTOP_SLURM=no",
                "-v", f"{home}:/home/jovyan",
            ],
        )
        yield run.stdout.splitlines()
    finally:
        docker(
            "run", "--rm", "--user", "0", "-v", f"{home}:/home/jovyan", "--entrypoint", "sh", ref,
            "-c", "rm -rf /home/jovyan/* /home/jovyan/.[!.]*", check=False,
        )
        shutil.rmtree(home, ignore_errors=True)


@pytest.mark.parametrize("line", ["switch_refreshed=ok", "switch_kept_file=ok", "switch_kept_custom_link=ok"])
def test_domain_switch(switched, line):
    assert line in switched, switched
