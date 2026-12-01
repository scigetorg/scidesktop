"""BART (components/bart) in a login shell of the notebook user, in the shared
session: BART_TOOLBOX_PATH / TOOLBOX_PATH, a phantom + FFT CLI roundtrip in a
temporary directory, the Python helpers, and the component manifest.
"""
import pytest

BART_CLI_CHECK = r"""
set -euo pipefail
[ "${BART_TOOLBOX_PATH}" = "/opt/bart" ]
[ "${TOOLBOX_PATH}" = "/opt/bart" ]
bart version
tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 bart phantom -x 32 "${tmp}/p"
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 bart fft 3 "${tmp}/p" "${tmp}/k"
test -s "${tmp}/k.hdr" && test -s "${tmp}/k.cfl"
"""


@pytest.mark.ports("bart-smoke.sh", "bart CLI phantom + FFT and BART_TOOLBOX_PATH/TOOLBOX_PATH")
def test_bart_cli(session):
    run = session.sh(BART_CLI_CHECK)
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]


@pytest.mark.ports("bart-smoke.sh", "bart Python helpers and manifest present")
def test_bart_helpers_and_manifest(session):
    run = session.sh(
        "test -r /opt/bart/python/bart.py"
        " && test -r /opt/bart/python/cfl.py"
        " && test -r /opt/bart/python/wslsupport.py"
        " && test -r /opt/scidesktop/manifest.d/bart.json",
        login=False,
    )
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]
