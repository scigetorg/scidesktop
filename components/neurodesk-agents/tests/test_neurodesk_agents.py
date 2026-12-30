"""The Neurodesk agent setup (components/neurodesk-agents), as a terminal runs
it: a login shell of the notebook user, after the image's start hooks.
OpenCode lists its models, which asks no model anything and needs no key.

OpenCode writes its state to the home and /tmp when it starts, so the session
is a container of its own (`docker run --rm`), not the shared one.
"""
import pytest
from harness.session import run_once

SESSION = """
    echo "config=${OPENCODE_CONFIG:-}"
    echo "key=${NEURODESK_API_KEY:-unset}"
    for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
        cmp -s "${HOME}/${file}" /opt/neurodesk-agents/AGENTS.md && echo "instructions=${file}"
    done
    for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
        cmp -s "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}" && echo "settings=${file}"
    done
    # The Python the instructions name for analyses has the packages they list.
    python="$(grep -om1 '/opt/[a-z-]*/bin/python' "${HOME}/.codex/AGENTS.md")"
    "${python}" -c 'import numpy, scipy, pandas, matplotlib.pyplot, nibabel, nipype, datalad' \
        && echo "analysis-python=ok"
    cd /tmp
    # OpenCode gives its own start-up a fixed time, which a busy machine can
    # exceed. Only that error is tried again.
    for attempt in 1 2 3 4; do
        models="$(opencode models --standalone 2>&1)" && break
        case "${models}" in *"did not finish activating"*|*"No plugins were active in "*) ;; *) break ;; esac
        [ "${attempt}" = 4 ] || sleep $((attempt * 10))
    done
    grep "^neurodesk/" <<< "${models}" || tail -n 20 <<< "${models}"
"""


@pytest.fixture(scope="module")
def printed(ref):
    return run_once(ref, SESSION).stdout.splitlines()


@pytest.mark.parametrize("line", ["config=/opt/neurodesk-agents/opencode.json", "neurodesk/neurodesk", "key=unset"])
def test_opencode_offers_the_neurodesk_model(printed, line):
    assert line in printed, "\n".join(printed)


@pytest.mark.parametrize("file", [".codex/AGENTS.md", ".claude/CLAUDE.md", ".config/opencode/AGENTS.md"])
def test_new_home_gets_the_instructions(printed, file):
    assert f"instructions={file}" in printed, printed


@pytest.mark.parametrize("file", [".codex/config.toml", ".claude/settings.json", ".config/opencode/opencode.json"])
def test_agents_own_settings_are_unchanged(printed, file):
    assert f"settings={file}" in printed, printed


def test_instructions_name_a_python_for_analyses(printed):
    assert "analysis-python=ok" in printed, "\n".join(printed)
