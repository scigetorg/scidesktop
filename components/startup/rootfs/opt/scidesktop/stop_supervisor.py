"""Stop background session supervisors cleanly when the notebook server exits.

Shared by components that run background daemons beside Jupyter (such as slurm
and ai-ready). Registered supervisors are signaled in parallel on exit and
awaited together against each supervisor's configured budget, using pidfd when
available so a recycled PID is never signaled.
"""

import atexit
from contextlib import suppress
import errno
import os
import signal
import time

_REGISTERED = []
_ATEXIT_INSTALLED = False


def _is_alive(pid):
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as stat:
            state = stat.read().rpartition(")")[2].split()[0]
    except OSError:
        return False
    return state != "Z"


def _open_matching_pidfd(pid, marker):
    """Return (pidfd_or_None, matched) after verifying /proc/<pid>/cmdline."""
    pidfd = None
    if hasattr(os, "pidfd_open"):
        try:
            pidfd = os.pidfd_open(pid, 0)
        except ProcessLookupError:
            return None, False
        except OSError:
            # Older kernels or strict seccomp profiles may return ENOSYS/EPERM;
            # fall back to /proc/<pid>/cmdline + os.kill so shutdown still works.
            pidfd = None
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as cmdline:
            if marker.encode() not in cmdline.read():
                if pidfd is not None:
                    os.close(pidfd)
                return None, False
    except OSError:
        if pidfd is not None:
            os.close(pidfd)
        return None, False
    return pidfd, True


def _send_signal(pid, pidfd, sig):
    if pidfd is not None and hasattr(signal, "pidfd_send_signal"):
        try:
            signal.pidfd_send_signal(pidfd, sig)
            return
        except OSError as err:
            if err.errno != errno.ENOSYS:
                raise
    os.kill(pid, sig)


def stop_supervisors(entries):
    """Send SIGTERM to all matching supervisors in parallel, then wait."""
    active = []
    now = time.monotonic()
    for pid, marker, seconds in entries:
        pidfd, matched = _open_matching_pidfd(pid, marker)
        if not matched:
            continue
        try:
            _send_signal(pid, pidfd, signal.SIGTERM)
        except OSError:
            if pidfd is not None:
                with suppress(OSError):
                    os.close(pidfd)
            continue
        active.append([pid, pidfd, now + max(0.1, float(seconds))])

    try:
        while active:
            remaining = []
            now = time.monotonic()
            for item in active:
                pid, pidfd, deadline = item
                if not _is_alive(pid):
                    if pidfd is not None:
                        with suppress(OSError):
                            os.close(pidfd)
                    continue
                if now >= deadline:
                    with suppress(OSError):
                        _send_signal(pid, pidfd, signal.SIGKILL)
                    if pidfd is not None:
                        with suppress(OSError):
                            os.close(pidfd)
                    continue
                remaining.append(item)
            active = remaining
            if active:
                time.sleep(0.1)
    finally:
        for _pid, pidfd, _deadline in active:
            if pidfd is not None:
                with suppress(OSError):
                    os.close(pidfd)


def stop_supervisor(pid, marker, seconds=30):
    """Send SIGTERM to *pid* if its cmdline still contains *marker*, and wait."""
    stop_supervisors([(pid, marker, seconds)])


def _stop_registered():
    entries = list(_REGISTERED)
    _REGISTERED.clear()
    if entries:
        stop_supervisors(entries)


def register_supervisor_shutdown(env_var, marker, seconds=30):
    """Pop *env_var* so children do not inherit it, and stop it at exit."""
    global _ATEXIT_INSTALLED
    pid = os.environ.pop(env_var, "")
    if pid.isdigit():
        _REGISTERED.append((int(pid), marker, seconds))
        if not _ATEXIT_INSTALLED:
            atexit.register(_stop_registered)
            _ATEXIT_INSTALLED = True
