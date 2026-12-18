"""The Selkies desktop on a host where users share /tmp, IPC and the network
(Apptainer on a shared node): a second user in the same container stands in
for another user on the node."""
import contextlib
import time

import pytest
from harness.probes import http
from harness.session import Session

OTHER = "other"
OTHER_UID = "1001"
OTHER_PORT = "18899"
# The image sets HOME for every user; on a shared host each has their own.
OTHER_ENV = {"HOME": f"/home/{OTHER}"}


@pytest.fixture(scope="module")
def shared(ref):
    """The notebook user's desktop running on :20, and a second user in the
    same group."""
    s = Session(ref, shm_size="2g")
    try:
        s.run()
        code, body = http(s, "/desktop/", timeout=180)
        assert code == "200", f"/desktop/: HTTP {code}: {body[:300]}"
        added = s.exec("useradd", "-m", "-u", OTHER_UID, "-g", "users", OTHER, user="root")
        assert added.returncode == 0, added.stdout + added.stderr
        yield s
    finally:
        s.remove()


def as_other(s, *argv):
    return s.exec(*argv, user=OTHER, env=OTHER_ENV)


def xrdb_query(s, display, user):
    return s.exec("xrdb", "-query", user=user, env={"DISPLAY": display, **(OTHER_ENV if user == OTHER else {})})


@contextlib.contextmanager
def background(s, user, log, *argv, env=None):
    """`argv` in a process group of its own, its output in `log`, until the
    block ends. Yields a function that gives its exit code, None while it runs."""
    run = s.exec("bash", "-c", 'log=$1; shift; setsid bash -c \'"$@"; echo $? >"$0.rc"\' "$log" "$@"'
                 ' </dev/null >"$log" 2>&1 & echo $!', "-", log, *argv,
                 user=user, env={**(OTHER_ENV if user == OTHER else {}), **(env or {})})
    pgid = run.stdout.strip()
    assert pgid.isdigit(), run.stdout + run.stderr

    def exit_code():
        rc = s.exec("cat", f"{log}.rc", user="root").stdout.strip()
        return int(rc) if rc else None

    try:
        yield exit_code
    finally:
        s.exec("bash", "-c", f"kill -- -{pgid}; sleep 1; kill -KILL -- -{pgid}", user="root")


@contextlib.contextmanager
def desktop(s, user, runtime, display=":20", env=None):
    """start_desktop.sh with its own runtime folder: (display it runs on or
    None, its output)."""
    log = f"{runtime}.log"
    with background(s, user, log, "/opt/scidesktop/start_desktop.sh",
                    env={"XDG_RUNTIME_DIR": runtime, "DISPLAY": display, **(env or {})}) as exit_code:
        for _ in range(120):
            # The exit code is read before the log, so the log of a start that
            # has ended holds all of its output.
            ended = exit_code() is not None
            out = s.exec("cat", log, user="root").stdout
            if "Xvfb ready on " in out:
                yield out.split("Xvfb ready on ")[1].split()[0], out
                return
            if ended:
                break
            time.sleep(0.5)
        yield None, out


def test_other_user_cannot_connect_to_the_desktop(shared):
    assert xrdb_query(shared, ":20", "jovyan").returncode == 0, "the desktop's user reaches :20"
    run = xrdb_query(shared, ":20", OTHER)
    assert run.returncode != 0, f"another user connected to the desktop on :20:\n{run.stdout[:300]}"
    probe = as_other(shared, "/opt/selkies/bin/python", "-c", """
import os, sys, selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import display
try:
    display.Display(":20")
except Exception as e:
    print("refused:", type(e).__name__)
else:
    print("connected")
""")
    assert probe.stdout.startswith("refused:"), probe.stdout + probe.stderr


