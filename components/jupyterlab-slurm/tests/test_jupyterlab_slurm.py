"""jupyterlab-slurm in a session under a nested base URL, as JupyterHub serves
it: the patched /jupyterlab_slurm/user handler returns the OS user (and the
numeric UID for a UID without a passwd entry), and /jupyterlab_slurm/squeue
lists the session user's held job, both behind the notebook server's login."""
import re
import time
import uuid

import pytest
from harness.probes import http
from harness.session import Session, docker

BASE_URL = "/user/slurm-smoke/"

# The patched handler's GET, run without a server, as a UID with no passwd entry.
FOREIGN_USER = '''
import json, logging, sys, types
sys.path.append("/opt/jupyterlab-slurm/lib")
import jupyterlab_slurm.handlers as h

class DummyHandler(h.UserFetchHandler):
    def __init__(self):
        self.current_user = types.SimpleNamespace(username="hub-user-not-in-passwd")
        self._serverlog = logging.getLogger("smoke")
        self.payload = None
    def finish(self, chunk=None):
        self.payload = chunk

handler = DummyHandler()
h.UserFetchHandler.get.__wrapped__(handler)
envelope = json.loads(handler.payload)
assert envelope.get("success") is True, envelope
print(envelope["data"]["user"])
'''


@pytest.fixture(scope="module")
def slurm(ref):
    """A session of these tests' own: they submit Slurm jobs."""
    s = Session(ref, shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        s.run()
        # Ready means the nested API answers 200 with the token, not a redirect.
        for _ in range(60):
            if http(s, "/api", user=None)[0] == "200":
                break
            time.sleep(1)
        assert http(s, "/api", user=None)[0] == "200", "the nested /api did not answer 200 with the token"
        yield s
    finally:
        s.remove()


@pytest.mark.ports("jupyterlab-slurm-smoke.sh", "jupyterlab-slurm JupyterLab extension is enabled and OK")
def test_extension_is_enabled(slurm):
    listed = slurm.sh("jupyter labextension list 2>&1", user=None, login=False).stdout
    assert re.search("jupyterlab-slurm .*enabled.*OK", listed), listed


@pytest.mark.ports("jupyterlab-slurm-smoke.sh", "authenticated /jupyterlab_slurm/user returns session OS user (jovyan)",
                   "unauthenticated /jupyterlab_slurm/user is refused (HTTP ${unauth_user})")
def test_user_handler_returns_the_os_user(slurm):
    """The OS user, not the identity Jupyter makes from the token."""
    code, body = http(slurm, "/jupyterlab_slurm/user", timeout=15, user=None)
    assert code == "200" and '"user": "jovyan"' in body, f"HTTP {code}: {body[:300]}"
    code = http(slurm, "/jupyterlab_slurm/user", token=None, timeout=15, user=None)[0]
    assert code in ("302", "401", "403"), f"unauthenticated: HTTP {code}"


@pytest.mark.ports("jupyterlab-slurm-smoke.sh",
                   "patched UserFetchHandler falls back to numeric UID (23456) for foreign UID")
def test_user_handler_falls_back_to_the_numeric_uid(ref):
    """As a strict HPC or Kubernetes deployment runs it: a UID with no passwd entry."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    try:
        run = docker("run", "--rm", "--name", name, "--user", "23456:100", "--entrypoint", "/opt/conda/bin/python",
                     ref, "-c", FOREIGN_USER, check=False, timeout=120)
    finally:
        docker("rm", "-f", name, check=False)
    assert run.stdout.strip() == "23456", f"got: {run.stdout.strip() or 'empty'}\n{run.stderr[-1000:]}"


@pytest.mark.ports("jupyterlab-slurm-smoke.sh", "session Slurm queue is ready", "submitted held Slurm job ${job_id}",
                   "authenticated /jupyterlab_slurm/squeue lists the session user's job",
                   "unauthenticated /jupyterlab_slurm/squeue is refused (HTTP ${unauth})")
def test_squeue_lists_the_session_users_job(slurm):
    wait = slurm.exec("/opt/slurm/bin/slurm-session", "wait")
    assert wait.returncode == 0, f"session Slurm queue is not ready:\n{wait.stdout}{wait.stderr}"
    job_name = f"jlslurm-{uuid.uuid4().hex[:8]}"
    submit = slurm.exec("sbatch", "--parsable", "--hold", f"--job-name={job_name}", "--wrap=sleep 5")
    job_id = submit.stdout.strip()
    try:
        assert submit.returncode == 0 and job_id, f"no held job submitted:\n{submit.stdout}{submit.stderr}"
        code, body = http(slurm, "/jupyterlab_slurm/squeue", timeout=15, user=None)
        assert code == "200" and job_name in body, f"HTTP {code}: {body[:300]}"
        code = http(slurm, "/jupyterlab_slurm/squeue", token=None, timeout=15, user=None)[0]
        assert code in ("302", "401", "403"), f"unauthenticated: HTTP {code}"
    finally:
        if job_id:
            slurm.exec("scancel", job_id)
