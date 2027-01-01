"""jupyterlab-slurm in a session under a nested base URL, as JupyterHub serves
it: the patched /jupyterlab_slurm/user handler returns the OS user (and the
numeric UID for a UID without a passwd entry), /jupyterlab_slurm/squeue lists
the session user's held job, auth/XSRF checks fail closed, and disabled or
misconfigured Slurm returns HTTP 503 promptly with a clear message."""
import json
import re
import time
import uuid

import pytest
from harness.probes import http
from harness.session import Session, TOKEN, docker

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
        else:
            pytest.fail("the nested /api did not answer 200 with the token")
        yield s
    finally:
        s.remove()


def test_extension_is_enabled(slurm):
    listed = slurm.out("jupyter labextension list 2>&1", user=None, login=False)
    assert re.search("jupyterlab-slurm .*enabled.*OK", listed), listed


def test_user_handler_returns_the_os_user(slurm):
    """The OS user, not the identity Jupyter makes from the token."""
    code, body = http(slurm, "/jupyterlab_slurm/user", timeout=15, user=None)
    assert code == "200", f"HTTP {code}: {body[:300]}"
    assert json.loads(body)["data"]["user"] == "jovyan"


def test_user_handler_falls_back_to_the_numeric_uid(ref):
    """As a strict HPC or Kubernetes deployment runs it: a UID with no passwd entry."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    try:
        run = docker("run", "--rm", "--name", name, "--user", "23456:100", "--entrypoint", "/opt/conda/bin/python",
                     ref, "-c", FOREIGN_USER, check=False, timeout=120)
    finally:
        docker("rm", "-f", name, check=False)
    assert run.stdout.strip() == "23456", f"got: {run.stdout.strip() or 'empty'}\n{run.stderr[-1000:]}"


def test_squeue_lists_the_session_users_job(slurm):
    wait = slurm.exec("/opt/slurm/bin/slurm-session", "wait")
    assert wait.returncode == 0, f"session Slurm queue is not ready:\n{wait.stdout}{wait.stderr}"
    job_name = f"jlslurm-{uuid.uuid4().hex[:8]}"
    submit = slurm.exec("sbatch", "--parsable", "--hold", f"--job-name={job_name}", "--wrap=sleep 5")
    job_id = submit.stdout.strip().partition(";")[0]
    assert submit.returncode == 0 and job_id.isdigit(), f"no held job submitted:\n{submit.stdout}{submit.stderr}"
    try:
        code, body = http(slurm, "/jupyterlab_slurm/squeue", timeout=15, user=None)
        assert code == "200", f"HTTP {code}: {body[:300]}"
        response = json.loads(body)
        assert response["success"], response
        queue = response["data"]
        jobs = [dict(zip(queue["columns"], row, strict=True)) for row in queue["rows"]]
        assert [(job["NAME"], job["USER"], job["ST"]) for job in jobs if job["JOBID"] == job_id] == [
            (job_name, "jovyan", "PD")
        ], jobs
    finally:
        slurm.exec("scancel", job_id)


def test_auth_and_xsrf_fail_closed(slurm):
    """Unauthenticated requests and cookie-authenticated mutating requests
    without a matching X-XSRFToken header are rejected."""
    for method, path in (
        ("GET", "/jupyterlab_slurm/status"),
        ("GET", "/jupyterlab_slurm/user"),
        ("GET", "/jupyterlab_slurm/ui-config"),
        ("GET", "/jupyterlab_slurm/squeue"),
        ("GET", "/jupyterlab_slurm/sacct"),
        ("GET", "/jupyterlab_slurm/job/1"),
        ("POST", "/jupyterlab_slurm/sbatch"),
        ("PATCH", "/jupyterlab_slurm/scontrol/hold"),
        ("DELETE", "/jupyterlab_slurm/scancel?job_ids=1"),
    ):
        code, _ = http(slurm, path, "-X", method, token=None, timeout=15, user=None)
        assert code in ("302", "401", "403"), f"unauthenticated {method} {path}: HTTP {code}"

    # Exchange the token on /lab for browser session + _xsrf cookies.
    code, raw = http(slurm, f"/lab?token={TOKEN}", "-L", "-b", "", "-D", "-", "-o", "/dev/null",
                     token=None, timeout=15, user=None)
    assert code == "200", f"login via /lab?token=: HTTP {code}\n{raw[:300]}"
    cookies = {}
    for line in raw.splitlines():
        if line.lower().startswith("set-cookie:"):
            pair = line.split(":", 1)[1].strip().split(";", 1)[0]
            if "=" in pair:
                k, v = pair.split("=", 1)
                cookies[k] = v
    assert "_xsrf" in cookies and len(cookies) >= 2, sorted(cookies)
    cookie_hdr = "; ".join(f"{k}={v}" for k, v in cookies.items())
    xsrf = cookies["_xsrf"].strip('"')

    # Cookie + matching X-XSRFToken succeeds on GET and reaches validation (400) on POST.
    code, body = http(
        slurm, "/jupyterlab_slurm/status",
        "-H", f"Cookie: {cookie_hdr}",
        "-H", f"X-XSRFToken: {xsrf}",
        token=None, timeout=15, user=None,
    )
    assert code == "200" and '"success": true' in body, f"cookie+xsrf GET /status: HTTP {code}: {body[:200]}"

    code, body = http(
        slurm, "/jupyterlab_slurm/sbatch",
        "-X", "POST",
        "-H", "Origin: http://127.0.0.1:8888",
        "-H", f"Cookie: {cookie_hdr}",
        "-H", f"X-XSRFToken: {xsrf}",
        "-H", "Content-Type: application/json",
        "-d", "{}",
        token=None, timeout=15, user=None,
    )
    assert code == "400", f"cookie+xsrf POST /sbatch: HTTP {code}: {body[:200]}"

    # Cookie without (or with wrong) X-XSRFToken is refused on mutating endpoints.
    for method, path, extra in (
        ("POST", "/jupyterlab_slurm/sbatch", ("-H", "Content-Type: application/json", "-d", "{}")),
        ("PATCH", "/jupyterlab_slurm/scontrol/hold", ("-H", "Content-Type: application/json", "-d", '{"job_ids":[]}')),
        ("DELETE", "/jupyterlab_slurm/scancel?job_ids=1", ()),
    ):
        code, body = http(
            slurm, path, "-X", method,
            "-H", "Origin: http://127.0.0.1:8888",
            "-H", f"Cookie: {cookie_hdr}",
            *extra,
            token=None, timeout=15, user=None,
        )
        assert code == "403", f"cookie no-xsrf {method} {path}: HTTP {code}: {body[:200]}"
        code, body = http(
            slurm, path, "-X", method,
            "-H", "Origin: http://127.0.0.1:8888",
            "-H", f"Cookie: {cookie_hdr}",
            "-H", "X-XSRFToken: invalid-xsrf-token",
            *extra,
            token=None, timeout=15, user=None,
        )
        assert code == "403", f"cookie bad-xsrf {method} {path}: HTTP {code}: {body[:200]}"


def test_disabled_slurm_returns_clear_errors_promptly(new_session):
    """When SCIDESKTOP_SLURM=no, read/submit endpoints return 503 and
    scancel/scontrol return 200 with success=false and a clear message (so the
    Queue tab toast displays errorMessage), without hanging, while
    unauthenticated access still fails closed."""
    s = new_session(env={"SCIDESKTOP_SLURM": "no"})
    assert http(s, "/jupyterlab_slurm/squeue", token=None, timeout=15)[0] in ("302", "401", "403")
    assert http(s, "/jupyterlab_slurm/status", timeout=15)[0] == "200"
    code, body = http(s, "/jupyterlab_slurm/user", timeout=15)
    assert code == "200" and '"user": "jovyan"' in body, f"HTTP {code}: {body[:200]}"

    t0 = time.monotonic()
    for method, path, extra, expected_code in (
        ("GET", "/jupyterlab_slurm/squeue", (), "503"),
        ("GET", "/jupyterlab_slurm/sacct", (), "503"),
        ("GET", "/jupyterlab_slurm/job/1", (), "503"),
        ("POST", "/jupyterlab_slurm/sbatch", ("-H", "Content-Type: application/json", "-d", '{"inputPath":"/tmp/job.sh"}'), "503"),
        ("PATCH", "/jupyterlab_slurm/scontrol/hold", ("-H", "Content-Type: application/json", "-d", '{"job_ids":["1"]}'), "200"),
        ("DELETE", "/jupyterlab_slurm/scancel?job_ids=1", (), "200"),
    ):
        code, body = http(s, path, "-X", method, *extra, timeout=15)
        parsed = json.loads(body)
        assert code == expected_code, f"disabled {method} {path}: expected {expected_code}, got HTTP {code}: {body[:300]}"
        assert parsed.get("success") is False, parsed
        assert "Slurm is disabled in this session." in (parsed.get("errorMessage") or ""), parsed
    assert time.monotonic() - t0 < 15.0, "disabled Slurm endpoints hung instead of failing fast"


def test_missing_or_empty_slurm_conf_returns_503_promptly(new_session):
    """A nonexistent or empty explicit SLURM_CONF returns 503 immediately
    instead of blocking 60 s in Slurm's s_p_parse_file retry loop, without
    echoing the path."""
    for conf_val in ("", "/nonexistent/private-site/slurm.conf"):
        s = new_session(env={"SLURM_CONF": conf_val})
        t0 = time.monotonic()
        code, body = http(s, "/jupyterlab_slurm/squeue", timeout=15)
        elapsed = time.monotonic() - t0
        parsed = json.loads(body)
        assert code == "503", f"SLURM_CONF={conf_val!r}: HTTP {code}: {body[:300]}"
        assert elapsed < 10.0, f"SLURM_CONF={conf_val!r} blocked for {elapsed:.1f}s"
        assert "configured SLURM_CONF file is missing or unreadable" in (parsed.get("errorMessage") or ""), parsed
        assert "private-site" not in body, body
