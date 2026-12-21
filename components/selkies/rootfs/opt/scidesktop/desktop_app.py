"""Authenticated application discovery and launch on the shared Selkies display."""

import asyncio
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time
import uuid

from jupyter_server.auth.decorator import authorized
from jupyter_server.base.handlers import APIHandler
from jupyter_server.utils import url_path_join
from tornado import web

from launch_status import read_trusted_progress, sanitize_text
from scidesktop_apps import action_titles, applications, launch_command
from Xlib import X, display as xdisplay, error as xerror
from Xlib.protocol import event as xevent

RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
# Written by start_desktop.sh: the session's display and its Xvfb's PID, and
# its D-Bus and PulseAudio addresses.
DISPLAY_FILE = os.path.join(RUNTIME_DIR, "display")
SESSION_ENV = os.path.join(RUNTIME_DIR, "desktop.env")
# In the runtime folder: in a /tmp shared with other users, a log file of
# theirs cannot be opened.
DESKTOP_LOG = os.path.join(RUNTIME_DIR, "scidesktop-desktop.log")
WINDOW_WAIT_S = 180
STATUS_DELAY_S = 0.5
EARLY_EXIT_WAIT_S = 0.4
EXIT_GRACE_S = 0.5
FINISHED_TTL_S = 120
STATUS_WINDOW_ROLE = "scidesktop-launch-status"
ERROR_WINDOW_ROLE = "scidesktop-launch-error"
INTERNAL_WINDOW_ROLES = {STATUS_WINDOW_ROLE, ERROR_WINDOW_ROLE}
KEY_RE = re.compile(r"[cd][a-f0-9]{64}")
LAUNCH_ID_RE = re.compile(r"[a-f0-9]{32}")
VALID_STATES = {"starting", "running", "failed", "exited", "timed_out"}


@dataclass
class Launch:
    launch_id: str
    action_key: str
    proc: subprocess.Popen
    started: float
    label: str
    log_path: str
    is_terminal: bool
    windows: list = field(default_factory=list)
    state: str = "starting"
    detail: str = ""
    finished_at: float | None = None
    status_proc: subprocess.Popen | None = None
    reported_early: bool = False
    detached: bool = False


running: dict[str, Launch] = {}
launches: dict[str, Launch] = {}
lock = threading.Lock()
session_lock = threading.Lock()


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
    with session_lock:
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
    try:
        prop = d.screen().root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
        return list(prop.value) if prop else []
    except xerror.XError:
        return []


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


def window_role(d, wid):
    try:
        w = d.create_resource_object("window", wid)
        role = w.get_full_property(d.intern_atom("WM_WINDOW_ROLE"), X.AnyPropertyType)
    except xerror.XError:
        return ""
    if not role:
        return ""
    raw = role.value.decode("utf-8", errors="ignore") if isinstance(role.value, bytes) else str(role.value)
    return raw.rstrip("\x00")


def is_internal_window(d, wid):
    return window_role(d, wid) in INTERNAL_WINDOW_ROLES


def is_main_window(d, wid):
    """A normal, top-level window: not a dialog, splash, transient, or our own
    launch feedback windows."""
    if is_internal_window(d, wid):
        return False
    try:
        w = d.create_resource_object("window", wid)
        if w.get_wm_transient_for():
            return False
        types = w.get_full_property(d.intern_atom("_NET_WM_WINDOW_TYPE"), X.AnyPropertyType)
    except xerror.XError:
        return False
    return not types or d.intern_atom("_NET_WM_WINDOW_TYPE_NORMAL") in types.value


def session_of(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[3])
    except (OSError, IndexError, ValueError):
        return None


