"""The Neurodesk repository on CVMFS (components/neurodesk-cvmfs).

On the shared session (default mode: the platform mounts /cvmfs), nothing is
mounted and the client already knows the repository. In a session that mounts
it itself (internal mode), the notebook user finds, loads and runs a Neurodesk
tool: its container is read from CVMFS and started by Apptainer.
"""
import re

import pytest
from harness.cvmfs import default_mode, internal_session, mounted
from harness.probes import http
from harness.session import docker

REPOSITORY = "neurodesk.ardc.edu.au"

# Why a mount failed: the start hook does not show the client's own message.
# Tries the mount again by hand and asks each mirror for the repository's
# manifest, from inside the container.
DIAGNOSE = f"""
    echo "mount by hand: $(mount -t cvmfs {REPOSITORY} /cvmfs/{REPOSITORY} 2>&1 | tr '\\n' ' ')"
    echo "/dev/fuse: $(ls -l /dev/fuse 2>&1)"
    echo "capabilities: $(grep CapEff /proc/self/status | tr '\\t' ' ')"
    echo "cache: $(df -T /var/lib/cvmfs 2>&1 | tail -n 1)"
    . /etc/cvmfs/config.d/{REPOSITORY}.conf
    for url in ${{CVMFS_SERVER_URL//;/ }}; do
        url="${{url//@fqrn@/{REPOSITORY}}}/.cvmfspublished"
        echo "$(curl -s -o /dev/null -m 15 -w '%{{http_code}} in %{{time_total}}s' "${{url}}") ${{url}}"
    done
"""


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "internal mode would mount ${REPOSITORY}",
                   "the client has the repository's mirrors and key", "the default mode mounts nothing")
def test_repository_is_configured_and_not_mounted(session):
    repositories, config, log = default_mode(session, REPOSITORY)
    assert REPOSITORY in repositories.split(","), f"SCIDESKTOP_CVMFS_REPOSITORIES={repositories}"
    assert any(re.match(rf"CVMFS_SERVER_URL=.*/cvmfs/{re.escape(REPOSITORY)}", line) for line in config), config
    assert any(line.startswith("CVMFS_KEYS_DIR=/etc/cvmfs/keys/ardc.edu.au/") for line in config), config
    assert any(line.startswith("[cvmfs] /cvmfs is empty") for line in log), log


@pytest.fixture(scope="module")
def neurodesk(ref):
    yield from internal_session(ref, REPOSITORY, f"MOUNTING {REPOSITORY.upper()} AND LOADING A NEURODESK MODULE. "
                                                 "Only the configuration was checked", diagnose=DIAGNOSE)


@pytest.fixture(scope="module")
def synced(neurodesk):
    """Wait for the background sciget refresh (up to 300 s) and
    cvmfs-domain-modules sync so the filtered neuroimaging CVMFS module view
    contains symlinked modules."""
    run = neurodesk.sh(
        "for _ in $(seq 1 300); do "
        "if ls ~/.cache/sciget/cvmfs-modules/.state/*/neuroimaging-*.stamp >/dev/null 2>&1 "
        "&& [ -n \"$(find ~/.cache/sciget/cvmfs-modules/*/neuroimaging-* -mindepth 2 -maxdepth 2 -type l -print -quit 2>/dev/null)\" ]; "
        "then exit 0; fi; "
        "sleep 1; done; cat ~/.cache/sciget/refresh.log 2>/dev/null || true; exit 1",
        timeout=360,
    )
    assert run.returncode == 0, f"neuroimaging CVMFS module view did not sync:\n{(run.stdout + run.stderr)[-2000:]}"
    return neurodesk


@pytest.fixture(scope="module")
def niimath(synced):
    """The latest niimath module. niimath is small and has no licence terms to
    accept. Neurodesk names a tool's arm64 container <tool>_arm64; the plain
    name is the amd64 one. The image's architecture is the one buildx built."""
    arch = docker("image", "inspect", "-f", "{{.Architecture}}", synced.ref).stdout.strip()
    name = "niimath_arm64" if arch == "arm64" else "niimath"
    module = synced.sh(f'module -t avail {name}/ 2>&1 | grep "^{name}/" | sort -V | tail -n 1').stdout.strip()
    assert module, f"no {name} module to load"
    return module


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "${REPOSITORY} mounts in internal mode")
def test_mounts_in_internal_mode(neurodesk):
    """The fixture checked the mount, and diagnosed a failed one."""
    found = mounted(neurodesk, REPOSITORY)
    assert found is True, found


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "a terminal lists ${modules} Neurodesk modules")
def test_a_terminal_lists_the_modules(synced):
    """A login shell of the notebook user (a JupyterLab terminal) lists only the
    neuroimaging CVMFS modules by <tool>/<version>, excluding other domains."""
    listed = synced.sh("module -t avail 2>&1").stdout.splitlines()
    modules = sum(1 for line in listed if re.match(r"[a-z0-9_-]*/[0-9]", line))
    assert modules > 100, f"a terminal lists {modules} neuroimaging modules"
    foreign = [line for line in listed if re.match(r"(nextpyp|cellpose)/", line)]
    assert not foreign, f"non-neuroimaging CVMFS modules leaked into Lmod: {foreign[:5]}"


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "the Jupyter server's Lmod panel has the Neurodesk module folders")
def test_lmod_panel_has_the_module_folders(synced):
    _, paths = http(synced, "/module/paths", user=None)
    assert re.search(r"cvmfs-modules/[^/]+/neuroimaging-", paths) \
        and f"/cvmfs/{REPOSITORY}/neurodesk-modules/" not in paths, paths[:1000]


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "module load ${module} puts niimath on PATH")
def test_module_load_puts_the_tool_on_path(neurodesk, niimath):
    tool = neurodesk.sh(f"{{ module load {niimath} && command -v niimath; }} 2>&1").stdout.strip()
    assert re.fullmatch(rf"/cvmfs/{re.escape(REPOSITORY)}/containers/.*/niimath", tool), tool


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "niimath runs from its container: $(grep -m 1 -o 'niimath version v[0-9.]*' <<<\"${ran}\")")
def test_the_tool_runs_from_its_container(neurodesk, niimath):
    run = neurodesk.sh(f"{{ module load {niimath} && timeout 600 niimath; }} 2>&1 | head -n 3", timeout=700)
    assert "niimath version" in run.stdout, run.stdout
