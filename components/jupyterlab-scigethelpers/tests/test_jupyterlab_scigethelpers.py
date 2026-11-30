"""jupyterlab-scigethelpers through the notebook server under a nested
base URL, in a session of its own (2 CPUs, 2 GB) since its checks write
CITATIONS.md in the home. The checks are
test/jupyterlab-scigethelpers-check.py, which the component's build runs too:
the extension and its settings are served, every endpoint needs the login,
browser cookies need same-origin requests with the XSRF token, and each
endpoint keeps to its allowlist."""
from pathlib import Path

from harness.session import TOKEN

CHECK = Path(__file__).resolve().parents[3] / "test" / "jupyterlab-scigethelpers-check.py"


def test_scigethelpers_endpoints(new_session):
    s = new_session(cpus=2, memory="2g", base_url="/user/smoke/")
    run = s.exec("/opt/conda/bin/python3", "-", f"http://127.0.0.1:8888{s.base_url}", TOKEN,
                 input=CHECK.read_text())
    assert run.returncode == 0, run.stdout + run.stderr
