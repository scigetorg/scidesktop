"""Neurodesk compatibility (components/neurodesk-compat), each check in a
container of its own (`docker run --rm`), started with the mounts and
environment it is about:

- FreeSurfer and nf-neuro defaults in login, non-login and root-started
  NB_USER-renamed sessions;
- the bundled nf-neuro modules and getting-started.ipynb in a new home;
- `module load` precedence (55-neurodesk-local beats 60-neurodesk-cvmfs even
  when CVMFS was already in MODULEPATH) and SitePackage.lua's usage log;
- /neurodesktop-storage bound automatically, and an explicit empty
  APPTAINER_BINDPATH kept.
"""
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from harness.session import run_once

CVMFS_MODULES = "/cvmfs/neurodesk.ardc.edu.au/containers/modules"

LOGIN = """
    set -euo pipefail
    echo "subjects_dir=${APPTAINERENV_SUBJECTS_DIR:-}"
    echo "nf_neuro=${NF_NEURO_MODULES_DIR:-}"
    echo "bindpath=${APPTAINER_BINDPATH:-unset}"
    test -d /opt/nf-neuro/modules/modules && echo "nf_neuro_dir=ok"
    [ "$(git -c safe.directory=/opt/nf-neuro/modules -C /opt/nf-neuro/modules rev-parse --is-inside-work-tree)" = "true" ] \\
        && echo "nf_neuro_git=ok"
    test -f "${HOME}/getting-started.ipynb" && echo "getting_started=ok"
    mkdir -p "${HOME}/.cache/sciget/catalogs/${TEST_CAT_DIR}"
    printf '{"duptool":{"apps":{"duptool 1.0":{"image":"duptool_1.0"}}}}\\n' \\
        > "${HOME}/.cache/sciget/catalogs/${TEST_CAT_DIR}/apps.json"
    /opt/scidesktop/cvmfs-domain-modules --sync
    test -L "${TEST_CVMFS_VIEW}/duptool/1.0.lua"
    module load duptool/1.0 >/dev/null 2>&1
    [ "${DUPTOOL_SRC:-}" = "local" ] && echo "local_precedence=ok"
    grep -q "^duptool	1.0	" "${HOME}/.local/state/scigethelpers/module-usage.tsv" && echo "local_citation=ok"
"""


