"""Authenticated application discovery and launch on the shared Selkies display."""

from __future__ import annotations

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

_XLIB_NAMES = frozenset({"X", "xdisplay", "xerror", "xevent"})
_APPS_NAMES = frozenset({
    "LAUNCH_STATUS",
    "LAUNCH_TERMINAL_ROLE",
    "action_titles",
    "applications",
    "launch_command",
    "resolve_icon_file",
})
_STATUS_NAMES = frozenset({
    "EVENT_GUI_OPEN",
    "EVENT_READY",
    "EVENT_TIMED_OUT",
    "PROGRESS_ENV",
    "ProcessTracker",
    "append_trusted_progress",
    "read_launch_event",
    "read_trusted_progress",
    "sanitize_text",
})
_xlib_loaded = False
_apps_loaded = False
_status_loaded = False


def _ensure_xlib():
    global _xlib_loaded
    if not _xlib_loaded:
        from Xlib import X as _X, display as _xdisplay, error as _xerror
        from Xlib.protocol import event as _xevent
        for name, val in (("X", _X), ("xdisplay", _xdisplay), ("xerror", _xerror), ("xevent", _xevent)):
            globals().setdefault(name, val)
        _xlib_loaded = True


def _ensure_apps():
    global _apps_loaded
    if not _apps_loaded:
        import scidesktop_apps as _sa
        for name in _APPS_NAMES:
            globals().setdefault(name, getattr(_sa, name))
        _apps_loaded = True


def _ensure_status():
    global _status_loaded
    if not _status_loaded:
        import launch_status as _ls
        for name in _STATUS_NAMES:
            globals().setdefault(name, getattr(_ls, name))
        _status_loaded = True


def __getattr__(name):
    if name in _XLIB_NAMES:
        _ensure_xlib()
        return globals()[name]
    if name in _APPS_NAMES:
        _ensure_apps()
        return globals()[name]
    if name in _STATUS_NAMES:
        _ensure_status()
        return globals()[name]
    if name == "INTERNAL_WINDOW_ROLES":
        return _internal_window_roles()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _lazy(name):
    if name in globals():
        return globals()[name]
    return __getattr__(name)


def _internal_window_roles():
    return {STATUS_WINDOW_ROLE, ERROR_WINDOW_ROLE, _lazy("LAUNCH_TERMINAL_ROLE")}

RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", f"/tmp/runtime-{os.getuid()}")
# Written by start_desktop.sh: the session's display and its Xvfb's PID, and
# its D-Bus and PulseAudio addresses.
DISPLAY_FILE = os.path.join(RUNTIME_DIR, "display")
SESSION_ENV = os.path.join(RUNTIME_DIR, "desktop.env")
# In the runtime folder: in a /tmp shared with other users, a log file of
# theirs cannot be opened.
DESKTOP_LOG = os.path.join(RUNTIME_DIR, "scidesktop-desktop.log")
WINDOW_WAIT_S = 600
STATUS_DELAY_S = 0.5
EARLY_EXIT_WAIT_S = 0.4
EXIT_GRACE_S = 0.5
FINISHED_TTL_S = 120
STATUS_WINDOW_ROLE = "scidesktop-launch-status"
ERROR_WINDOW_ROLE = "scidesktop-launch-error"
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
    progress_path: str = ""
    expects_gui: bool = True
    has_runner: bool = False
    is_eessi: bool = False
    windows: list = field(default_factory=list)
    wrapper_wid: int | None = None
    state: str = "starting"
    detail: str = ""
    finished_at: float | None = None
    status_proc: subprocess.Popen | None = None
    status_spawned: bool = False
    tracker: object | None = None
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
        _lazy("xdisplay").Display(session_display()).close()
        return True
    except Exception:  # python-xlib raises several types for a refused or missing display
        return False


