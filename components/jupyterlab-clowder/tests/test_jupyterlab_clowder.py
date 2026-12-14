"""jupyterlab-clowder through the notebook server under a nested base URL,
in a session of its own (2 CPUs, 2 GB) since its checks save a temporary
profile and pull/push mock datasets inside the home directory. The checks are
test/jupyterlab-clowder-check.py, which the component's build runs too."""

from pathlib import Path

from harness.session import TOKEN

CHECK = Path(__file__).resolve().parents[3] / "test" / "jupyterlab-clowder-check.py"


def test_clowder_labextension_endpoints(new_session):
    s = new_session(cpus=2, memory="2g", base_url="/user/smoke/")
    run = s.exec(
        "/opt/conda/bin/python3",
        "-",
        f"http://127.0.0.1:8888{s.base_url}",
        TOKEN,
        "/home/jovyan",
        input=CHECK.read_text(),
    )
    assert run.returncode == 0, run.stdout + run.stderr