def window_pid(d, wid):
    try:
        pid = d.create_resource_object("window", wid).get_full_property(
            d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
        return pid.value[0] if pid and pid.value else None
    except xerror.XError:
        return None


def is_ours(d, wid, proc, *, allow_pidless=True):
    """The window belongs to the launched process: its _NET_WM_PID is in the
    session the launch started. PID-less windows are accepted only when
    unambiguous."""
    pid = window_pid(d, wid)
    if pid is None:
        return allow_pidless
    return session_of(pid) == proc.pid


def _set_state(launch, state, detail=""):
    assert state in VALID_STATES
    with lock:
        launch.state = state
        if detail:
            launch.detail = sanitize_text(detail)
        if state in {"failed", "exited", "timed_out"} and launch.finished_at is None:
            launch.finished_at = time.monotonic()


def _prune_expired_locked(now):
    for lid, item in list(launches.items()):
        if item.finished_at is not None and now - item.finished_at > FINISHED_TTL_S and item.proc.poll() is not None:
            del launches[lid]
            if running.get(item.action_key) is item:
                del running[item.action_key]
            # Keep failed-launch logs so "See <path>" diagnostics remain readable.
            if item.state != "failed":
                try:
                    os.remove(item.log_path)
                except OSError:
                    pass


def _close_status_window(launch):
    proc = launch.status_proc
    if proc is None:
        return
    launch.status_proc = None
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass


def _spawn_status_window(launch, mode="spinner", exit_code=None):
    """Show a compact progress or error window on the desktop.
    Spinners use STATUS_WINDOW_ROLE (noFocusOnMap, ignoreTaskBar); errors use
    ERROR_WINDOW_ROLE so they take focus and appear in the taskbar."""
    role = ERROR_WINDOW_ROLE if mode == "error" else STATUS_WINDOW_ROLE
    args = [
        "xfce4-terminal", "--disable-server",
        "--hide-menubar", "--hide-toolbar", "--hide-scrollbar",
        f"--role={role}",
        "--geometry=68x10" if mode == "error" else "--geometry=64x8",
        f"--title={'Could not start ' if mode == 'error' else 'Starting '}{launch.label}",
        "-x", "/opt/selkies/bin/python", "/opt/scidesktop/launch_status.py",
        mode, launch.label,
    ]
    if mode == "error":
        args.append(str(exit_code))
    args.extend([launch.log_path, "0"])
    try:
        return subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, cwd=os.path.expanduser("~"), env=session_env(),
        )
    except OSError as exc:
        log(f"could not open launch status window ({mode}): {exc}")
        return None


def _competing_starts(launch):
    with lock:
        return any(
            item is not launch and item.state == "starting" and item.proc.poll() is None
            for item in running.values()
        )


def _find_owned_windows(d, before, launch):
    """Return (main_windows, any_owned_windows) newly mapped by launch,
    excluding our own feedback windows and handling disappearing X11 windows."""
    new = [w for w in client_list(d) if w not in before and not is_internal_window(d, w)]
    owned_any = [w for w in new if is_ours(d, w, launch.proc, allow_pidless=False)]
    owned_main = [w for w in owned_any if is_main_window(d, w)]
    if owned_main or owned_any:
        return owned_main, owned_any
    main_candidates = [w for w in new if is_main_window(d, w)]
    pidless = [w for w in main_candidates if window_pid(d, w) is None]
    if len(pidless) == 1 and not _competing_starts(launch):
        return pidless, pidless
    return [], []


