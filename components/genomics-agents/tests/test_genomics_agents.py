"""The genomics agent instructions (components/genomics-agents).

- A new home, in a session of its own with no network, has the instructions
  for Codex, Claude Code and OpenCode, and the coding agents' own settings
  unchanged.
- Switching from another domain image on a persistent mounted home, as a
  foreign UID (12345:100): a dangling /opt/neurodesk-agents/AGENTS.md link is
  refreshed, while the user's own files and links are kept.
"""
import shutil
import tempfile
from pathlib import Path

import pytest
from harness.session import docker, run_once

INSTRUCTIONS = (".codex/AGENTS.md", ".claude/CLAUDE.md", ".config/opencode/AGENTS.md")
SETTINGS = (".codex/config.toml", ".claude/settings.json", ".config/opencode/opencode.json")

NEW_HOME = """
    for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
        cmp -s "${HOME}/${file}" /opt/genomics-agents/AGENTS.md && echo "instructions=${file}"
    done
    for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
        cmp -s "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}" && echo "settings=${file}"
    done
    for text in viash-catalog /etc/scidesktop/nextflow/scidesktop.config; do
        grep -q "${text}" /opt/genomics-agents/AGENTS.md && echo "mentions=${text}"
    done
"""


@pytest.fixture(scope="module")
def new_home(ref):
    return run_once(ref, NEW_HOME, options=["--network", "none", "-e", "SCIDESKTOP_SLURM=no"]).stdout.splitlines()


@pytest.mark.ports("genomics-agents-smoke.sh", "a new home gets ~/${file}")
@pytest.mark.parametrize("file", INSTRUCTIONS)
def test_new_home_gets_the_instructions(new_home, file):
    assert f"instructions={file}" in new_home, new_home


@pytest.mark.ports("genomics-agents-smoke.sh", "the agents' own ~/${file} is unchanged")
@pytest.mark.parametrize("file", SETTINGS)
def test_agents_own_settings_are_unchanged(new_home, file):
    assert f"settings={file}" in new_home, new_home


@pytest.mark.ports("genomics-agents-smoke.sh", "instructions document viash-catalog",
                   "instructions document scidesktop Nextflow Apptainer config")
@pytest.mark.parametrize("text", ["viash-catalog", "/etc/scidesktop/nextflow/scidesktop.config"])
def test_instructions_document(new_home, text):
    assert f"mentions={text}" in new_home, new_home


SWITCHED = """
    [ "$(readlink "${HOME}/.codex/AGENTS.md")" = "/opt/genomics-agents/AGENTS.md" ] && echo "switch_refreshed=ok"
    [ "$(cat "${HOME}/.claude/CLAUDE.md")" = "custom-user-claude" ] && echo "switch_kept_file=ok"
    [ "$(readlink "${HOME}/.config/opencode/AGENTS.md")" = "/tmp/custom-nonexistent-agents.md" ] \\
        && echo "switch_kept_custom_link=ok"
"""


@pytest.fixture(scope="module")
def switched(ref):
    """What a session on a home left by neurodesktop finds, as UID 12345."""
    home = Path(tempfile.mkdtemp(prefix="sdtest-switch-"))
    try:
        home.chmod(0o777)
        for folder in (".codex", ".claude", ".config", ".config/opencode"):
            (home / folder).mkdir()
            (home / folder).chmod(0o777)
        (home / ".codex/AGENTS.md").symlink_to("/opt/neurodesk-agents/AGENTS.md")
        (home / ".claude/CLAUDE.md").write_text("custom-user-claude\n")
        (home / ".claude/CLAUDE.md").chmod(0o644)
        (home / ".config/opencode/AGENTS.md").symlink_to("/tmp/custom-nonexistent-agents.md")
        run = run_once(ref, SWITCHED, options=["--network", "none", "--user", "12345:100", "-e", "HOME=/home/jovyan",
                                               "-e", "SCIDESKTOP_SLURM=no", "-v", f"{home}:/home/jovyan"])
        yield run.stdout.splitlines()
    finally:
        # The session wrote as UID 12345, which this user cannot remove.
        docker("run", "--rm", "--user", "0", "-v", f"{home}:/home/jovyan", "--entrypoint", "sh", ref,
               "-c", "rm -rf /home/jovyan/* /home/jovyan/.[!.]*", check=False)
        shutil.rmtree(home, ignore_errors=True)


@pytest.mark.ports("genomics-agents-smoke.sh", "domain switch (foreign UID) refreshes dangling /opt/*-agents/* symlink",
                   "domain switch preserves user-owned instruction file", "domain switch preserves user's custom symlink")
@pytest.mark.parametrize("line", ["switch_refreshed=ok", "switch_kept_file=ok", "switch_kept_custom_link=ok"])
def test_domain_switch(switched, line):
    assert line in switched, switched