def ensure_session():
    x_mod = _lazy("X")
    with session_lock:
        check_runtime_dir()
        if not x_alive():
            log("starting desktop session")
            with open(DESKTOP_LOG, "ab") as out:
                child_env = dict(os.environ)
                child_env.pop("SELKIES_BASIC_AUTH_PASSWORD", None)
                subprocess.Popen(["/opt/scidesktop/start_desktop.sh"], stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=out, env=child_env, start_new_session=True)
        if not wait_for(x_alive, 30):
            raise RuntimeError(f"the desktop did not start; see {DESKTOP_LOG}")
        d = _lazy("xdisplay").Display(session_display())
        try:
            root = d.screen().root
            check = d.intern_atom("_NET_SUPPORTING_WM_CHECK")
            # A window started before the window manager is never maximised.
            if not wait_for(lambda: root.get_full_property(check, x_mod.AnyPropertyType), 30):
                raise RuntimeError("no window manager on the display")
        finally:
            d.close()
        wait_for(lambda: os.path.exists(SESSION_ENV), 5)


def session_env():
    env = dict(os.environ, DISPLAY=session_display(), XDG_RUNTIME_DIR=RUNTIME_DIR)
    env.pop("SELKIES_BASIC_AUTH_PASSWORD", None)
    try:
        with open(SESSION_ENV) as f:
            env.update(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
    except OSError:
        log(f"no {SESSION_ENV}; the application gets no session bus or audio")
    return env


def client_list(d):
    try:
        prop = d.screen().root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), _lazy("X").AnyPropertyType)
        return list(prop.value) if prop else []
    except _lazy("xerror").XError:
        return []


def send_root_message(d, window, atom, data):
    x_mod = _lazy("X")
    root = d.screen().root
    ev = _lazy("xevent").ClientMessage(window=window, client_type=d.intern_atom(atom),
                                       data=(32, (data + [0] * 5)[:5]))
    root.send_event(ev, event_mask=x_mod.SubstructureRedirectMask | x_mod.SubstructureNotifyMask)


# d.sync() after these, not d.flush(): if the connection closes before the X
# server has read the message, the message can be lost.
def activate(d, wid):
    # Source 2: a pager or taskbar, which window managers obey without focus
    # stealing prevention.
    send_root_message(d, d.create_resource_object("window", wid), "_NET_ACTIVE_WINDOW",
                      [2, _lazy("X").CurrentTime, 0])


def maximise(d, wid):
    send_root_message(d, d.create_resource_object("window", wid), "_NET_WM_STATE",
                      [1, d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT"),
                       d.intern_atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2])


def iconify(d, wid):
    # ICCCM IconicState (3): minimize a launch wrapper terminal without
    # closing or signalling the GUI application running beneath it.
    send_root_message(d, d.create_resource_object("window", wid), "WM_CHANGE_STATE", [3])


def window_role(d, wid):
    try:
        w = d.create_resource_object("window", wid)
        role = w.get_full_property(d.intern_atom("WM_WINDOW_ROLE"), _lazy("X").AnyPropertyType)
    except _lazy("xerror").XError:
        return ""
    if not role:
        return ""
    raw = role.value.decode("utf-8", errors="ignore") if isinstance(role.value, bytes) else str(role.value)
    return raw.rstrip("\x00")


def window_class(d, wid):
    try:
        cls = d.create_resource_object("window", wid).get_wm_class()
    except Exception:
        # python-xlib raises TypeError on COMPOUND_TEXT WM_CLASS properties in
        # addition to XError for vanished windows; never kill the watcher thread.
        return ()
    if not cls:
        return ()
    return tuple(str(part).lower() for part in cls if part)


def is_internal_window(d, wid):
    roles = _internal_window_roles()
    if window_role(d, wid) in roles:
        return True
    return any(part in roles for part in window_class(d, wid))


def is_main_window(d, wid):
    """A normal, top-level window: not a dialog, splash, transient, or our own
    launch feedback windows."""
    if is_internal_window(d, wid):
        return False
    try:
        w = d.create_resource_object("window", wid)
        if w.get_wm_transient_for():
            return False
        types = w.get_full_property(d.intern_atom("_NET_WM_WINDOW_TYPE"), _lazy("X").AnyPropertyType)
    except _lazy("xerror").XError:
        return False
    return not types or d.intern_atom("_NET_WM_WINDOW_TYPE_NORMAL") in types.value