def watch_for_window(before, launch):
    """Sole owner of launch lifecycle transitions: maximises the first main
    window, closes the spinner as soon as any owned window (including dialogs)
    appears, reports failures or timeouts, and reaps child processes."""
    d = None
    error_proc = None
    try:
        try:
            d = xdisplay.Display(session_display())
        except Exception as exc:
            log(f"display unavailable while watching {launch.launch_id}: {exc}")
            _set_state(launch, "failed", "Desktop display is unavailable.")
            return

        end = time.monotonic() + WINDOW_WAIT_S
        exited_at = None
        while time.monotonic() < end:
            main, any_owned = _find_owned_windows(d, before, launch)
            if any_owned and launch.status_proc is not None:
                # Dismiss the spinner as soon as any owned window (e.g. a startup dialog) opens.
                _close_status_window(launch)
            if main:
                wid = main[0]
                try:
                    maximise(d, wid)
                    activate(d, wid)
                    d.flush()
                except xerror.XError:
                    pass
                with lock:
                    launch.windows.extend(main)
                    if launch.proc.poll() == 0:
                        launch.detached = True
                _set_state(launch, "running")
                _close_status_window(launch)
                log(f"window 0x{wid:x} maximised")
                return

            rc = launch.proc.poll()
            if rc is not None:
                if rc != 0:
                    _close_status_window(launch)
                    _set_state(launch, "failed", f"Exited with code {rc}")
                    log(f"exited with {rc} before showing a window")
                    with lock:
                        already_reported = launch.reported_early
                    # If POST already returned to the browser, show the failure on the desktop too.
                    if not launch.is_terminal and not already_reported and time.monotonic() - launch.started >= EARLY_EXIT_WAIT_S:
                        error_proc = _spawn_status_window(launch, mode="error", exit_code=rc)
                    return
                if exited_at is None:
                    exited_at = time.monotonic()
                elif time.monotonic() - exited_at >= EXIT_GRACE_S:
                    _close_status_window(launch)
                    if any_owned:
                        with lock:
                            launch.windows.extend(any_owned)
                            launch.detached = True
                        _set_state(launch, "running")
                        log("owned dialog opened after launcher exited 0")
                        return
                    _set_state(launch, "exited")
                    log("exited with 0 before showing a window")
                    return

            if (not launch.is_terminal and launch.status_proc is None
                    and not any_owned and rc is None
                    and time.monotonic() - launch.started >= STATUS_DELAY_S):
                launch.status_proc = _spawn_status_window(launch, mode="spinner")
            time.sleep(0.1)

        _close_status_window(launch)
        _set_state(launch, "timed_out", "Still starting; check your desktop.")
        log(f"no window within {WINDOW_WAIT_S} s")
    finally:
        if d is not None:
            try:
                d.close()
            except Exception:
                pass
        _close_status_window(launch)
        if error_proc is not None:
            error_proc.wait()
        # Reap exited applications even when the user never clicks again.
        launch.proc.wait()
        with lock:
            if launch.state == "running" and not launch.detached:
                launch.state = "exited"
                launch.finished_at = time.monotonic()
            elif launch.state == "starting":
                rc = launch.proc.returncode
                launch.state = "failed" if rc else "exited"
                if rc and not launch.detail:
                    launch.detail = f"Exited with code {rc}"
                launch.finished_at = time.monotonic()
            elif launch.finished_at is None:
                launch.finished_at = time.monotonic()


def get_launch_status(identifier):
    """Return live launch state and sanitized progress for Applications UI."""
    now = time.monotonic()
    with lock:
        _prune_expired_locked(now)
        launch = launches.get(identifier) or running.get(identifier)
        if launch is None:
            return {"status": "idle", "elapsed": 0.0, "detail": ""}
        state = launch.state
        elapsed = round(max(0.0, (launch.finished_at or now) - launch.started), 1)
        detail = launch.detail
        log_path = launch.log_path
    if state == "starting":
        detail = read_trusted_progress(log_path)
    return {"status": state, "elapsed": elapsed, "detail": detail}