def test_framebuffer_is_not_shared_memory_others_can_read(shared):
    xvfb = shared.out("pgrep -u jovyan -x Xvfb", login=False)
    assert xvfb.isdigit(), f"one Xvfb of the desktop's user: {xvfb!r}"
    rows = shared.out("cat /proc/sysvipc/shm", user=OTHER, login=False).splitlines()[1:]
    readable = [r for r in rows if r.split()[4] == xvfb and int(r.split()[2], 8) & 0o077]
    assert not readable, f"Xvfb {xvfb} shares memory with group or others:\n" + "\n".join(readable)


def test_other_users_desktop_gets_its_own_display(shared):
    started = as_other(shared, "bash", "-c",
                       f"SELKIES_BASIC_AUTH_PASSWORD=other-test setsid /opt/scidesktop/start_selkies.sh {OTHER_PORT}"
                       " </dev/null >\"${HOME}/start_selkies.log\" 2>&1 &")
    assert started.returncode == 0, started.stdout + started.stderr
    display = ""
    for _ in range(120):
        display = as_other(shared, "bash", "-c", "pid=$(pgrep -o -u \"$(id -u)\" -f -- '[s]elkies --addr=') &&"
                           " tr '\\0' '\\n' </proc/${pid}/environ | sed -n 's/^DISPLAY=//p'").stdout.strip()
        if display:
            break
        time.sleep(1)
    log = as_other(shared, "cat", f"/home/{OTHER}/start_selkies.log", f"/tmp/runtime-{OTHER_UID}/scidesktop-desktop.log").stdout
    assert display, f"the other user's Selkies did not start:\n{log[-2000:]}"
    num = display.lstrip(":").split(".")[0]
    owner = shared.out(f"stat -c %u /tmp/.X11-unix/X{num}", login=False)
    assert owner == OTHER_UID, f"the other user's Selkies streams {display}, an X server of uid {owner}:\n{log[-2000:]}"
    assert num != "20", f"the other user's desktop took :20 from the first:\n{log[-2000:]}"
    assert xrdb_query(shared, display, OTHER).returncode == 0, f"the other user reaches {display}"
    assert xrdb_query(shared, display, "jovyan").returncode != 0, f"jovyan connected to the other user's {display}"
    assert xrdb_query(shared, ":20", "jovyan").returncode == 0, "the first desktop still answers its user on :20"
    status = ""
    for _ in range(60):
        status = as_other(shared, "curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-u", "jovyan:other-test",
                          f"http://127.0.0.1:{OTHER_PORT}/").stdout
        if status == "200":
            break
        time.sleep(1)
    assert status == "200", f"the other user's Selkies answers HTTP {status}:\n{log[-2000:]}"
    terminal = as_other(shared, "bash", "-ic", "echo display=${DISPLAY}").stdout
    assert f"display={display}\n" in terminal, f"a new terminal of the other user, for {display}: {terminal!r}"


# An X server listens on a socket file and on an abstract name, which clients
# try first.
@pytest.mark.parametrize("display,listen", [(":30", []), (":31", ["-nolisten", "unix"])], ids=["both", "abstract"])
def test_desktop_does_not_run_on_another_users_server(shared, display, listen):
    with background(shared, "jovyan", f"/tmp/open{display[1:]}.log",
                    "/usr/bin/Xvfb", display, "-ac", "-noreset", "-screen", "0", "640x480x24", *listen):
        time.sleep(2)
        assert display in shared.out("cat /proc/net/unix", login=False).replace("/tmp/.X11-unix/X", ":"), "it listens"
        with desktop(shared, OTHER, f"/tmp/runtime-victim{display[1:]}", display) as (used, out):
            assert used not in (None, display), f"the desktop of {OTHER} is on {used}:\n{out}"


def test_no_other_user_can_listen_on_a_running_desktops_name(shared):
    run = as_other(shared, "/opt/conda/bin/python", "-c",
                   "import socket; socket.socket(socket.AF_UNIX).bind('\\0/tmp/.X11-unix/X20')")
    assert "Address already in use" in run.stderr, run.stdout + run.stderr


# The Applications launcher, as the Jupyter server loads it.
DESKTOP_APP = "import sys; sys.path.insert(0, '/opt/scidesktop'); import desktop_app; "


