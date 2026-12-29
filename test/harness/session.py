"""A running image, as the tests drive it.

    s = Session("scidesktop:ci", cpus=2, memory="2g").run()
    s.out("sinfo -h")          # a login shell of the notebook user, in /tmp
    s.stop()                   # the exit code

Every action is a `docker` command, so a test reads like the shell a person
would type to check the same thing.
"""
import contextlib
import os
import signal
import subprocess
import sys
import time
import uuid

NB_USER = "jovyan"
TOKEN = "scidesktop-test"
# The tests check the image's own agents, not the releases of the day.
NO_UPDATES = {"SCIDESKTOP_AGENT_UPDATES": "no"}

_teardown_depth = 0
_cleanup_depth = 0
_sigterm_received = False
_pytest_session = None


def _on_sigterm(signum, frame):
    global _sigterm_received
    # Ignore later SIGTERMs so teardown cannot be cut short twice.
    signal.signal(signum, signal.SIG_IGN)
    if _teardown_depth > 0 or _cleanup_depth > 0:
        _sigterm_received = True
        if _pytest_session is not None:
            _pytest_session.shouldstop = "terminated by SIGTERM"
        return
    raise KeyboardInterrupt


def install_sigterm_handler():
    """Turn the first SIGTERM into KeyboardInterrupt while tests run, defer it
    while pytest is tearing down or running a cleanup block so every finalizer
    finishes, and ignore later SIGTERMs."""
    signal.signal(signal.SIGTERM, _on_sigterm)


def bind_pytest_session(pytest_session):
    global _pytest_session, _sigterm_received
    _pytest_session = pytest_session
    _sigterm_received = False


def sigterm_received():
    return _sigterm_received


@contextlib.contextmanager
def in_pytest_teardown():
    """Mark pytest's own teardown phase (pytest_runtest_teardown /
    pytest_sessionfinish). SIGTERM arriving here sets session.shouldstop and
    is not raised as KeyboardInterrupt, so pytest runs every pending finalizer
    to completion before exiting with ExitCode.INTERRUPTED."""
    global _teardown_depth
    _teardown_depth += 1
    try:
        yield
    finally:
        _teardown_depth -= 1


@contextlib.contextmanager
def defer_sigterm():
    """Shield cleanup (e.g. Session.remove() / run_once cleanup) from a first
    SIGTERM. Inside pytest teardown or an active exception-unwinding finally
    block, stopping is handled via session.shouldstop so sibling cleanup steps
    and finalizers still run; otherwise raise KeyboardInterrupt once the
    outermost cleanup block exits."""
    global _cleanup_depth
    _cleanup_depth += 1
    try:
        yield
    finally:
        _cleanup_depth -= 1
        if _cleanup_depth == 0 and _teardown_depth == 0 and _sigterm_received and sys.exc_info()[0] is None:
            raise KeyboardInterrupt


class SessionError(AssertionError):
    pass


def docker(*args, check=True, timeout=None, input=None):
    # Isolate cleanup docker commands in their own session/process group so a
    # process-group SIGTERM aimed at pytest cannot kill `docker rm` / `volume rm`,
    # and retry if a SIGTERM hit the child in the fork()->setsid() window.
    is_cleanup = (
        _teardown_depth > 0
        or _cleanup_depth > 0
        or args[:1] == ("rm",)
        or args[:2] == ("volume", "rm")
    )
    if is_cleanup:
        with defer_sigterm():
            for _ in range(3):
                run = subprocess.run(
                    ["docker", *args],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    input=input,
                    start_new_session=True,
                )
                if run.returncode != -signal.SIGTERM:
                    break
    else:
        run = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, input=input)
    if check and run.returncode:
        raise SessionError(f"docker {' '.join(args[:3])} ... failed ({run.returncode}):\n{run.stderr.strip()}")
    return run


