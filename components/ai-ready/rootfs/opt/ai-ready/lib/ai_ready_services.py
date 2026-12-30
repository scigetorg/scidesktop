"""One user's AI Ready services: PostgreSQL, MLflow and Airflow.

    ai_ready_services.py run   start the services; stay until one exits or SIGTERM
    ai_ready_services.py env   print the exports notebooks and terminals need

Jupyter proxies the web interfaces over per-session Unix sockets. State (databases,
Airflow logs, MLflow artifacts, generated credentials) lives in ~/.ai-ready.
"""

import base64
from contextlib import suppress
import errno
import fcntl
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple
from urllib.parse import urlsplit

PREFIX = Path("/opt/ai-ready")
ENV_BIN = PREFIX / "env/bin"
AIRFLOW_BIN = PREFIX / "airflow/bin"
UPSTREAM = PREFIX / "upstream"

POSTGRES_PORT = 5432
POSTGRES_USER = "aiready"
DATABASES = ("airflow", "mlflow")

STOP_SECONDS = 25
POSTGRES_STOP_SECONDS = 8


class Session(NamedTuple):
    """Where this session keeps its files and how its browser reaches it."""

    state: Path
    content: Path
    origin: str
    base_path: str
    runtime: Path

    @classmethod
    def from_environ(cls):
        home = Path.home()
        origin = os.environ.get("AI_READY_PUBLIC_ORIGIN", "").strip()
        if not origin:
            public_url = os.environ.get("JUPYTERHUB_PUBLIC_URL", "").strip()
            parts = urlsplit(public_url)
            if parts.scheme and parts.netloc:
                origin = f"{parts.scheme}://{parts.netloc}"
            else:
                origin = "http://127.0.0.1:8888"
        return cls(
            runtime=Path(os.environ["AI_READY_RUNTIME"]),
            state=home / ".ai-ready",
            content=home / "ai-ready",
            origin=origin.rstrip("/"),
            base_path=os.environ.get("JUPYTERHUB_SERVICE_PREFIX", "/").rstrip("/") + "/",
        )

    @property
    def mlflow_path(self):
        return self.base_path + "mlflow"

    @property
    def airflow_path(self):
        return self.base_path + "airflow"


class Service(NamedTuple):
    name: str
    argv: list
    stop_signal: signal.Signals


class Stop(Exception):
    """The session is ending: SIGTERM or SIGINT arrived."""


def log(message):
    print(f"[ai-ready] {message}", flush=True)


def notebook_env(session):
    """What notebooks, terminals and DAG tasks read to find MLflow."""
    return {
        "MLFLOW_TRACKING_URI": database_url(session.runtime, "mlflow"),
        "_MLFLOW_SERVER_ARTIFACT_ROOT": (session.state / "mlflow-artifacts").as_uri(),
        "PGPASSFILE": str(session.state / "pgpass"),
        "MLFLOW_EXTERNAL_URL": session.origin + session.mlflow_path,
    }


def database_url(runtime, database):
    return f"postgresql+psycopg2://{POSTGRES_USER}@/{database}?host={runtime}"


def write_pgpass(state, credentials, runtime):
    """Write a mode-0600 libpq pgpass file so CLI arguments never carry passwords."""
    pgpass = state / "pgpass"
    escaped = credentials["postgres"].replace("\\", "\\\\").replace(":", "\\:")
    line = f"{runtime}:{POSTGRES_PORT}:*:{POSTGRES_USER}:{escaped}\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".pgpass.", dir=state)
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(line)
        os.replace(tmp, pgpass)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.chmod(pgpass, 0o600)
    return pgpass


def base_service_env(session):
    """Common environment shared by PostgreSQL, MLflow, and Airflow (no Airflow secrets)."""
    return {
        **os.environ,
        **notebook_env(session),
        "PATH": f"{AIRFLOW_BIN}:{ENV_BIN}:{os.environ.get('PATH', '')}",
        "PYTHONPATH": str(session.content / "src"),
        "PYTHONUNBUFFERED": "1",
        # MLflow's job workers (for GenAI evaluation, which the workshop does
        # not use) hold about 2 GB between them while idle.
        "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false",
    }


