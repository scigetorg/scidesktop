"""AI Ready (components/ai-ready) in a session on a home volume, at the
smallest size the workshop is offered at (2 CPUs, 4 GB), under a nested URL
as JupyterHub serves it. The checks of the session through the notebook
server are in test/ai-ready-check.py; they run before and after a restart,
and what the first run created must survive it.

Each lifecycle test is a chain of steps, in order, on a container of its own: each
stop, kill and restart is the state the next step checks. Both chains start
with the first session, whose experiment and DAG run the later steps check.
The two chains run in parallel, one per pytest-xdist worker (test/image-smoke.sh
runs them with -n 2); together they take about 6 minutes.
"""
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from harness.probes import external_ports, http
from harness.session import TOKEN, Session, SessionError, defer_sigterm, docker

CHECK = Path(__file__).resolve().parents[3] / "test" / "ai-ready-check.py"
BASE_URL = "/user/ai-ready-smoke/"
RECOVERY = ("database system was interrupted", "database system was not properly shut down")
TASK_LOGS = 'find ~/.ai-ready/airflow/logs -path "*task_id*" -type f -exec tail -n 20 {} \\;'
# What docker run says when another process took the chosen port first.
PORT_TAKEN = ("address already in use", "port is already allocated")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def launch(ref, volume, tries=5):
    """The session on `volume`, started and published on a free port of this
    machine, and the address its user reaches it at. A port taken between
    free_port() and docker run: its container is removed and the next free
    port tried."""
    for _ in range(tries):
        port = free_port()
        public = f"http://ai-ready.test:{port}"
        s = Session(ref, cpus=2, memory="4g", shm_size="2g", volumes=[f"{volume}:/home/jovyan"], base_url=BASE_URL,
                    env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL, "AI_READY_PUBLIC_ORIGIN": public},
                    options=["-p", f"127.0.0.1:{port}:8888"])
        try:
            return s.launch(), public
        except SessionError as error:
            s.remove()
            if not any(text in str(error) for text in PORT_TAKEN):
                raise
        except BaseException:
            s.remove()
            raise
    raise SessionError(f"no free port for the session in {tries} tries")


@pytest.fixture
def ai_ready(ref):
    """The session and the address its user reaches it at. Not a loopback
    name, as on a hub: ai-ready-check.py resolves names under .test to this
    machine."""
    volume = f"sdtest-home-{uuid.uuid4().hex[:8]}"
    s = None
    try:
        docker("volume", "create", volume)
        s, public = launch(ref, volume)
        yield s.wait(timeout=300), public + BASE_URL
    finally:
        with defer_sigterm():
            if s:
                s.remove()
            docker("volume", "rm", "-f", volume, check=False)


def check(mode, url, timeout=1200):
    """ai-ready-check.py from this machine, with the standard library only."""
    return subprocess.run([sys.executable, str(CHECK), mode, url, TOKEN], capture_output=True, text=True,
                          timeout=timeout)


def session_checks(s, url, when):
    run = check(when, url)
    assert run.returncode == 0, f"session checks ({when}):\n{run.stdout}{run.stderr}"
    # Inside the container: Jupyter's Python has the websocket client.
    run = s.exec("/opt/conda/bin/python", "-", "kernel", f"http://127.0.0.1:8888{BASE_URL}", TOKEN, user=None,
                 input=CHECK.read_text())
    assert run.returncode == 0, f"kernel check ({when}):\n{run.stdout}{run.stderr}"


def recovered(s):
    return [line for line in s.logs().splitlines() if any(text in line for text in RECOVERY)]


def ended(s, seconds):
    """Whether the container exits within `seconds`."""
    try:
        return docker("wait", s.name, check=False, timeout=seconds).stdout.strip() != ""
    except subprocess.TimeoutExpired:
        return False


