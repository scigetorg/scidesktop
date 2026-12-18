"""Authenticated application discovery and launch on the shared Selkies display."""

import asyncio
import os
import re
import subprocess
import threading
import time

from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join
from tornado import web

from scidesktop_apps import applications, launch_command
from Xlib import X, display as xdisplay
from Xlib.protocol import event as xevent

RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
# Written by start_desktop.sh: the session's display and its Xvfb's PID, and
# its D-Bus and PulseAudio addresses.
DISPLAY_FILE = os.path.join(RUNTIME_DIR, "display")
SESSION_ENV = os.path.join(RUNTIME_DIR, "desktop.env")
# In the runtime folder: in a /tmp shared with other users, a log file of
# theirs cannot be opened.
DESKTOP_LOG = os.path.join(RUNTIME_DIR, "scidesktop-desktop.log")
WINDOW_WAIT_S = 120
running = {}
lock = threading.Lock()


def log(msg):
    print(f"[desktop-app] {msg}", flush=True)


def wait_for(test, timeout, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def check_runtime_dir():
    """Refuse a runtime folder, or a link to one, that someone else made in a
    shared /tmp (as session.sh does)."""
    os.makedirs(RUNTIME_DIR, mode=0o700, exist_ok=True)
    if {os.lstat(RUNTIME_DIR).st_uid, os.stat(RUNTIME_DIR).st_uid} != {os.getuid()}:
        raise RuntimeError(f"{RUNTIME_DIR} is not ours")
    os.chmod(RUNTIME_DIR, 0o700)


def session_display():
    """The session's display, while the Xvfb recorded for it runs (x_alive in
    session.sh says why)."""
    try:
        with open(DISPLAY_FILE) as f:
            display, pid = f.read().split()
        with open(f"/proc/{int(pid)}/cmdline") as f:
            argv = f.read().split("\0")
        if argv[:2] == ["/usr/bin/Xvfb", display] and os.stat(f"/proc/{int(pid)}").st_uid == os.getuid():
            return display
    except (OSError, ValueError):
        pass
    raise RuntimeError("the desktop session is not running")


def x_alive():
    """The session's X server runs and accepts us."""
    try:
        xdisplay.Display(session_display()).close()
        return True
    except Exception:  # python-xlib raises several types for a refused or missing display
        return False


def ensure_session():
    check_runtime_dir()
    if not x_alive():
        log("starting desktop session")
        with open(DESKTOP_LOG, "ab") as out:
            subprocess.Popen(["/opt/scidesktop/start_desktop.sh"], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=out, start_new_session=True)
    if not wait_for(x_alive, 30):
        raise RuntimeError(f"the desktop did not start; see {DESKTOP_LOG}")
    d = xdisplay.Display(session_display())
    try:
        root = d.screen().root
        check = d.intern_atom("_NET_SUPPORTING_WM_CHECK")
        # A window started before the window manager is never maximised.
        if not wait_for(lambda: root.get_full_property(check, X.AnyPropertyType), 30):
            raise RuntimeError("no window manager on the display")
    finally:
        d.close()
    wait_for(lambda: os.path.exists(SESSION_ENV), 5)


def session_env():
    env = dict(os.environ, DISPLAY=session_display(), XDG_RUNTIME_DIR=RUNTIME_DIR)
    try:
        with open(SESSION_ENV) as f:
            env.update(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    except OSError:
        log(f"no {SESSION_ENV}; the application gets no session bus or audio")
    return env


def client_list(d):
    prop = d.screen().root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
    return list(prop.value) if prop else []


def send_root_message(d, window, atom, data):
    root = d.screen().root
    ev = xevent.ClientMessage(window=window, client_type=d.intern_atom(atom),
                              data=(32, (data + [0] * 5)[:5]))
    root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)


def activate(d, wid):
    # Source 2: a pager or taskbar, which window managers obey without focus
    # stealing prevention.
    send_root_message(d, d.create_resource_object("window", wid), "_NET_ACTIVE_WINDOW",
                      [2, X.CurrentTime, 0])


def maximise(d, wid):
    send_root_message(d, d.create_resource_object("window", wid), "_NET_WM_STATE",
                      [1, d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT"),
                       d.intern_atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2])


def is_main_window(d, wid):
    """A normal, top-level window: not a dialog, splash or transient."""
    w = d.create_resource_object("window", wid)
    if w.get_wm_transient_for():
        return False
    types = w.get_full_property(d.intern_atom("_NET_WM_WINDOW_TYPE"), X.AnyPropertyType)
    return not types or d.intern_atom("_NET_WM_WINDOW_TYPE_NORMAL") in types.value


def session_of(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[3])
    except (OSError, IndexError, ValueError):
        return None


def is_ours(d, wid, proc):
    """The window belongs to the launched process: its _NET_WM_PID is in the
    session the launch started. A window without a PID (some X11 tools)
    is taken as ours."""
    pid = d.create_resource_object("window", wid).get_full_property(
        d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
    return not pid or session_of(pid.value[0]) == proc.pid


def watch_for_window(before, proc, windows):
    """Maximise and raise the first main window the launched process shows."""
    d = xdisplay.Display(session_display())
    try:
        end = time.monotonic() + WINDOW_WAIT_S
        while time.monotonic() < end:
            new = [w for w in client_list(d) if w not in before]
            main = [w for w in new if is_main_window(d, w) and is_ours(d, w, proc)]
            if main:
                wid = main[0]
                maximise(d, wid)
                activate(d, wid)
                d.flush()
                windows.extend(main)
                log(f"window 0x{wid:x} maximised")
                return
            if proc.poll() is not None and not new:
                log(f"exited with {proc.returncode} before showing a window")
                return
            time.sleep(0.1)
        log(f"no window within {WINDOW_WAIT_S} s")
    finally:
        d.close()
        # Reap exited applications even when the user never clicks again.
        proc.wait()


def launch_or_raise(key, argv):
    """Serialize cold starts, and track each action/version independently."""
    with lock:
        ensure_session()
        d = xdisplay.Display(session_display())
        try:
            before = set(client_list(d))
            for old, (proc, _, _) in list(running.items()):
                if proc.poll() is not None:
                    del running[old]
            if key in running:
                proc, windows, started = running[key]
                for wid in windows:
                    if wid in before and is_ours(d, wid, proc):
                        activate(d, wid)
                        d.flush()
                        return "raised"
                if not windows and time.monotonic() - started < WINDOW_WAIT_S:
                    return "starting"
        finally:
            d.close()

        path = os.path.join(RUNTIME_DIR, f"desktop-app-{key}.log")
        with open(path, "ab") as out:
            proc = subprocess.Popen(launch_command(argv), stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                    start_new_session=True, cwd=os.path.expanduser("~"), env=session_env())
        windows = []
        running[key] = (proc, windows, time.monotonic())
        threading.Thread(target=watch_for_window, args=(before, proc, windows), daemon=True).start()
    # Catch early failures such as a missing module without waiting for slow GUIs.
    try:
        if proc.wait(timeout=0.4):
            raise RuntimeError(f"Application exited with code {proc.returncode}. See {path}")
    except subprocess.TimeoutExpired:
        pass
    return "started"


class ApplicationsHandler(APIHandler):
    @web.authenticated
    @authorized(action="read", resource="terminals")
    async def get(self):
        data, _ = await asyncio.to_thread(applications, include_catalog=self.get_argument("shortcuts", "") != "1")
        self.set_header("Cache-Control", "no-store")
        self.finish(data)

    @web.authenticated
    @authorized(action="execute", resource="terminals")
    async def post(self):
        body = self.get_json_body()
        key = body.get("id") if isinstance(body, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[cd][a-f0-9]{64}", key):
            raise web.HTTPError(400, "Invalid application ID")
        # Resolve against the current catalog. Never accept paths, commands
        # or arguments from the browser, or run a different build after refresh.
        _, commands = await asyncio.to_thread(applications, include_catalog=key.startswith("c"))
        if key not in commands:
            raise web.HTTPError(409, "This application changed or is unavailable. Refresh the list and try again.")
        try:
            status = await asyncio.to_thread(launch_or_raise, key, commands[key])
        except Exception as exc:
            self.log.exception("Application launch failed")
            raise web.HTTPError(500, "Could not start application: %s", str(exc)) from exc
        self.finish({"status": status})


def _jupyter_server_extension_points():
    return [{"module": "desktop_app"}]


def _load_jupyter_server_extension(server_app):
    app = server_app.web_app
    path = url_path_join(app.settings["base_url"], "scidesktop", "applications")
    app.add_handlers(".*", [(re.escape(path) + "$", ApplicationsHandler)])