def launch_or_raise(key, argv, label=""):
    """Serialize cold starts, and track each action/version independently."""
    ensure_session()
    stale = None
    with lock:
        _prune_expired_locked(time.monotonic())
        existing = running.get(key)
        if existing is not None:
            if existing.proc.poll() is None:
                if existing.windows:
                    d = xdisplay.Display(session_display())
                    try:
                        current = set(client_list(d))
                        for wid in existing.windows:
                            if wid in current and is_ours(d, wid, existing.proc):
                                activate(d, wid)
                                d.flush()
                                return "raised", existing.launch_id
                    finally:
                        d.close()
                elif existing.state == "starting":
                    return "starting", existing.launch_id
                # For timed_out launches whose window was never matched, allow a fresh launch.
            else:
                stale = existing
                del running[key]
    if stale is not None:
        _close_status_window(stale)

    # Prepare command outside the lock (sciget --dry-run can take up to 5s).
    safe_label = sanitize_text(label, max_len=80)
    cmd = launch_command(argv, title=safe_label)
    is_terminal = bool(cmd) and Path(cmd[0]).name == "xfce4-terminal"
    env = session_env()
    env["EESSI_LAUNCH_VERBOSE"] = "1"

    with lock:
        # Re-check after command preparation in case a concurrent click won.
        existing = running.get(key)
        if existing is not None and existing.proc.poll() is None and not existing.windows and existing.state == "starting":
            return "starting", existing.launch_id

        d = xdisplay.Display(session_display())
        try:
            before = set(client_list(d))
        finally:
            d.close()

        launch_id = uuid.uuid4().hex
        path = os.path.join(RUNTIME_DIR, f"desktop-app-{launch_id}.log")
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                        start_new_session=True, cwd=os.path.expanduser("~"), env=env)
        except Exception:
            try:
                os.remove(path)
            except OSError:
                pass
            raise
        launch = Launch(
            launch_id=launch_id,
            action_key=key,
            proc=proc,
            started=time.monotonic(),
            label=safe_label or sanitize_text(argv[-1] if argv else "application", max_len=80),
            log_path=path,
            is_terminal=is_terminal,
        )
        running[key] = launch
        launches[launch_id] = launch
        threading.Thread(target=watch_for_window, args=(before, launch), daemon=True).start()

    # Catch early failures such as a missing module without waiting for slow GUIs.
    try:
        rc = proc.wait(timeout=EARLY_EXIT_WAIT_S)
        if rc:
            with lock:
                launch.reported_early = True
            raise RuntimeError(f"Application exited with code {rc}. See {path}")
    except subprocess.TimeoutExpired:
        pass
    return "started", launch_id


class ApplicationsHandler(APIHandler):
    @web.authenticated
    @authorized(action="read", resource="terminals")
    async def get(self):
        status_id = self.get_argument("status", "")
        if status_id:
            if not (LAUNCH_ID_RE.fullmatch(status_id) or KEY_RE.fullmatch(status_id)):
                raise web.HTTPError(400, "Invalid application ID")
            self.set_header("Cache-Control", "no-store")
            self.finish(await asyncio.to_thread(get_launch_status, status_id))
            return
        data, _ = await asyncio.to_thread(applications, include_catalog=self.get_argument("shortcuts", "") != "1")
        self.set_header("Cache-Control", "no-store")
        self.finish(data)

    @web.authenticated
    @authorized(action="execute", resource="terminals")
    async def post(self):
        body = self.get_json_body()
        key = body.get("id") if isinstance(body, dict) else None
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            raise web.HTTPError(400, "Invalid application ID")
        # Resolve against the current catalog. Never accept paths, commands
        # or arguments from the browser, or run a different build after refresh.
        data, commands = await asyncio.to_thread(applications, include_catalog=key.startswith("c"))
        if key not in commands:
            raise web.HTTPError(409, "This application changed or is unavailable. Refresh the list and try again.")
        label = action_titles(data).get(key, "")
        try:
            status, launch_id = await asyncio.to_thread(launch_or_raise, key, commands[key], label)
        except Exception as exc:
            self.log.exception("Application launch failed")
            raise web.HTTPError(500, "Could not start application: %s", str(exc)) from exc
        self.finish({"status": status, "launchId": launch_id})


def _jupyter_server_extension_points():
    return [{"module": "desktop_app"}]


def _load_jupyter_server_extension(server_app):
    app = server_app.web_app
    path = url_path_join(app.settings["base_url"], "scidesktop", "applications")
    app.add_handlers(".*", [(re.escape(path) + "$", ApplicationsHandler)])