def _stat_ppid_sid(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
            return int(fields[1]), int(fields[3])
    except (OSError, IndexError, ValueError):
        return None, None


def session_of(pid):
    return _stat_ppid_sid(pid)[1]


def is_descendant(pid, ancestor_pid, max_depth=32):
    """Return True if pid is ancestor_pid, in its session, or descends from it."""
    cur = pid
    seen = set()
    for _ in range(max_depth):
        if cur is None or cur <= 1 or cur in seen:
            return False
        if cur == ancestor_pid:
            return True
        seen.add(cur)
        ppid, sid = _stat_ppid_sid(cur)
        if sid == ancestor_pid:
            return True
        cur = ppid
    return False


def window_pid(d, wid):
    try:
        pid = d.create_resource_object("window", wid).get_full_property(
            d.intern_atom("_NET_WM_PID"), _lazy("X").AnyPropertyType)
        return pid.value[0] if pid and pid.value else None
    except _lazy("xerror").XError:
        return None


def is_ours(d, wid, proc, *, allow_pidless=True):
    """The window belongs to the launched process: its _NET_WM_PID is in the
    session or process tree the launch started. PID-less windows are accepted
    only when unambiguous."""
    pid = window_pid(d, wid)
    if pid is None:
        return allow_pidless
    return session_of(pid) == proc.pid or is_descendant(pid, proc.pid)


def _set_state(launch, state, detail=""):
    assert state in VALID_STATES
    with lock:
        launch.state = state
        if detail:
            launch.detail = _lazy("sanitize_text")(detail)
        if state in {"failed", "exited", "timed_out"} and launch.finished_at is None:
            launch.finished_at = time.monotonic()


def _prune_expired_locked(now):
    for lid, item in list(launches.items()):
        if item.finished_at is not None and now - item.finished_at > FINISHED_TTL_S and item.proc.poll() is not None:
            del launches[lid]
            if running.get(item.action_key) is item:
                del running[item.action_key]
            # Always remove the dedicated progress file; keep failed-launch logs
            # so "See <path>" diagnostics remain readable.
            if item.progress_path:
                try:
                    os.remove(item.progress_path)
                except OSError:
                    pass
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
    """Show a centered, HiDPI-aware progress or error card on the desktop.
    Spinners use STATUS_WINDOW_ROLE (noFocusOnMap, ignoreTaskBar, layer OnTop,
    borderless); errors use ERROR_WINDOW_ROLE so they take focus and appear in
    the taskbar."""
    ui_mode = "gui-error" if mode == "error" else "gui-spinner"
    args = [
        "/opt/selkies/bin/python", _lazy("LAUNCH_STATUS"),
        ui_mode, launch.label,
    ]
    if mode == "error":
        args.append(str(exit_code))
        args.extend([launch.log_path, "0"])
    else:
        args.extend([launch.log_path, "0", str(launch.proc.pid), "1" if launch.is_eessi else "0"])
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


def _find_wrapper_window(d, before, launch):
    """Locate the launch-wrapper terminal window for terminal-wrapped GUI launches."""
    term_role = _lazy("LAUNCH_TERMINAL_ROLE")
    for w in client_list(d):
        if w in before:
            continue
        if window_role(d, w) == term_role and is_ours(d, w, launch.proc, allow_pidless=False):
            return w
    return None


def _is_ambiguous_pid_candidate(d, wid):
    """True when a window has no _NET_WM_PID or reports a container-namespaced
    PID (PID 1 or absent from the outer /proc)."""
    pid = window_pid(d, wid)
    if pid is None or pid == 1:
        return True
    return session_of(pid) is None


def _allow_ambiguous_fallback(launch):
    """Accept a PID-less/namespaced window only while no other launch is starting
    and the application itself is starting: reported by a runner, seen in the
    process tree for EESSI. An app opened during a download is not stolen."""
    if _competing_starts(launch):
        return False
    if launch.has_runner:
        if not launch.progress_path:
            return False
        marker = _lazy("read_trusted_progress")(launch.progress_path, allow_eessi=False, allow_scidesktop=True)
        if not marker or marker.startswith("Waiting for download") or marker.startswith("Downloading"):
            return False
        return (
            "Apptainer" in marker
            or marker.startswith("Starting ")
            or marker.startswith("Verifying ")
        )
    if launch.is_eessi and launch.tracker is not None:
        return launch.tracker.has_app_activity()
    return True


def _find_owned_windows(d, before, launch):
    """Return (main_windows, any_owned_windows) newly mapped by launch,
    excluding our own feedback/wrapper windows and handling disappearing X11 windows."""
    new = [w for w in client_list(d) if w not in before and not is_internal_window(d, w)]
    owned_any = [w for w in new if is_ours(d, w, launch.proc, allow_pidless=False)]
    owned_main = [w for w in owned_any if is_main_window(d, w)]
    if owned_main or owned_any:
        return owned_main, owned_any
    main_candidates = [w for w in new if is_main_window(d, w)]
    unmatched_pid = [w for w in main_candidates if _is_ambiguous_pid_candidate(d, w)]
    if len(unmatched_pid) == 1 and _allow_ambiguous_fallback(launch):
        return unmatched_pid, unmatched_pid
    return [], []


def watch_for_window(before, launch):
    """Sole owner of launch lifecycle transitions: maximises the first main
    window, closes the spinner as soon as any owned window (including dialogs)
    appears, reports failures or timeouts, and reaps child processes."""
    xerr = _lazy("xerror").XError
    d = None
    error_proc = None
    try:
        try:
            d = _lazy("xdisplay").Display(session_display())
        except Exception as exc:
            log(f"display unavailable while watching {launch.launch_id}: {exc}")
            _set_state(launch, "failed", "Desktop display is unavailable.")
            return

        end = time.monotonic() + WINDOW_WAIT_S
        exited_at = None
        terminal_maximised = False
        last_sample_ts = 0.0
        last_tick_ts = time.monotonic()
        while time.monotonic() < end:
            tick_now = time.monotonic()
            tick_dt = max(0.0, tick_now - last_tick_ts)
            last_tick_ts = tick_now
            if launch.tracker is not None and tick_now - last_sample_ts >= 1.0:
                last_sample_ts = tick_now
                launch.tracker.sample()
            # Do not count download prompt / container pull time against the
            # window-wait deadline.
            if launch.has_runner and launch.progress_path:
                runner_marker = _lazy("read_trusted_progress")(
                    launch.progress_path, allow_eessi=False, allow_scidesktop=True,
                )
                if runner_marker.startswith("Waiting for download") or runner_marker.startswith("Downloading"):
                    end += tick_dt
            # For terminal-wrapped GUI launches, maximise and bring the
            # prompt/progress terminal forward once when it maps, and keep
            # watching for the real GUI window.
            if launch.expects_gui and launch.has_runner and launch.wrapper_wid is None:
                wid = _find_wrapper_window(d, before, launch)
                if wid is not None:
                    with lock:
                        launch.wrapper_wid = wid
                    try:
                        maximise(d, wid)
                        activate(d, wid)
                        d.sync()
                    except xerr:
                        pass

            # Surface runner-reported lifecycle events (terminal READY or early FAILED
            # while the terminal is still waiting on "Press Enter to close.").
            if launch.has_runner and launch.progress_path:
                ev, ev_detail = _lazy("read_launch_event")(launch.progress_path)
                if ev == "FAILED":
                    _close_status_window(launch)
                    _set_state(launch, "failed", ev_detail or "Application failed to start")
                    log(f"runner reported failure: {ev_detail}")
                    return
                if not launch.expects_gui and ev == _lazy("EVENT_READY") and terminal_maximised:
                    _set_state(launch, "running")
                    log("terminal launch ready")
                    return

            main, any_owned = _find_owned_windows(d, before, launch)
            if any_owned and launch.status_proc is not None:
                # Dismiss the spinner as soon as any owned window (e.g. a startup dialog) opens.
                _close_status_window(launch)

            if main:
                wid = main[0]
                if not terminal_maximised:
                    try:
                        maximise(d, wid)
                        activate(d, wid)
                        d.sync()
                    except xerr:
                        pass
                    with lock:
                        if wid not in launch.windows:
                            launch.windows.extend(main)
                        if launch.proc.poll() == 0:
                            launch.detached = True
                if launch.expects_gui:
                    if launch.has_runner and launch.progress_path:
                        _lazy("append_trusted_progress")(launch.progress_path, _lazy("EVENT_GUI_OPEN"))
                        if launch.wrapper_wid is not None:
                            try:
                                iconify(d, launch.wrapper_wid)
                                d.sync()
                            except xerr:
                                pass
                    _set_state(launch, "running")
                    _close_status_window(launch)
                    log(f"window 0x{wid:x} maximised")
                    return
                if not launch.has_runner:
                    _set_state(launch, "running")
                    log(f"window 0x{wid:x} maximised")
                    return
                # Runner-wrapped terminal is now visible and maximised; keep watching
                # until launch_status.py reports READY (or FAILED / exit).
                if not terminal_maximised:
                    terminal_maximised = True
                    log(f"window 0x{wid:x} maximised")

            rc = launch.proc.poll()
            if rc is not None:
                if rc != 0:
                    _close_status_window(launch)
                    _set_state(launch, "failed", f"Exited with code {rc}")
                    log(f"exited with {rc} before showing a window")
                    with lock:
                        already_reported = launch.reported_early
                    # If POST already returned to the browser, show the failure on the desktop too
                    # (runner-wrapped terminals already keep the error open in their own terminal).
                    if (not launch.is_terminal and not launch.has_runner
                            and not already_reported
                            and time.monotonic() - launch.started >= EARLY_EXIT_WAIT_S):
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

            if (launch.expects_gui and not launch.is_terminal and not launch.has_runner
                    and not launch.status_spawned
                    and not any_owned and rc is None
                    and time.monotonic() - launch.started >= STATUS_DELAY_S):
                launch.status_spawned = True
                launch.status_proc = _spawn_status_window(launch, mode="spinner")
            time.sleep(0.1)

        _close_status_window(launch)
        if launch.has_runner and launch.progress_path:
            _lazy("append_trusted_progress")(launch.progress_path, _lazy("EVENT_TIMED_OUT"))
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
        progress_path = launch.progress_path
        has_runner = launch.has_runner
        is_eessi = launch.is_eessi
        tracker = launch.tracker
    if state == "starting":
        read_progress = _lazy("read_trusted_progress")
        if has_runner:
            marker = (
                read_progress(progress_path, allow_eessi=False, allow_scidesktop=True)
                if progress_path
                else ""
            )
            detail = marker or "Starting on your desktop..."
        else:
            # Stop trusting [eessi] lines from the shared app log once the target
            # application binary has started (after eessi-launch exec's).
            eessi_still_loading = is_eessi and (tracker is None or not tracker.has_app_activity())
            marker = (
                read_progress(log_path, allow_eessi=True, allow_scidesktop=False)
                if eessi_still_loading
                else ""
            )
            if tracker is not None:
                snap = tracker.sample(marker, now=now)
                detail = snap["summary"] or marker
            else:
                detail = marker
    return {"status": state, "elapsed": elapsed, "detail": detail}


def _has_launch_runner(cmd):
    return _lazy("LAUNCH_STATUS") in cmd


def _reuse_existing_locked(key):
    """Inspect any active launch for key under lock. Returns (result_tuple, stale_launch)."""
    existing = running.get(key)
    if existing is None:
        return None, None
    if existing.proc.poll() is not None:
        del running[key]
        return None, existing
    if existing.state == "running" and existing.windows:
        d = _lazy("xdisplay").Display(session_display())
        try:
            current = set(client_list(d))
            for wid in existing.windows:
                if wid in current and is_ours(d, wid, existing.proc):
                    activate(d, wid)
                    d.sync()
                    return ("raised", existing.launch_id), None
        finally:
            d.close()
    elif existing.state == "starting" or (existing.state == "timed_out" and existing.has_runner):
        focus_wid = existing.wrapper_wid or (existing.windows[0] if existing.windows else None)
        if focus_wid is not None:
            d = _lazy("xdisplay").Display(session_display())
            try:
                if focus_wid in set(client_list(d)):
                    activate(d, focus_wid)
                    d.sync()
            except _lazy("xerror").XError:
                pass
            finally:
                d.close()
        return ("starting", existing.launch_id), None
    # For timed_out launches whose window was never matched, allow a fresh launch.
    return None, None


def launch_or_raise(key, argv, label=""):
    """Serialize cold starts, and track each action/version independently."""
    ensure_session()
    with lock:
        _prune_expired_locked(time.monotonic())
        reused, stale = _reuse_existing_locked(key)
    if stale is not None:
        _close_status_window(stale)
    if reused is not None:
        return reused

    # Prepare command outside the lock (sciget --dry-run can take up to 5s).
    sanitize = _lazy("sanitize_text")
    safe_label = sanitize(label, max_len=80)
    cmd = _lazy("launch_command")(argv, title=safe_label)
    is_terminal = bool(cmd) and Path(cmd[0]).name == "xfce4-terminal"
    has_runner = _has_launch_runner(cmd)
    expects_gui = (not is_terminal) or (f"--role={_lazy('LAUNCH_TERMINAL_ROLE')}" in cmd)
    is_eessi = bool(argv) and Path(argv[0]).name == "eessi-launch"
    env = session_env()
    env["EESSI_LAUNCH_VERBOSE"] = "1"

    stale2 = None
    with lock:
        # Re-apply the full existing-launch check after command preparation.
        reused, stale2 = _reuse_existing_locked(key)
        if reused is not None:
            result = reused
        else:
            result = None
            d = _lazy("xdisplay").Display(session_display())
            try:
                before = set(client_list(d))
            finally:
                d.close()

            launch_id = uuid.uuid4().hex
            path = os.path.join(RUNTIME_DIR, f"desktop-app-{launch_id}.log")
            progress_path = ""
            try:
                if has_runner:
                    progress_path = os.path.join(RUNTIME_DIR, f"desktop-app-{launch_id}.progress")
                    pfd = os.open(progress_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                    os.close(pfd)
                    env[_lazy("PROGRESS_ENV")] = progress_path
                fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as out:
                    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                            start_new_session=True, cwd=os.path.expanduser("~"), env=env)
            except Exception:
                for p in (path, progress_path):
                    if p:
                        try:
                            os.remove(p)
                        except OSError:
                            pass
                raise
            display_label = safe_label or sanitize(argv[-1] if argv else "application", max_len=80)
            tracker = None if has_runner else _lazy("ProcessTracker")(
                proc.pid, label=display_label, mode="gui" if expects_gui else "terminal",
            )
            launch = Launch(
                launch_id=launch_id,
                action_key=key,
                proc=proc,
                started=time.monotonic(),
                label=display_label,
                log_path=path,
                progress_path=progress_path,
                is_terminal=is_terminal,
                expects_gui=expects_gui,
                has_runner=has_runner,
                is_eessi=is_eessi,
                tracker=tracker,
            )
            running[key] = launch
            launches[launch_id] = launch
            threading.Thread(target=watch_for_window, args=(before, launch), daemon=True).start()
    if stale2 is not None:
        _close_status_window(stale2)
    if result is not None:
        return result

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
        data, _ = await asyncio.to_thread(_lazy("applications"), include_catalog=self.get_argument("shortcuts", "") != "1")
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
        data, commands = await asyncio.to_thread(_lazy("applications"), include_catalog=key.startswith("c"))
        if key not in commands:
            raise web.HTTPError(409, "This application changed or is unavailable. Refresh the list and try again.")
        label = _lazy("action_titles")(data).get(key, "")
        try:
            status, launch_id = await asyncio.to_thread(launch_or_raise, key, commands[key], label)
        except Exception as exc:
            self.log.exception("Application launch failed")
            # Jupyter sends the page this text without filling in arguments.
            raise web.HTTPError(500, f"Could not start application: {exc}") from exc
        self.finish({"status": status, "launchId": launch_id})


class ApplicationIconHandler(APIHandler):
    @web.authenticated
    @authorized(action="read", resource="terminals")
    def get(self, filename):
        resolved = _lazy("resolve_icon_file")(filename)
        if resolved is None:
            raise web.HTTPError(404, "Icon not found")
        path, content_type = resolved
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise web.HTTPError(404, "Icon not found") from exc
        self.set_header("X-Content-Type-Options", "nosniff")
        self.set_header("Cache-Control", "private, max-age=3600")
        if content_type == "image/svg+xml":
            self.set_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.finish(data, set_content_type=content_type)


def _jupyter_server_extension_points():
    return [{"module": "desktop_app"}]


def _load_jupyter_server_extension(server_app):
    app = server_app.web_app
    path = url_path_join(app.settings["base_url"], "scidesktop", "applications")
    icons_path = url_path_join(path, "icons")
    app.add_handlers(".*", [
        (re.escape(path) + "$", ApplicationsHandler),
        (re.escape(icons_path) + r"/(?P<filename>[^/]+)$", ApplicationIconHandler),
    ])