def test_applications_open_on_the_users_own_desktop(shared):
    """Another user's open X server and window manager on the display the
    Jupyter server was told about (:20 when start_desktop.sh moved on)."""
    with background(shared, OTHER, "/tmp/squat.log", "bash", "-c",
                    "/usr/bin/Xvfb :32 -ac -screen 0 640x480x24 & sleep 2; DISPLAY=:32 exec icewm"):
        time.sleep(3)
        run = shared.exec("/opt/conda/bin/python", "-c",
                          DESKTOP_APP + "desktop_app.ensure_session(); print(desktop_app.session_env()['DISPLAY'])",
                          env={"DISPLAY": ":32"})
    assert run.returncode == 0 and run.stdout.strip().splitlines()[-1:] == [":20"], \
        f"applications would open on {run.stdout.strip()[-20:]!r}:\n{run.stderr[-1500:]}"


@pytest.mark.parametrize("script", [
    ["/opt/scidesktop/start_desktop.sh"],
    ["/opt/scidesktop/start_selkies.sh", "18898"],
    ["/opt/conda/bin/python", "-c", DESKTOP_APP + "desktop_app.ensure_session()"],
], ids=["start_desktop", "start_selkies", "applications"])
def test_runtime_folder_of_another_user_is_refused(shared, script):
    shared.out("mkdir -p -m 0777 /tmp/planted && chmod 0777 /tmp/planted"
               f" && ln -sf /home/{OTHER}/kept /tmp/planted/scidesktop-desktop.log", login=False)
    as_other(shared, "bash", "-c", "echo kept >~/kept")
    run = as_other(shared, "env", "XDG_RUNTIME_DIR=/tmp/planted", "SELKIES_BASIC_AUTH_PASSWORD=other-test",
                   "timeout", "15", *script)
    assert run.returncode == 1 and "/tmp/planted is not ours" in run.stderr, f"{run.returncode}: {run.stdout}{run.stderr}"
    assert as_other(shared, "cat", f"/home/{OTHER}/kept").stdout == "kept\n"


def test_cookie_is_never_an_argument(shared):
    shared.out("""mkdir -p /tmp/shim && printf '%s\\n' '#!/bin/bash' 'echo "$@" >>/tmp/shim/args' 'exec /usr/bin/xauth "$@"' \
        >/tmp/shim/xauth && chmod +x /tmp/shim/xauth""", login=False)
    path = "/tmp/shim:" + shared.out("echo ${PATH}", login=False)
    with desktop(shared, "jovyan", "/tmp/runtime-args", ":32", env={"PATH": path}) as (used, out):
        assert used, out
        cookie = shared.out("xauth -f /tmp/runtime-args/Xvfb.auth list", login=False).split()[-1]
        args = shared.out("cat /tmp/shim/args", login=False)
        assert len(cookie) == 32 and args, (cookie, args)
        assert cookie not in args, args


def test_second_session_of_a_user_leaves_the_first(shared):
    shared.out("echo 'first.session: yes' | DISPLAY=:20 xrdb -merge", login=False)
    # A record of a server that is gone: the second session has to choose.
    shared.out("mkdir -p -m 0700 /tmp/runtime-second && echo :59 >/tmp/runtime-second/display", login=False)
    with desktop(shared, "jovyan", "/tmp/runtime-second") as (used, out):
        assert "first.session:\tyes" in xrdb_query(shared, ":20", "jovyan").stdout, f"the second session is on {used}:\n{out}"
        assert used not in (None, ":20"), out
    assert "first.session:\tyes" in xrdb_query(shared, ":20", "jovyan").stdout


def test_a_cookie_that_cannot_be_written_ends_the_start(shared):
    with desktop(shared, "jovyan", "/tmp/runtime-nocookie", ":33", env={"XAUTHORITY": "/proc/Xauthority"}) as (used, out):
        assert used is None, out
        assert out.count("cannot write the display's cookie to /proc/Xauthority") == 1, out