@pytest.fixture(scope="module")
def modules(ref):
    """A module duptool/1.0 in a CVMFS containers/modules folder and in local
    storage, each setting DUPTOOL_SRC to where it is from, plus the filtered
    CVMFS view path that 60-neurodesk-cvmfs resolves for this image."""
    root = Path(tempfile.mkdtemp(prefix="sdtest-compat-"))
    try:
        for where, folder in (("cvmfs", "cvmfs/duptool"), ("local", "local/modules/duptool")):
            (root / folder).mkdir(parents=True)
            (root / folder / "1.0.lua").write_text(f'setenv("DUPTOOL_SRC", "{where}")\n')
        for path in [root, *root.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        cvmfs_dir = root / "cvmfs"
        view_run = run_once(
            ref,
            "/etc/scidesktop/modulepath.d/60-neurodesk-cvmfs",
            options=["-v", f"{cvmfs_dir}:{CVMFS_MODULES}:ro", "-e", "SCIDESKTOP_SCIGET_REFRESH=no"],
            login=False,
        )
        view = next((line.strip() for line in view_run.stdout.splitlines() if "cvmfs-modules/" in line), "")
        assert view, f"unexpected 60-neurodesk-cvmfs output: {(view_run.stdout + view_run.stderr)!r}"
        yield cvmfs_dir, root / "local", view
    finally:
        shutil.rmtree(root, ignore_errors=True)


def mounted(modules):
    """The docker run options that mount both, CVMFS first in MODULEPATH."""
    cvmfs, local, view = modules
    return ["-v", f"{cvmfs}:{CVMFS_MODULES}:ro", "-v", f"{local}:/neurodesktop-storage/containers:ro",
            "-e", "SCIDESKTOP_SCIGET_REFRESH=no", "-e", f"MODULEPATH={view}",
            "-e", f"TEST_CVMFS_VIEW={view}", "-e", f"TEST_CAT_DIR={Path(view).name}"]


@pytest.fixture(scope="module")
def login(ref, modules):
    """What a login shell of the notebook user printed, both mounted."""
    return run_once(ref, LOGIN, options=mounted(modules)).stdout.splitlines()


@pytest.mark.ports("neurodesk-compat-smoke.sh", "Jupyter startup hook (35-lmod-modulepath.sh) puts local modules ahead of CVMFS")
def test_startup_hook_puts_local_modules_ahead_of_cvmfs(ref, modules):
    """Without a login shell, when CVMFS was already in MODULEPATH."""
    _, _, view = modules
    out = run_once(ref, 'echo "startup_mp=${MODULEPATH:-}"', options=mounted(modules), login=False).stdout
    assert re.search(r"^startup_mp=.*/neurodesktop-storage/containers/modules:.*" + re.escape(view), out, re.M), out


@pytest.mark.ports("neurodesk-compat-smoke.sh",
                   "APPTAINERENV_SUBJECTS_DIR defaults into user home",
                   "NF_NEURO_MODULES_DIR set",
                   "pinned nf-neuro modules present",
                   "/opt/nf-neuro/modules is a usable local git repository",
                   "getting-started.ipynb seeded into a fresh home",
                   "local Neurodesk modules beat CVMFS duplicates in real module load",
                   "SitePackage.lua logs legacy local module loads for scigethelpers cite")
@pytest.mark.parametrize("line", ["subjects_dir=/home/jovyan/freesurfer-subjects-dir", "nf_neuro=/opt/nf-neuro/modules",
                                  "nf_neuro_dir=ok", "nf_neuro_git=ok", "getting_started=ok", "local_precedence=ok",
                                  "local_citation=ok"])
def test_login_shell(login, line):
    assert line in login, login


@pytest.mark.ports("neurodesk-compat-smoke.sh", "/neurodesktop-storage auto-binds when mounted")
def test_storage_binds_when_mounted(login):
    assert any(line.startswith("bindpath=") and "/neurodesktop-storage" in line for line in login), login


@pytest.mark.ports("neurodesk-compat-smoke.sh",
                   "root-started NB_USER=alice gets /home/alice/freesurfer-subjects-dir",
                   "root-started NB_USER=alice gets /home/alice/.config/matplotlib-mpldir",
                   "APPTAINER_BINDPATH stays unset when no host storage dirs are mounted")
def test_root_started_renamed_user(ref):
    """The renamed user's home, and no bind path without host storage."""
    out = run_once(ref, """
        echo "subj=${APPTAINERENV_SUBJECTS_DIR:-}"
        echo "mpl=${MPLCONFIGDIR:-}"
        echo "bind=${APPTAINER_BINDPATH:-unset}"
    """, options=["--user", "root", "-e", "NB_USER=alice"], login=False).stdout.splitlines()
    for line in ("subj=/home/alice/freesurfer-subjects-dir", "mpl=/home/alice/.config/matplotlib-mpldir",
                 "bind=unset"):
        assert line in out, out


@pytest.mark.ports("neurodesk-compat-smoke.sh",
                   'empty APPTAINER_BINDPATH=\\"\\" opt-out is preserved even when storage is mounted',
                   "explicit non-empty APPTAINER_BINDPATH override is preserved verbatim")
@pytest.mark.parametrize("value", ["", "/tmp:ro"])
def test_deployment_bindpath_is_kept(ref, modules, value):
    _, local, _ = modules
    out = run_once(ref, 'echo "bind=${APPTAINER_BINDPATH+set}:${APPTAINER_BINDPATH}"',
                   options=["-v", f"{local}:/neurodesktop-storage/containers:ro", "-e", f"APPTAINER_BINDPATH={value}"],
                   login=False).stdout
    assert f"bind=set:{value}" in out.splitlines(), out


@pytest.mark.ports("neurodesk-compat-smoke.sh", "on-demand empty /cvmfs mountpoint is auto-bound")
def test_empty_cvmfs_mountpoint_is_bound(ref):
    out = run_once(ref, 'echo "cvmfs_bind=${APPTAINER_BINDPATH:-unset}"', options=["--tmpfs", "/cvmfs"],
                   login=False).stdout
    assert any(line.startswith("cvmfs_bind=") and "/cvmfs" in line for line in out.splitlines()), out
