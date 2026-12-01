"""A running image, as the tests drive it.

    s = Session("scidesktop:ci", cpus=2, memory="2g").run()
    s.out("sinfo -h")          # a login shell of the notebook user, in /tmp
    s.stop()                   # the exit code

Every action is a `docker` command, so a test reads like the shell a person
would type to check the same thing.
"""
import contextlib
import signal
import subprocess
import time
import uuid

NB_USER = "jovyan"
TOKEN = "scidesktop-test"

_sigterm_depth = 0
_sigterm_pending = False


def _on_sigterm(signum, frame):
    global _sigterm_pending
    # Ignore later SIGTERMs so teardown cannot be cut short twice.
    signal.signal(signum, signal.SIG_IGN)
    if _sigterm_depth > 0:
        _sigterm_pending = True
        return
    raise KeyboardInterrupt


def install_sigterm_handler():
    """Turn the first SIGTERM into KeyboardInterrupt (deferred while inside
    defer_sigterm(), e.g. fixture teardown), and ignore later ones."""
    signal.signal(signal.SIGTERM, _on_sigterm)


@contextlib.contextmanager
def defer_sigterm():
    """Shield cleanup from a first SIGTERM arriving mid-teardown. If SIGTERM
    arrives inside this block, finish cleanup first, then raise
    KeyboardInterrupt once the outermost cleanup block exits."""
    global _sigterm_depth, _sigterm_pending
    _sigterm_depth += 1
    try:
        yield
    finally:
        _sigterm_depth -= 1
        if _sigterm_depth == 0 and _sigterm_pending:
            _sigterm_pending = False
            raise KeyboardInterrupt


class SessionError(AssertionError):
    pass


def docker(*args, check=True, timeout=None, input=None):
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
        self.env = {"JUPYTER_TOKEN": TOKEN, **(env or {})}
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
    try:
        return docker("run", "--rm", "--name", name, *options, ref, "bash", "-lc" if login else "-c", script,
                      check=False, timeout=timeout)
    finally:
        # A start that hangs outlives the killed docker client, and --rm with it.
        with defer_sigterm():
            docker("rm", "-f", name, check=False)
