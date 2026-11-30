"""Notebooks and live sciget installs, on every image.

Kernel execution (WebSocket, MODULEPATH and Lmod, error recovery, Contents
CRUD, nbconvert), jupyter-scheduler behind authentication, and a live sciget
install whose module runs its tool in Apptainer (and scigethelpers cite, when
scigethelpers-cli is in the image). The container has relaxed seccomp and
AppArmor, and /dev/fuse when the host has it.
"""
import os
import stat
from pathlib import Path

import pytest
from harness.probes import http
from harness.session import TOKEN, Session, docker

NOTEBOOK_CHECK = Path(__file__).resolve().parent.parent / "notebook-check.py"

# A 4x4x4 NIfTI of zeros, plus 5 with niimath: every voxel must be 5.
NIIMATH = r"""
set -e
/opt/conda/bin/python3 -c '
import gzip, struct
h = bytearray(352)
struct.pack_into("<I", h, 0, 348)
struct.pack_into("<8h", h, 40, 3, 4, 4, 4, 1, 1, 1, 1)
struct.pack_into("<hh", h, 70, 16, 32)
struct.pack_into("<8f", h, 76, 1, 1, 1, 1, 1, 1, 1, 1)
struct.pack_into("<f", h, 108, 352.0)
h[344:348] = b"n+1\x00"
with gzip.open("/tmp/niimath_in.nii.gz", "wb") as f:
    f.write(h + bytes(4 * 4 * 4 * 4))
'
module load '%s'
niimath /tmp/niimath_in.nii.gz -add 5 /tmp/niimath_out.nii.gz
/opt/conda/bin/python3 -c '
import gzip, struct
data = gzip.open("/tmp/niimath_out.nii.gz", "rb").read()
vals = struct.unpack("<64f", data[352:352 + 256])
assert all(abs(v - 5.0) < 1e-4 for v in vals), vals[:8]
print("NIIMATH_MATH_OK")
'
"""


@pytest.fixture(scope="module")
def notebook(ref):
    fuse = ["--device", "/dev/fuse"] if os.path.exists("/dev/fuse") and stat.S_ISCHR(os.stat("/dev/fuse").st_mode) else []
    s = Session(ref, options=[*fuse, "--security-opt", "seccomp=unconfined", "--security-opt", "apparmor=unconfined"])
    try:
        yield s.run()
    finally:
        s.remove()


def as_user(s, script):
    """A login shell of the notebook user in its home: what it printed, stdout and stderr."""
    run = s.exec("bash", "-lc", script, workdir="/home/jovyan")
    return run.stdout + run.stderr


@pytest.mark.ports("notebook-and-sciget-smoke.sh", "notebook CRUD, kernel WebSocket execution, MODULEPATH and nbconvert passed")
def test_notebook_kernel_and_nbconvert(notebook):
    docker("cp", str(NOTEBOOK_CHECK), f"{notebook.name}:/tmp/notebook-check.py")
    run = notebook.exec("/opt/conda/bin/python3", "/tmp/notebook-check.py", "http://127.0.0.1:8888", TOKEN,
                        workdir="/home/jovyan")
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.ports("notebook-and-sciget-smoke.sh", "jupyter-scheduler /scheduler/jobs answers 200 authenticated "
                           "and refuses unauthenticated (${sched_unauth})")
def test_scheduler_needs_authentication(notebook):
    auth = http(notebook, "/scheduler/jobs", timeout=15)[0]
    unauth = http(notebook, "/scheduler/jobs", token=None, timeout=15)[0]
    assert auth == "200" and unauth in ("403", "401", "302"), f"auth={auth}, unauth={unauth}"


@pytest.mark.ports("notebook-and-sciget-smoke.sh", "sciget installed ${spec}", "module load ${spec} runs niimath arithmetic inside Apptainer",
                   "scigethelpers cite writes real citation for ${spec}",
                   "narrowed domain image without neuroimaging catalog; skipped ${tool} install")
def test_sciget_installs_and_runs_a_tool(notebook):
    """niimath (niimath_arm64 on arm64) is a small, fast multi-arch tool. An
    image whose system catalogs include neuroimaging must offer it; only an
    image narrowed away from neuroimaging skips it."""
    tool = "niimath_arm64" if notebook.out("uname -m", login=False) == "aarch64" else "niimath"
    # The background catalog refresh.
    as_user(notebook, 'for _ in $(seq 1 60); do [ -n "$(ls -A ~/.cache/sciget/catalogs 2>/dev/null)" ] && exit 0;'
                      ' sleep 1; done; exit 1')
    if notebook.exec("grep", "-q", '"neuroimaging"', "/etc/sciget/catalogs.json").returncode != 0:
        pytest.skip(f"narrowed domain image without neuroimaging catalog; skipped {tool} install")

    found = as_user(notebook, f"sciget find '{tool}'")
    spec = next((line.split("\t")[0] for line in found.splitlines() if line.split("\t")[0].startswith(f"{tool}/")), "")
    assert spec, f"sciget find {tool} returned a version from the neuroimaging catalog:\n{found[-2000:]}"
    run = notebook.exec("bash", "-lc", f"sciget install '{spec}'", workdir="/home/jovyan")
    assert run.returncode == 0, f"sciget installed {spec}:\n" + "\n".join((run.stdout + run.stderr).splitlines()[-15:])

    out = as_user(notebook, NIIMATH % spec)
    assert "NIIMATH_MATH_OK" in out.splitlines(), "\n".join(out.splitlines()[-15:])

    # Lmod records the real module load, and the live catalog makes a real
    # CITATIONS.md entry of it.
    if notebook.exec("test", "-f", "/opt/scidesktop/manifest.d/scigethelpers-cli.json").returncode == 0:
        cite = as_user(notebook, f"scigethelpers cite && grep -q '{tool}' ~/CITATIONS.md && echo CITE_OK")
        assert "CITE_OK" in cite.splitlines(), "\n".join(cite.splitlines()[-10:])
