"""sciget-jobs (components/sciget-jobs) in a running image:
verifies the installed `/usr/local/bin/sciget-jobs` CLI, `scigethelpers jobs`
dispatch, `verify_remote_jobs.py` permissions, Apptainer `--no-mount` support,
and a real DataLad snapshot, collection, archive and offline restore round trip.
"""
from pathlib import Path

from harness.session import NB_USER

SMOKE_SCRIPT = Path(__file__).resolve().parent / "smoke_round_trip.py"


def test_sciget_jobs_cli_and_round_trip(session):
    result = session.exec(
        "/opt/conda/bin/python3", "-", user=NB_USER, input=SMOKE_SCRIPT.read_text()
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "SCIGET_JOBS_OK" in result.stdout.splitlines(), out
