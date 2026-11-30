"""The Agent Client Protocol adapters (components/acp-adapters), on the shared
session, as Jupyter AI starts them: each adapter is where Jupyter AI looks for
it and speaks the protocol with the image's own agent. No message goes to a
model. The checks are in test/acp-adapters-check.py, which the component's
build runs too.

NOT TESTED: THE CODEX AND CLAUDE PERSONAS ANSWERING IN A CHAT. THAT NEEDS A
BROWSER AND A SIGNED-IN AGENT.
"""
from pathlib import Path

from harness.probes import server_env

CHECK = Path(__file__).resolve().parents[3] / "test" / "acp-adapters-check.py"


def test_adapters_answer_as_jupyter_ai_starts_them(session):
    """With the notebook server's PATH, which Jupyter AI starts the adapters
    with, in a home of the test's own: the agents write their state to the
    home when an adapter starts them."""
    home = session.out("mktemp -d", login=False)
    try:
        run = session.exec("env", f"PATH={server_env(session)['PATH']}", f"HOME={home}", "/opt/conda/bin/python", "-",
                           input=CHECK.read_text())
    finally:
        session.exec("rm", "-rf", home)
    assert run.returncode == 0, run.stdout + run.stderr
