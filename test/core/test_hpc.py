"""Foreign-UID and HPC starts, on every image.

No root start, no capabilities, Docker's default seccomp and AppArmor, and a
fresh mounted home:

1. OpenShift or Kubernetes foreign UID (--user 12345:0 --group-add 100):
   start.sh registers UID 12345 in /etc/passwd; Slurm finds that UID 12345
   does not own /run/slurm and skips cleanly without hanging; the container
   stops cleanly with exit 0.
2. Strict unprivileged HPC foreign UID (--user 12345:12345, no /etc/passwd
   entry, no group 100, mounted home): Jupyter, the login shell, home
   defaults, the desktop (Selkies, Xvfb, IceWM, PipeWire), T3 Code and
   code-server all work, only port 8888 listens beyond loopback, and the
   container stops cleanly with exit 0.

Commands run as the container's own user and groups (user=None).
"""
import time
import uuid

import pytest
from harness.probes import external_ports, http, jupyter_pid_has_no_new_privs
from harness.session import Session, docker

AI_READY_SKIP = ("strict HPC (no /etc/passwd): skipped on ai-ready image "
                 "(PostgreSQL initdb requires --user <uid>:0, tested above)")


def foreign_session(ref, user, owner, **options):
    """A session as `user`, its home a fresh Docker volume owned by `owner`."""
    volume = f"sdtest-home-{uuid.uuid4().hex[:8]}"
    s = Session(ref, user=user, cpus=2, memory="2g", volumes=[f"{volume}:/home/jovyan"], **options)
    try:
        docker("volume", "create", volume)
        docker("run", "--rm", "--user", "0", "-v", f"{volume}:/home/jovyan", "--entrypoint", "sh", ref,
               "-c", f"chown {owner} /home/jovyan && chmod 0755 /home/jovyan")
        yield s.run()
    finally:
        s.remove()
        docker("volume", "rm", "-f", volume, check=False)


@pytest.fixture(scope="module")
def k8s(ref):
    yield from foreign_session(ref, "12345:0", "12345:100", options=["--group-add", "100"])


@pytest.fixture(scope="module")
def strict(ref):
    """Images with ai-ready run PostgreSQL's initdb at start, which needs an
    /etc/passwd entry (the k8s start covers them)."""
    if docker("run", "--rm", "--entrypoint", "test", ref, "-f", "/opt/scidesktop/manifest.d/ai-ready.json",
              check=False).returncode == 0:
        pytest.skip(AI_READY_SKIP)
    yield from foreign_session(ref, "12345:12345", "12345:12345", env={"HOME": "/home/jovyan"})


def k8s_runs_as_the_foreign_uid(k8s):
    assert k8s.exec("curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8888/api", user=None).returncode == 0
    assert k8s.out("id -u", user=None, login=False) == "12345"
    assert k8s.out("awk '/^CapEff:/ { print $2 }' /proc/1/status", user=None, login=False) == "0000000000000000"
    assert jupyter_pid_has_no_new_privs(k8s, user=None)
    assert k8s.exec("grep", "-q", ":12345:", "/etc/passwd", user=None).returncode == 0, \
        "start.sh did not register UID 12345 in /etc/passwd"


def k8s_slurm_skips_cleanly(k8s):
    """Without a root start, /run/slurm belongs to UID 1000, so Slurm's own
    _prepare_run_dir would reject UID 12345; slurm-session finds that first
    and exits without spinning."""
    time.sleep(2)
    slurm_log = [line for line in k8s.logs().splitlines() if "slurm" in line.lower()]
    assert any("[slurm] not started:" in line and "does not own and write /run/slurm" in line
               for line in slurm_log), "\n".join(slurm_log[-10:])
    for daemon in ("slurmctld", "slurmd"):
        assert k8s.exec("pgrep", "-x", daemon, user=None).returncode != 0, f"{daemon} running"


def k8s_loopback_only_and_clean_stop(k8s):
    assert external_ports(k8s, user=None) == "8888"
    assert k8s.stop() == 0


