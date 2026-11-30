"""Probes several image tests share, each run inside a Session's container."""
from harness.session import NB_USER, TOKEN

# Ports listening on anything but loopback, from /proc: the image has no ss.
EXTERNAL_PORTS = """python3 -c "
ports = set()
for f in ('/proc/net/tcp', '/proc/net/tcp6'):
    for line in open(f).readlines()[1:]:
        p = line.split()
        addr, port = p[1].split(':')
        if p[3] == '0A' and addr not in ('0100007F', '00000000000000000000000001000000'):
            ports.add(int(port, 16))
print(' '.join(str(p) for p in sorted(ports)))" """


def external_ports(s, user=NB_USER):
    return s.out(EXTERNAL_PORTS, user=user, login=False)


def http(s, path, *curl, token=TOKEN, timeout=30, user=NB_USER):
    """curl of the notebook server from inside the container: (HTTP code, body).
    `path` is below the server's base URL; `token` None sends no Authorization
    header."""
    auth = ["-H", f"Authorization: token {token}"] if token else []
    run = s.exec("curl", "-s", "-m", str(timeout), "-w", "\\n%{http_code}", *auth, *curl,
                 f"http://127.0.0.1:8888{s.base_url.rstrip('/')}{path}", user=user, timeout=timeout + 30)
    body, _, code = run.stdout.rpartition("\n")
    return code, body


def jupyter_pid_has_no_new_privs(s, user=NB_USER):
    """Whether the Jupyter server process runs with NoNewPrivs=1."""
    return s.sh("""pid=$(pgrep -o -f "[j]upyter-lab|[j]upyter lab")
        [ -n "${pid}" ] && grep -qx "NoNewPrivs:[[:space:]]*1" "/proc/${pid}/status" """,
                user=user, login=False).returncode == 0


def server_env(s):
    """The Jupyter server's environment, which a JupyterLab terminal and what
    the server starts inherit: the image's, with what its start hooks export."""
    environ = s.out('tr "\\0" "\\n" </proc/$(pgrep -o -u "$(id -u)" -f "[j]upyter-lab|[j]upyter lab")/environ',
                    login=False)
    return dict(line.split("=", 1) for line in environ.splitlines() if "=" in line)