def service_env(session, credentials):
    """Environment for Airflow services (includes Airflow cryptographic secrets)."""
    return {
        **base_service_env(session),
        "AIRFLOW_HOME": str(session.state / "airflow"),
        "AIRFLOW__CORE__EXECUTOR": "LocalExecutor",
        "AIRFLOW__CORE__LOAD_EXAMPLES": "false",
        "AIRFLOW__CORE__DAGS_FOLDER": str(session.content / "dags"),
        "AIRFLOW__CORE__FERNET_KEY": credentials["fernet"],
        # One task at a time bounds the memory the background services use.
        "AIRFLOW__CORE__PARALLELISM": "1",
        "AIRFLOW__CORE__MAX_ACTIVE_RUNS_PER_DAG": "1",
        # The session owner administers their own Airflow.
        "AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_ALL_ADMINS": "true",
        # The SDK needs a URL for the request path. airflow_worker.py selects the socket.
        "AIRFLOW__CORE__EXECUTION_API_SERVER_URL":
            f"http://airflow.invalid{session.airflow_path}/execution/",
        "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": database_url(session.runtime, "airflow"),
        "AIRFLOW__API__BASE_URL": session.origin + session.airflow_path,
        "AIRFLOW__API__SECRET_KEY": credentials["api"],
        "AIRFLOW__API_AUTH__JWT_SECRET": credentials["jwt"],
        "AIRFLOW__DAG_PROCESSOR__PARSING_PROCESSES": "1",
        "AIRFLOW__SCHEDULER__ENABLE_HEALTH_CHECK": "false",
    }


def env_for_service(service, session, credentials):
    """Scope Airflow secrets exclusively to Airflow services."""
    if service.name.startswith("Airflow"):
        return service_env(session, credentials)
    return base_service_env(session)


def services(session):
    """Every service in start order. PostgreSQL is first: the others need it.

    They stop in reverse. SIGINT is PostgreSQL's fast shutdown: it ends open
    connections and writes a checkpoint, where SIGTERM would wait for clients.
    """
    airflow = str(AIRFLOW_BIN / "airflow")
    workers = [str(AIRFLOW_BIN / "python"), str(PREFIX / "lib/airflow_worker.py")]
    return [
        Service("PostgreSQL", [
            str(ENV_BIN / "postgres"), "-D", str(session.state / "postgres"),
            "-h", "", "-p", str(POSTGRES_PORT), "-k", str(session.runtime),
            "-c", "shared_buffers=64MB", "-c", "max_connections=40",
        ], signal.SIGINT),
        Service("MLflow", [
            str(ENV_BIN / "mlflow"), "server", "--workers", "1",
            f"--uvicorn-opts=--uds {session.runtime}/mlflow.sock",
            "--static-prefix", session.mlflow_path,
            "--allowed-hosts", urlsplit(session.origin).netloc,
            "--cors-allowed-origins", session.origin,
            "--backend-store-uri", database_url(session.runtime, "mlflow"),
            "--no-serve-artifacts", "--default-artifact-root", (session.state / "mlflow-artifacts").as_uri(),
        ], signal.SIGTERM),
        Service("Airflow API", [
            str(AIRFLOW_BIN / "uvicorn"), "airflow.api_fastapi.main:app",
            "--uds", str(session.runtime / "airflow.sock"), "--proxy-headers",
        ], signal.SIGTERM),
        # The scheduler and triggerer would each serve task logs on every
        # interface for remote API servers. This one reads the files directly.
        Service("Airflow scheduler", [*workers, "scheduler", "--skip-serve-logs"], signal.SIGTERM),
        Service("Airflow DAG processor", [airflow, "dag-processor"], signal.SIGTERM),
        Service("Airflow triggerer", [*workers, "triggerer", "--skip-serve-logs"], signal.SIGTERM),
    ]