def strict_shell_and_home(strict):
    assert strict.exec("curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8888/api", user=None).returncode == 0

    def in_home(script):
        run = strict.exec("bash", "-lc", script, user="12345:12345", env={"HOME": "/home/jovyan"},
                          workdir="/home/jovyan")
        return run.stdout + run.stderr

    out = in_home("type -t module >/dev/null && type -t mamba >/dev/null && sciget catalog list >/dev/null"
                  " && echo HPC_SHELL_OK")
    assert "HPC_SHELL_OK" in out.splitlines(), out
    seeded = in_home('for f in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do'
                     ' [ -r "${HOME}/${f}" ] || { echo "missing:${f}"; exit 1; }; done; echo SEEDED_OK')
    assert "SEEDED_OK" in seeded.splitlines(), f"strict HPC: home defaults seeded ({seeded})"


def strict_desktop(strict):
    """The desktop route starts Selkies, Xvfb, IceWM and PipeWire."""
    assert http(strict, "/desktop/", timeout=180, user=None)[0] == "200"
    for proc in ("Xvfb", "icewm", "pipewire"):
        assert strict.exec("pgrep", "-x", proc, user=None).returncode == 0, f"strict HPC: {proc} running"


def strict_t3_code_and_code_server(strict):
    """T3 Code answers 503 with Refresh while it starts, then 200. VS Code
    serves when code-server is in the image."""
    for _ in range(30):
        code = http(strict, "/t3-code/", timeout=30, user=None)[0]
        if code == "200":
            break
        time.sleep(1)
    assert code == "200", f"strict HPC: t3-code serves (HTTP {code})"
    if strict.exec("test", "-f", "/opt/scidesktop/manifest.d/code-server.json", user=None).returncode == 0:
        code = http(strict, "/vscode/", "-L", timeout=120, user=None)[0]
        assert code == "200", f"strict HPC: code-server serves (HTTP {code})"


def strict_loopback_only_and_clean_stop(strict):
    assert external_ports(strict, user=None) == "8888"
    assert strict.stop() == 0


@pytest.mark.ports('hpc-smoke.sh',
                   'k8s foreign UID (12345:0 + group 100): jupyter responds',
                   'k8s: running as UID 12345',
                   'k8s: holds no capabilities',
                   'k8s: Jupyter server runs with NoNewPrivs=1',
                   'k8s: start.sh registered UID 12345 in /etc/passwd',
                   'k8s: slurm skips cleanly without hanging when /run/slurm is owned by another UID',
                   '${label}: only 8888 listens beyond loopback',
                   'k8s: stops cleanly (exit 0)')
def test_k8s_session(k8s):
    """The Kubernetes start, in order: the foreign UID, Slurm skipping, then
    loopback isolation and a clean stop."""
    k8s_runs_as_the_foreign_uid(k8s)
    k8s_slurm_skips_cleanly(k8s)
    k8s_loopback_only_and_clean_stop(k8s)


@pytest.mark.ports('hpc-smoke.sh',
                   'strict HPC UID (12345:12345): jupyter responds',
                   'strict HPC: login shell has module, mamba, and sciget',
                   'strict HPC: home defaults seeded into mounted foreign-UID home',
                   'strict HPC (no /etc/passwd): skipped on ai-ready image (PostgreSQL initdb requires --user <uid>:0, tested above)',
                   'strict HPC: desktop route serves',
                   'strict HPC: ${proc} running',
                   'strict HPC: t3-code serves',
                   'strict HPC: code-server serves',
                   '${label}: only 8888 listens beyond loopback',
                   'strict HPC: stops cleanly (exit 0)')
def test_strict_session(strict):
    """The strict HPC start, in order: shell and home, the desktop, T3 Code and
    VS Code, then loopback isolation with all of them running and a clean stop."""
    strict_shell_and_home(strict)
    strict_desktop(strict)
    strict_t3_code_and_code_server(strict)
    strict_loopback_only_and_clean_stop(strict)