def first_session(s, url):
    session_checks(s, url, "first")
    # Airflow and MLflow answer only through the notebook server.
    external = external_ports(s, user=None)
    assert external == "8888", f"only 8888 listens externally (got: {external or 'none'})"
    assert s.sh('[ "$(stat -c %a ~/.ai-ready/credentials.json)" = 600 ]', user=None, login=False).returncode == 0, \
        "generated credentials are not private to the user"
    assert s.sh('[ "$(stat -c %a ~/.ai-ready)" = 700 ] && [ "$(stat -c %a ~/.ai-ready/pgpass)" = 600 ]',
                user=None, login=False).returncode == 0, \
        "AI Ready state directory or pgpass file permissions are too broad"
    no_pw_in_argv = s.exec(
        "/opt/conda/bin/python", "-c",
        r"""
import glob, json, os
creds = json.load(open(os.path.expanduser("~/.ai-ready/credentials.json")))
secret = creds["postgres"].encode()
for path in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        data = open(path, "rb").read()
    except OSError:
        continue
    assert secret not in data, f"PostgreSQL password appeared in {path}"
""",
        user=None,
    )
    assert no_pw_in_argv.returncode == 0, f"PostgreSQL password leaked in process cmdline: {no_pw_in_argv.stderr}"


def restart(s, url):
    """A stop gives the services time to finish: PostgreSQL needs no crash
    recovery afterwards."""
    docker("restart", "--time=40", s.name)
    session_checks(s, url, "again")
    assert not recovered(s), f"PostgreSQL did not shut down cleanly when the container stopped: {recovered(s)}"


def server_shutdown(s, url):
    """The notebook server exits on its own (its shutdown API): nothing signals
    the services but the server's exit handler, which still stops them in
    order."""
    since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    check("shutdown", url)
    stopped = ended(s, 60)
    log = docker("logs", "--since", since, s.name, check=False)
    log = log.stdout + log.stderr
    assert stopped and "database system is shut down" in log, \
        "PostgreSQL did not shut down cleanly when the notebook server exited on its own:\n" \
        + "\n".join(log.splitlines()[-8:])
    docker("start", s.name)
    run = check("recovered", url)
    assert run.returncode == 0, f"services do not return after the notebook server's own shutdown:\n{run.stdout}{run.stderr}"
    assert not recovered(s), f"PostgreSQL needed recovery after the notebook server's own shutdown: {recovered(s)}"


def kill(s, url):
    """A killed container leaves PostgreSQL's lock file behind; the next start
    does not mistake it for a running server."""
    docker("kill", s.name)
    docker("start", s.name)
    run = check("recovered", url)
    assert run.returncode == 0, f"services do not return after the container was killed:\n{run.stdout}{run.stderr}"


def service_dies(s, _url):
    """A service that dies takes the session with it, so the failure is seen
    and a restart brings everything back."""
    docker("exec", s.name, "pkill", "-f", "/opt/ai-ready/env/bin/mlflow server", check=False)
    stopped = ended(s, 90)
    log = s.logs()
    if not (stopped and "[ai-ready] FAILED: MLflow exited" in log):
        state = docker("inspect", s.name, "--format", "container: {{.State.Status}}, exit code {{.State.ExitCode}}, "
                       "OOM killed {{.State.OOMKilled}}", check=False).stdout.strip()
        said = [line for line in log.splitlines() if "[ai-ready]" in line][-8:]
        raise AssertionError("the session does not end when a service dies\n" + "\n".join([state, *said]))


def steps(ai_ready, *chain):
    """Each step of `chain` in order on the one session. A failure shows the
    end of the Airflow task logs and of the container's log."""
    s, url = ai_ready
    try:
        for step in chain:
            step(s, url)
    except (AssertionError, subprocess.TimeoutExpired) as failure:
        tasks = s.sh(TASK_LOGS, user=None, login=False).stdout.splitlines()[-60:]
        container = subprocess.run(["docker", "logs", "--tail", "40", s.name], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True).stdout.splitlines()
        raise AssertionError("\n".join([str(failure), "Airflow task logs:", *tasks,
                                         f"Container log ({s.name}):", *container])) from None


