"""DataLad in a terminal of the session: a login shell of the notebook user,
where the Jupyter environment's Python is first on PATH. No network."""
import json
import re


def manifest(session):
    return json.loads(session.out("cat /opt/scidesktop/manifest.d/datalad.json"))


def test_datalad_runs(session):
    version = manifest(session)["datalad"]
    assert session.out('echo "$(datalad --version) at $(readlink -f "$(command -v datalad)")"') \
        == f"datalad {version} at /opt/datalad/bin/datalad"


def test_git_annex_runs(session):
    version = manifest(session)["git-annex"]
    out = session.out('echo "$(git annex version --raw) at $(readlink -f "$(command -v git-annex)")"')
    assert re.fullmatch(rf"{re.escape(version)}-g[0-9a-f]* at /opt/datalad/bin/git-annex", out)


def test_python_is_still_the_jupyter_environments(session):
    assert session.out("command -v python") == "/opt/conda/bin/python"


def test_a_file_is_annexed_cloned_and_fetched_back(session):
    # Git config of the test's own, so the shared session's ~/.gitconfig is untouched.
    session.out(r"""
        set -e
        cd "$(mktemp -d)"
        export GIT_CONFIG_GLOBAL="$PWD/gitconfig"
        git config --global user.name "scidesktop test"
        git config --global user.email "test@scidesktop.invalid"
        datalad create origin >/dev/null
        head -c 4096 /dev/urandom > origin/data.bin
        datalad save -d origin -m data >/dev/null
        [ -L origin/data.bin ]
        datalad clone origin clone >/dev/null
        [ ! -e clone/data.bin ]
        datalad get -d clone clone/data.bin >/dev/null
        cmp origin/data.bin clone/data.bin
    """)