def load_credentials(state):
    """Secrets generated on the first start and kept with the data they protect."""
    file = state / "credentials.json"
    if not file.exists():
        payload = json.dumps({
            "postgres": secrets.token_hex(32),
            "jwt": secrets.token_hex(32),
            "api": secrets.token_hex(32),
            # A Fernet key: 32 random bytes, URL-safe base64.
            "fernet": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        })
        fd, tmp_name = tempfile.mkstemp(prefix=".credentials.", dir=state)
        tmp = Path(tmp_name)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            try:
                os.link(tmp, file)
            except FileExistsError:
                pass
            except OSError:
                try:
                    excl_fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    pass
                else:
                    with os.fdopen(excl_fd, "w", encoding="utf-8") as handle:
                        handle.write(payload)
        finally:
            tmp.unlink(missing_ok=True)
    os.chmod(file, 0o600)
    return json.loads(file.read_text())


def create_cluster(pgdata, credentials):
    if (pgdata / "PG_VERSION").exists():
        return
    # Built beside its final place and moved in, so an interrupted start
    # leaves nothing that looks like a finished cluster.
    new = pgdata.with_name(pgdata.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    with tempfile.NamedTemporaryFile("w", prefix="ai-ready-pw-") as password:
        password.write(credentials["postgres"])
        password.flush()
        subprocess.run([
            str(ENV_BIN / "initdb"), "-D", str(new), "-U", POSTGRES_USER,
            "--encoding=UTF8", "--locale=C",
            "--auth-local=scram-sha-256", "--auth-host=scram-sha-256", f"--pwfile={password.name}",
        ], check=True, stdout=subprocess.DEVNULL)
    new.rename(pgdata)


def remove_stale_lock(pgdata):
    """Drop the lock a killed container left behind.

    PostgreSQL refuses to start while the PID in postmaster.pid is alive. In
    a new container that PID is usually some other process, never the old
    server.
    """
    lock = pgdata / "postmaster.pid"
    try:
        pid = int(lock.read_text().split()[0])
    except (FileNotFoundError, IndexError, ValueError):
        return
    try:
        running = Path(f"/proc/{pid}/comm").read_text().strip() == "postgres"
    except OSError:
        running = False
    if not running:
        log("removing the PostgreSQL lock of a session that did not stop cleanly")
        lock.unlink()


def start(service, env, running):
    log(f"starting {service.name}")
    # Each service gets its own session, so a SIGTERM sent to the container's
    # process group reaches only this supervisor, which stops them in order.
    process = subprocess.Popen(service.argv, env=env, stdin=subprocess.DEVNULL,
                               start_new_session=True)
    running.append((service, process))


def check(running):
    for service, process in running:
        if process.poll() is not None:
            raise RuntimeError(f"{service.name} exited with status {process.returncode}")


def create_databases(runtime, credentials, running):
    import psycopg2
    from psycopg2 import sql

    for _ in range(120):
        check(running)
        try:
            connection = psycopg2.connect(
                host=str(runtime), port=POSTGRES_PORT, user=POSTGRES_USER,
                password=credentials["postgres"], dbname="postgres", connect_timeout=2)
            break
        except psycopg2.OperationalError:
            time.sleep(1)
    else:
        raise RuntimeError("PostgreSQL did not accept connections within 120 seconds")
    connection.autocommit = True
    with connection.cursor() as cursor:
        for database in DATABASES:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            if cursor.fetchone() is None:
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    connection.close()


def prepare_airflow(session, env):
    airflow = str(AIRFLOW_BIN / "airflow")
    subprocess.run([airflow, "db", "migrate"], env=env, check=True, stdin=subprocess.DEVNULL)
    # The workshop's defaults are imported once, so later starts keep what the
    # user changed in the Airflow UI.
    imported = session.state / "airflow-variables-imported"
    if not imported.exists():
        subprocess.run([airflow, "variables", "import", str(UPSTREAM / "variables.json")],
                       env=env, check=True, stdin=subprocess.DEVNULL)
        imported.touch()


def acquire_cluster_lock(state, *, timeout=3.0):
    """Hold an exclusive lock on ~/.ai-ready/.postgres.lock while PostgreSQL runs.

    Prevents a second concurrent session sharing an NFS home from deleting the
    active postmaster.pid and corrupting the cluster, while still releasing
    immediately when a container is SIGKILLed so restart recovery succeeds.
    """
    lock_path = state / ".postgres.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError as err:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise RuntimeError(
                    "another AI Ready session already owns this ~/.ai-ready PostgreSQL cluster"
                ) from err
            time.sleep(0.25)
        except OSError as err:
            if err.errno in (errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOLCK):
                log("filesystem does not support flock; continuing without cross-session PostgreSQL lock")
                return fd
            os.close(fd)
            raise