class Session:
    def __init__(self, ref, *, user=None, env=None, cpus=None, memory=None, shm_size="1g",
                 volumes=(), options=(), base_url="/", args=()):
        self.ref = ref
        self.name = f"sdtest-{uuid.uuid4().hex[:8]}"
        self.user = user
        self.env = {"JUPYTER_TOKEN": TOKEN, **NO_UPDATES, **(env or {})}
        # Fusion's nested Docker containers see the sidecar's cgroup. Supply
        # the session size as KubeSpawner does, retaining Docker's flags too.
        if os.environ.get("SMOKE_SPAWNER_LIMITS") == "1":
            if cpus:
                self.env.setdefault("CPU_LIMIT", str(cpus))
            if memory:
                if not memory.endswith("g") or not memory[:-1].isdigit():
                    raise ValueError(f"expected a whole GiB memory size such as 2g, got {memory!r}")
                self.env.setdefault("MEM_LIMIT", str(int(memory[:-1]) * 1024**3))
        self.cpus = cpus
        self.memory = memory
        self.shm_size = shm_size
        self.volumes = volumes      # "source:target[:ro]", as docker run -v takes them
        self.options = options      # any other docker run options, as written
        self.base_url = base_url.rstrip("/") + "/"    # the notebook server's, as JupyterHub sets it
        self.args = args            # start-notebook.py options, which replace the image's command

    def run(self, timeout=180):
        """Starts the container and waits up to `timeout` s for the notebook server."""
        return self.launch().wait(timeout)

    def launch(self):
        """Starts the container, without waiting for the notebook server."""
        cmd = ["run", "-d", "--name", self.name, f"--shm-size={self.shm_size}", *self.options]
        if self.cpus:
            cmd.append(f"--cpus={self.cpus}")
        if self.memory:
            cmd.append(f"--memory={self.memory}")
        if self.user:
            cmd += ["--user", self.user]
        for volume in self.volumes:
            cmd += ["-v", volume]
        for key, value in self.env.items():
            cmd += ["-e", f"{key}={value}"]
        server = [f"--ServerApp.base_url={self.base_url}"] if self.base_url != "/" else []
        server += self.args
        docker(*cmd, self.ref, *(["start-notebook.py", *server] if server else []))
        return self

    def wait(self, timeout=180):
        """Until the notebook server answers inside the container."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if docker("exec", self.name, "curl", "-fsS", "--max-time", "5", "-o", "/dev/null",
                      f"http://127.0.0.1:8888{self.base_url}api", check=False).returncode == 0:
                return self
            if docker("inspect", "-f", "{{.State.Running}}", self.name, check=False).stdout.strip() != "true":
                raise SessionError(f"{self.name} exited before Jupyter answered:\n{self.logs()[-4000:]}")
            time.sleep(0.5)
        raise SessionError(f"Jupyter did not answer in {self.name} within {timeout} s:\n{self.logs()[-4000:]}")

    def stop(self, grace=None):
        """Stops the container as Docker does, waiting `grace` s (default:
        Docker's) before it kills it, and returns its exit code."""
        docker("stop", *([f"--time={grace}"] if grace is not None else []), self.name)
        return int(docker("inspect", "-f", "{{.State.ExitCode}}", self.name).stdout)

    def start(self):
        docker("start", self.name)
        return self.wait()

    def remove(self):
        with defer_sigterm():
            docker("rm", "-f", self.name, check=False)

    def logs(self):
        run = docker("logs", self.name, check=False)
        return run.stdout + run.stderr

    def exec(self, *argv, user=NB_USER, env=None, workdir="/tmp", timeout=600, input=None):
        """Runs a command as `user` (None: the container's own user and groups)
        in `workdir`, with `env` added and `input` on its stdin; never raises
        on its exit code."""
        opts = ["-w", workdir] + (["-u", user] if user else []) + (["-i"] if input is not None else [])
        for key, value in (env or {}).items():
            opts += ["-e", f"{key}={value}"]
        return docker("exec", *opts, self.name, *argv, check=False, timeout=timeout, input=input)

    def sh(self, script, user=NB_USER, login=True, timeout=600):
        """Runs a bash script as `user`, in a login shell by default, in /tmp."""
        return self.exec("bash", "-lc" if login else "-c", script, user=user, timeout=timeout)

    def out(self, script, user=NB_USER, login=True, timeout=600):
        """The script's output, stripped. A failure raises with what it printed."""
        run = self.sh(script, user=user, login=login, timeout=timeout)
        if run.returncode:
            raise SessionError(f"exit {run.returncode} from: {script}\n{run.stdout}{run.stderr}".rstrip())
        return run.stdout.strip()


def run_once(ref, script, *, options=(), login=True, timeout=600):
    """`bash -lc script` (`-c` if not login) in a container of its own, as
    `docker run --rm` starts it: after the image's start hooks, with `options`
    as written. The container is removed even when the run times out."""
    name = f"sdtest-{uuid.uuid4().hex[:8]}"
    no_updates = [part for key, value in NO_UPDATES.items() for part in ("-e", f"{key}={value}")]
    try:
        return docker("run", "--rm", "--name", name, *no_updates, *options, ref, "bash", "-lc" if login else "-c", script,
                      check=False, timeout=timeout)
    finally:
        # A start that hangs outlives the killed docker client, and --rm with it.
        with defer_sigterm():
            docker("rm", "-f", name, check=False)