def test_ai_ready_restart(ai_ready):
    """The first session, then a restart on the same home."""
    steps(ai_ready, first_session, restart)


def test_ai_ready_stops(ai_ready):
    """The first session, then the notebook server's own shutdown, a kill,
    and a service that dies."""
    steps(ai_ready, first_session, server_shutdown, kill, service_dies)


def test_session_listeners(ai_ready):
    """The owner reaches the session through Jupyter and its private sockets."""
    s, url = ai_ready
    for name in ("airflow", "mlflow"):
        for _ in range(150):
            if http(s, f"/{name}/", "-L", "-H", f"Host: {urlsplit(url).netloc}")[0] == "200":
                break
            time.sleep(2)
        else:
            pytest.fail(f"{name} did not start")
    other = "2001:100"
    check_ports = s.exec("python3", "-c", """
import errno, socket
for port in (8080, 5000, 5432, 8793, 8794, 8974):
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", port)) != errno.ECONNREFUSED:
            print(port)
""", user=other)
    assert check_ports.returncode == 0, check_ports.stderr
    assert not check_ports.stdout, f"other user reached ports {check_ports.stdout.split()}"
    # PostgreSQL records its socket directory on line five.
    runtime = s.out("sed -n '5p' ~/.ai-ready/postgres/postmaster.pid", login=False)
    assert s.exec("stat", "-c", "%a", runtime).stdout.strip() == "700"
    probe = """
import socket, sys
with socket.socket(socket.AF_UNIX) as sock:
    sock.connect(sys.argv[1])
"""
    for name in ("airflow.sock", "mlflow.sock", ".s.PGSQL.5432"):
        path = f"{runtime}/{name}"
        owner = s.exec("python3", "-c", probe, path)
        assert owner.returncode == 0, owner.stderr
        denied = s.exec("python3", "-c", probe, path, user=other)
        assert "PermissionError" in denied.stderr, (name, denied.stderr)
    refused_early(s, url, runtime)


def refused_early(s, url, runtime):
    """MLflow answers another origin's write from the headers alone. With the
    headers the proxy sends, it then still takes the body: a connection closed
    there makes the proxy lose the answer."""
    run = s.exec("/opt/conda/bin/python", "-", f"{runtime}/mlflow.sock", urlsplit(url).netloc, BASE_URL, input="""
import http.client, runpy, socket, sys
from types import SimpleNamespace
from jupyter_server.base.call_context import CallContext
from traitlets.config import Config

path, host, base = sys.argv[1:]
config = Config()
config.ServerProxy.servers = {}
config.ServerApp.jpserver_extensions = {}
runpy.run_path("/etc/scidesktop/jupyter_server_config.d/ai-ready.py", {"c": config})
CallContext.set(CallContext.JUPYTER_HANDLER,
                SimpleNamespace(request=SimpleNamespace(method="POST"), token_authenticated=True))
# The proxy's client closes the connection unless the headers say otherwise.
headers = {"Connection": "close", **config.ServerProxy.servers["mlflow"]["request_headers_override"]()}

body = b"{}"
connection = http.client.HTTPConnection(host)
connection.sock = socket.socket(socket.AF_UNIX)
connection.sock.settimeout(30)
connection.sock.connect(path)
connection.putrequest("POST", base + "mlflow/api/2.0/mlflow/experiments/set-experiment-tag")
for name, value in {**headers, "Origin": "https://elsewhere.example.org",
                    "Content-Type": "application/json", "Content-Length": str(len(body))}.items():
    connection.putheader(name, value)
connection.endheaders()
sock = connection.sock
answer = sock.recv(65536)
assert answer.startswith(b"HTTP/1.1 403 "), answer
sock.settimeout(3)
try:
    while sock.recv(65536):
        pass
    sys.exit("MLflow closed the connection before it had the body")
except TimeoutError:
    sock.sendall(body)
""")
    assert run.returncode == 0, run.stdout + run.stderr