def serve(session, running):
    session.state.mkdir(mode=0o700, exist_ok=True)
    os.chmod(session.state, 0o700)
    lock_fd = acquire_cluster_lock(session.state)
    try:
        credentials = load_credentials(session.state)
        write_pgpass(session.state, credentials, session.runtime)
        pgdata = session.state / "postgres"
        create_cluster(pgdata, credentials)
        remove_stale_lock(pgdata)
        airflow_env = service_env(session, credentials)
        database, *dependents = services(session)
        try:
            start(database, env_for_service(database, session, credentials), running)
            create_databases(session.runtime, credentials, running)
            prepare_airflow(session, airflow_env)
            for service in dependents:
                start(service, env_for_service(service, session, credentials), running)
            log("services started")
            while True:
                check(running)
                time.sleep(1)
        finally:
            stop(running)
    finally:
        with suppress(OSError):
            os.close(lock_fd)


def stop(running):
    """Stop what depends on PostgreSQL first, then PostgreSQL."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    deadline = time.monotonic() + STOP_SECONDS
    for group, until in ((running[1:], deadline - POSTGRES_STOP_SECONDS), (running[:1], deadline)):
        for service, process in reversed(group):
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, service.stop_signal)
        for service, process in group:
            try:
                process.wait(timeout=max(0.1, until - time.monotonic()))
            except subprocess.TimeoutExpired:
                log(f"{service.name} did not stop in time; killing it")
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    log("services stopped")


def end_session(main_process):
    """End the notebook server too: a session without its services only confuses."""
    try:
        os.kill(main_process, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError:
        log("cannot stop the notebook server from here; restart the session to get the services back")


def run():
    # The start hook launched this from the shell that becomes the notebook
    # server (or setpriv in front of it, when the container started as root).
    main_process = os.getppid()

    def on_signal(signum, _frame):
        raise Stop(signal.Signals(signum).name)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    os.umask(0o077)
    try:
        session = Session.from_environ()
        try:
            serve(session, [])
        finally:
            for name in ("mlflow.sock", "airflow.sock"):
                (session.runtime / name).unlink(missing_ok=True)
            with suppress(OSError):
                session.runtime.rmdir()
    except Stop as reason:
        log(f"stopped by {reason}")
        return 0
    except Exception as error:
        log(f"FAILED: {error}. Ending the session; the lines above say why.")
        end_session(main_process)
        return 1


def main(argv):
    if argv == ["run"]:
        return run()
    if argv == ["env"]:
        for name, value in notebook_env(Session.from_environ()).items():
            print(f"export {name}={shlex.quote(value)}")
        return 0
    if argv == ["env-null"]:
        for name, value in notebook_env(Session.from_environ()).items():
            sys.stdout.write(f"{name}={value}\0")
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
