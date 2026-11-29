"""DataLad in what a terminal runs: a login shell of the notebook user, started
through the image's entrypoint, where the Jupyter environment's Python is
first on PATH. No network."""
import json
import re
import subprocess

import pytest

PROBE = r"""
cd "$(mktemp -d)"
git config --global user.name "scidesktop test"
git config --global user.email "test@scidesktop.invalid"
echo "datalad=$(datalad --version) at $(readlink -f "$(command -v datalad)")"
echo "git-annex=$(git annex version --raw) at $(readlink -f "$(command -v git-annex)")"
echo "python=$(command -v python)"
datalad create origin >/dev/null 2>&1 && head -c 4096 /dev/urandom > origin/data.bin \
    && datalad save -d origin -m data >/dev/null 2>&1 && [ -L origin/data.bin ] \
    && datalad clone origin clone >/dev/null 2>&1 && [ ! -e clone/data.bin ] \
    && datalad get -d clone clone/data.bin >/dev/null 2>&1 && cmp -s origin/data.bin clone/data.bin \
    && echo "roundtrip=ok"
cat /opt/scidesktop/manifest.d/datalad.json
"""


@pytest.fixture(scope="module")
def probe(ref):
    """The probe's output lines, from a container of its own that exits after it."""
    run = subprocess.run(["docker", "run", "--rm", ref, "bash", "-lc", PROBE],
                         capture_output=True, text=True, timeout=600)
    return run.stdout.splitlines()


def versions(probe):
    return json.loads(probe[-1])


def test_datalad_runs(probe):
    assert f"datalad=datalad {versions(probe)['datalad']} at /opt/datalad/bin/datalad" in probe


def test_git_annex_runs(probe):
    version = re.escape(versions(probe)["git-annex"])
    assert any(re.fullmatch(rf"git-annex={version}-g[0-9a-f]* at /opt/datalad/bin/git-annex", line) for line in probe)


def test_python_is_still_the_jupyter_environments(probe):
    assert "python=/opt/conda/bin/python" in probe


def test_a_file_is_annexed_cloned_and_fetched_back(probe):
    assert "roundtrip=ok" in probe
