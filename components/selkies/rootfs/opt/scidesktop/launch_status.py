"""Sanitized progress helpers, process telemetry, and desktop launch UI.

Kept free of Xlib and Jupyter imports so desktop_app.py and offline unit tests
can import its helpers directly.

CLI modes:
  launch_status.py spinner <label> <log_path> [offset] [root_pid] [is_eessi]
  launch_status.py error <label> <exit_code> <log_path> [offset]
  launch_status.py run [--mode=gui|terminal] [--label <label>] -- <cmd...>
"""

import errno
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tty

SPINNER = ("|", "/", "-", "\\")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
DOWNLOAD_RE = re.compile(
    r"Downloading\s+\S+\s+from\s+\S+:\s+([0-9.]+\s*[A-Za-z]+)\s+of\s+([0-9.]+\s*[A-Za-z]+)\s+\((\d+)%\)"
)
PROGRESS_ENV = "SCIDESKTOP_LAUNCH_PROGRESS_FILE"

SCIGET_COMMS = {"sciget"}
SQUASHFUSE_COMMS = {"squashfuse", "squashfuse_ll"}
APPTAINER_COMMS = {
    "apptainer", "starter", "starter-suid", "fuse-overlayfs", "gocryptfs",
} | SQUASHFUSE_COMMS
EESSI_COMMS = {"eessi-launch", "lmod", "lua", "lua5.1", "lua5.3", "lua5.4", "ml"}
SHELL_COMMS = {"bash", "sh", "dash", "zsh"}
HELPER_COMMS = SCIGET_COMMS | APPTAINER_COMMS | EESSI_COMMS | SHELL_COMMS | {
    "xfce4-terminal", "python", "python3", "env", "timeout", "sleep",
    "grep", "awk", "sed", "cut", "tr", "head", "tail", "cat", "uname", "arch",
    "find", "sort", "readlink", "realpath", "basename", "dirname", "stat",
    "mktemp", "id", "mkdir", "cp", "mv", "rm", "ln", "chmod", "flock", "jq", "curl",
}

EVENT_READY = "READY"
EVENT_GUI_OPEN = "GUI_OPEN"
EVENT_TIMED_OUT = "TIMED_OUT"
EVENT_FAILED_PREFIX = "FAILED "
RUNNER_TIMEOUT_S = 600.0
POST_EXIT_DRAIN_S = 1.0


def sanitize_text(text: str, max_len: int = 160) -> str:
    """Strip ANSI escapes and control characters so untrusted output is safe
    in terminal titles, progress lines, and status JSON."""
    cleaned = CTRL_RE.sub(" ", ANSI_RE.sub("", text)).strip()
    return cleaned[:max_len]


def format_elapsed(seconds: float) -> str:
    """Format elapsed seconds concisely (e.g. '12s', '1m 05s')."""
    secs = max(0, int(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h {mins:02d}m"


def format_bytes(num_bytes: float) -> str:
    """Format byte counts concisely for progress displays."""
    value = max(0.0, float(num_bytes))
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 10.0 and unit != "KB":
            return f"{value:.1f} {unit}"
        if value < 1024.0 or unit == "TB":
            return f"{int(round(value))} {unit}"
    return f"{int(round(value))} TB"


def _read_bounded(log_path: str | Path, offset: int = 0, max_bytes: int = 8192) -> str:
    path = Path(log_path)
    try:
        size = path.stat().st_size
        start = max(offset, size - max_bytes)
        if start >= size:
            return ""
        with path.open("rb") as f:
            f.seek(start)
            data = f.read(size - start)
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")


def append_trusted_progress(progress_path: str | Path | None, message: str) -> None:
    """Append a trusted `[scidesktop]` progress or lifecycle marker to the
    dedicated progress file (never shared with untrusted child stderr)."""
    if not progress_path:
        return
    clean = sanitize_text(message, max_len=200)
    if not clean:
        return
    try:
        with open(progress_path, "a", encoding="utf-8") as f:
            f.write(f"[scidesktop] {clean}\n")
            f.flush()
    except OSError:
        pass


def read_trusted_progress(
    log_path: str | Path,
    offset: int = 0,
    max_bytes: int = 8192,
    *,
    allow_eessi: bool = True,
    allow_scidesktop: bool = True,
) -> str:
    """Return the latest sanitized trusted progress marker from a progress/log
    file (ignoring unmarked stderr lines and internal lifecycle events)."""
    text = _read_bounded(log_path, offset=offset, max_bytes=max_bytes)
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if allow_scidesktop and stripped.startswith("[scidesktop] "):
            payload = stripped.removeprefix("[scidesktop] ").strip()
            if payload in {EVENT_READY, EVENT_GUI_OPEN, EVENT_TIMED_OUT} or payload.startswith(EVENT_FAILED_PREFIX):
                continue
            return sanitize_text(payload)
        if allow_eessi and stripped.startswith("[eessi] "):
            return sanitize_text(stripped.removeprefix("[eessi] "))
    return ""


def read_launch_event(progress_path: str | Path, offset: int = 0, max_bytes: int = 8192) -> tuple[str, str]:
    """Return the latest internal `[scidesktop]` lifecycle event as (kind, detail),
    or ('', '') when none has been written."""
    text = _read_bounded(progress_path, offset=offset, max_bytes=max_bytes)
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("[scidesktop] "):
            continue
        payload = stripped.removeprefix("[scidesktop] ").strip()
        if payload == EVENT_READY:
            return EVENT_READY, ""
        if payload == EVENT_GUI_OPEN:
            return EVENT_GUI_OPEN, ""
        if payload == EVENT_TIMED_OUT:
            return EVENT_TIMED_OUT, ""
        if payload.startswith(EVENT_FAILED_PREFIX):
            return "FAILED", sanitize_text(payload.removeprefix(EVENT_FAILED_PREFIX))
    return "", ""


def read_log_tail(log_path: str | Path, offset: int = 0, max_lines: int = 10, max_bytes: int = 8192) -> list[str]:
    """Return the last sanitized non-empty lines of a private launch log for
    local on-desktop error display."""
    text = _read_bounded(log_path, offset=offset, max_bytes=max_bytes)
    lines = [sanitize_text(line, max_len=240) for line in text.splitlines()]
    return [line for line in lines if line][-max_lines:]


def _parse_proc_stat(text: str) -> tuple[str, str, int, int] | None:
    """Parse (comm, state, sid, cpu_ticks) from /proc/<pid>/stat."""
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        return None
    comm = text[start + 1:end]
    fields = text[end + 2:].split()
    if len(fields) < 13:
        return None
    try:
        state = fields[0]
        sid = int(fields[3])
        cpu_ticks = int(fields[11]) + int(fields[12])
    except ValueError:
        return None
    return comm, state, sid, cpu_ticks


def _parse_proc_io(text: str) -> tuple[int, int]:
    """Parse (read_total, write_total) from /proc/<pid>/io.

    Uses max(rchar, read_bytes) so both FUSE/CVMFS read() calls and mmap()
    shared-library page faults are captured cleanly.
    """
    rchar = wchar = read_bytes = write_bytes = 0
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if not sep:
            continue
        try:
            num = int(val.strip())
        except ValueError:
            continue
        if key == "rchar":
            rchar = num
        elif key == "wchar":
            wchar = num
        elif key == "read_bytes":
            read_bytes = num
        elif key == "write_bytes":
            write_bytes = num
    return max(rchar, read_bytes), max(wchar, write_bytes)


def _scan_session_procs(root_pid: int, proc_root: Path = Path("/proc"), uid: int | None = None) -> list[dict]:
    """Inspect processes belonging to session root_pid (owned by uid)."""
    if root_pid <= 0:
        return []
    my_uid = os.getuid() if uid is None else uid
    found = []
    try:
        entries = list(os.scandir(proc_root))
    except OSError:
        return []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            if entry.stat().st_uid != my_uid:
                continue
            stat_text = (proc_root / entry.name / "stat").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        parsed = _parse_proc_stat(stat_text)
        if parsed is None:
            continue
        comm, state, sid, cpu_ticks = parsed
        if sid != root_pid and pid != root_pid:
            continue
        read_total = write_total = 0
        try:
            io_text = (proc_root / entry.name / "io").read_text(encoding="utf-8", errors="ignore")
            read_total, write_total = _parse_proc_io(io_text)
        except OSError:
            pass
        found.append({
            "pid": pid,
            "comm": comm,
            "state": state,
            "cpu": cpu_ticks,
            "read": read_total,
            "write": write_total,
        })
    return found


def infer_stage(comms: set[str], trusted_marker: str = "", *, mode: str = "gui",
                label: str = "", write_rate: float = 0.0) -> str:
    """Infer a concise, human-friendly stage description from active process
    executable names and trusted progress markers."""
    lower = {c.lower() for c in comms}
    clean_marker = sanitize_text(trusted_marker, max_len=120)
    short_label = sanitize_text(label.split(" (", 1)[0], max_len=48) if label else ""

    # Interactive download confirmation or active download bar always wins.
    if clean_marker and (
        clean_marker.startswith("Waiting for download")
        or clean_marker.startswith("Downloading:")
        or clean_marker.startswith("Downloading ")
    ):
        return clean_marker

    if lower & EESSI_COMMS:
        return clean_marker or "Loading EESSI environment from CVMFS..."

    if lower & APPTAINER_COMMS:
        app_comms = [c for c in sorted(comms) if c.lower() not in HELPER_COMMS]
        if app_comms:
            target = short_label or sanitize_text(app_comms[0], max_len=32)
            if mode == "terminal":
                return f"Starting {target} inside container..."
            return f"Starting {target} (waiting for window)..."
        return "Loading container image (Apptainer / CVMFS)..."

    if lower & SCIGET_COMMS:
        if write_rate >= 128 * 1024:
            return clean_marker or "Downloading container image..."
        return clean_marker or "Locating container image..."

    if clean_marker:
        if clean_marker.startswith("Starting ") and mode == "gui":
            return f"{clean_marker.rstrip('.')} (waiting for window)..."
        return clean_marker

    app_comms = [c for c in sorted(comms) if c.lower() not in HELPER_COMMS]
    if app_comms:
        target = short_label or sanitize_text(app_comms[0], max_len=32)
        if mode == "terminal":
            return f"Starting {target}..."
        return f"Starting {target} (waiting for window)..."

    return "Loading application..."


class ProcessTracker:
    """Thread-safe tracker for monotonic I/O, throughput, CPU activity, and
    inferred stage of a launched process session."""

    def __init__(self, root_pid: int, label: str = "", *, mode: str = "gui",
                 proc_root: Path = Path("/proc"), uid: int | None = None):
        self.root_pid = int(root_pid) if root_pid else 0
        self.label = sanitize_text(label, max_len=80)
        self.mode = mode
        self.proc_root = proc_root
        self.uid = uid
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._max_read: dict[int, int] = {}
        self._max_write: dict[int, int] = {}
        self._max_cpu: dict[int, int] = {}
        self._pid_is_squashfuse: dict[int, bool] = {}
        self._history: list[tuple[float, int, int, int]] = []
        self._last_active = self.started
        self._saw_apptainer = False
        self._saw_eessi = False
        self._saw_app_proc = False

    def set_root_pid(self, root_pid: int) -> None:
        with self._lock:
            self.root_pid = int(root_pid) if root_pid else 0

    def has_app_activity(self) -> bool:
        """True once the launch session has reached Apptainer or a non-helper binary."""
        with self._lock:
            return self._saw_apptainer or self._saw_app_proc

    def sample(self, trusted_marker: str = "", now: float | None = None) -> dict:
        """Collect one snapshot and return stage, activity, and combined detail."""
        with self._lock:
            ts = time.monotonic() if now is None else now
            procs = _scan_session_procs(self.root_pid, proc_root=self.proc_root, uid=self.uid) if self.root_pid > 0 else []
            comms: set[str] = set()
            any_io_wait = False
            for p in procs:
                pid = p["pid"]
                comm = p["comm"]
                comms.add(comm)
                if p["state"] == "D":
                    any_io_wait = True
                self._max_read[pid] = max(self._max_read.get(pid, 0), p["read"])
                self._max_write[pid] = max(self._max_write.get(pid, 0), p["write"])
                self._max_cpu[pid] = max(self._max_cpu.get(pid, 0), p["cpu"])
                self._pid_is_squashfuse[pid] = comm.lower() in SQUASHFUSE_COMMS

            lower = {c.lower() for c in comms}
            if lower & APPTAINER_COMMS:
                self._saw_apptainer = True
            if lower & EESSI_COMMS or trusted_marker.startswith("Loading EESSI") or trusted_marker.startswith("Loading module"):
                self._saw_eessi = True
            if not (lower & EESSI_COMMS) and any(c.lower() not in HELPER_COMMS for c in comms):
                self._saw_app_proc = True

            # Avoid double-counting FUSE reads through squashfuse and the container process.
            squash_read = sum(v for pid, v in self._max_read.items() if self._pid_is_squashfuse.get(pid))
            other_read = sum(v for pid, v in self._max_read.items() if not self._pid_is_squashfuse.get(pid))
            total_read = max(squash_read, other_read)
            total_write = sum(self._max_write.values())
            total_cpu = sum(self._max_cpu.values())

            self._history.append((ts, total_read, total_write, total_cpu))
            cutoff = ts - 2.5
            while len(self._history) > 2 and self._history[0][0] < cutoff:
                self._history.pop(0)

            read_rate = write_rate = 0.0
            cpu_delta = 0
            if len(self._history) >= 2:
                old_ts, old_r, old_w, old_c = self._history[0]
                dt = ts - old_ts
                if dt > 0.05:
                    read_rate = max(0.0, (total_read - old_r) / dt)
                    write_rate = max(0.0, (total_write - old_w) / dt)
                cpu_delta = max(0, total_cpu - old_c)

            if read_rate >= 16 * 1024 or write_rate >= 16 * 1024 or cpu_delta > 0:
                self._last_active = ts

            elapsed = max(0.0, ts - self.started)
            idle_s = max(0.0, ts - self._last_active)
            stage = infer_stage(comms, trusted_marker, mode=self.mode, label=self.label, write_rate=write_rate)

            activity_parts = []
            if total_read >= 1024 * 1024:
                loaded = f"{format_bytes(total_read)} loaded"
                if read_rate >= 64 * 1024:
                    loaded += f" ({format_bytes(read_rate)}/s)"
                activity_parts.append(loaded)
            elif read_rate >= 64 * 1024:
                activity_parts.append(f"Reading ({format_bytes(read_rate)}/s)")

            if write_rate >= 256 * 1024 and not stage.startswith("Downloading"):
                activity_parts.append(f"writing {format_bytes(write_rate)}/s")

            if read_rate < 64 * 1024 and write_rate < 256 * 1024:
                if cpu_delta > 0:
                    activity_parts.append("Initializing")
                elif any_io_wait or (idle_s >= 3.0 and elapsed >= 3.0):
                    if self._saw_apptainer or self._saw_eessi or (lower & SCIGET_COMMS):
                        activity_parts.append("Waiting on CVMFS / network")
                    else:
                        activity_parts.append("Waiting for application")

            activity = " · ".join(activity_parts) if activity_parts else "Starting..."

            if stage.startswith("Downloading") or stage.startswith("Waiting for download"):
                summary = stage
            elif activity_parts:
                summary = f"{stage.rstrip('.')} ({', '.join(activity_parts)})"
            else:
                summary = stage

            return {
                "alive": bool(procs),
                "stage": stage,
                "activity": activity,
                "summary": sanitize_text(summary, max_len=160),
                "elapsed": elapsed,
                "total_read": total_read,
                "read_rate": read_rate,
            }


def _stop(_signum, _frame):
    sys.stdout.write("\x1b[?25h")
    sys.stdout.flush()
    raise SystemExit(0)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _run_spinner(label: str, log_path: str, offset: int, root_pid: int = 0, allow_eessi: bool = True) -> int:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    safe_label = sanitize_text(label, max_len=80) or "application"
    tracker = ProcessTracker(root_pid, label=safe_label, mode="gui")
    frame = 0
    sys.stdout.write("\x1b[?25l\x1b[2J")
    sys.stdout.flush()
    try:
        while True:
            if root_pid > 0 and not _pid_alive(root_pid):
                break
            term_size = shutil.get_terminal_size((72, 10))
            cols = max(1, term_size.columns - 1)
            rows = max(1, term_size.lines)
            marker = (
                read_trusted_progress(log_path, offset=offset, allow_eessi=True, allow_scidesktop=False)
                if allow_eessi and not tracker.has_app_activity()
                else ""
            )
            snap = tracker.sample(marker)
            spin = SPINNER[frame % len(SPINNER)]
            frame += 1
            elapsed_str = format_elapsed(snap["elapsed"])
            if rows >= 9:
                lines = [
                    "",
                    f"  [{spin}] Starting {safe_label}"[:cols],
                    "",
                    f"  Stage:    {snap['stage']}"[:cols],
                    f"  Activity: {snap['activity']}"[:cols],
                    f"  Elapsed:  {elapsed_str}"[:cols],
                    "",
                    "  First launch streams from CVMFS and may take a few minutes."[:cols],
                    "  Subsequent launches are cached and start much faster."[:cols],
                ]
            else:
                lines = [
                    f"  [{spin}] Starting {safe_label}"[:cols],
                    f"  {snap['stage']}"[:cols],
                    f"  {snap['activity']} · {elapsed_str}"[:cols],
                ]
            visible = lines[:rows]
            body = "\n".join(f"{line}\x1b[K" for line in visible)
            sys.stdout.write("\x1b[H" + body + "\x1b[J")
            sys.stdout.flush()
            time.sleep(0.25)
    finally:
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()
    return 0


def _run_error(label: str, exit_code: str, log_path: str, offset: int) -> int:
    safe_label = sanitize_text(label, max_len=80) or "application"
    safe_rc = sanitize_text(exit_code, max_len=16) or "1"
    sys.stdout.write("\x1b[?25h\x1b[H\x1b[2J")
    sys.stdout.write(f"Could not start {safe_label} (exit code {safe_rc})\n\n")
    tail = read_log_tail(log_path, offset=offset)
    if tail:
        sys.stdout.write("\n".join(tail) + "\n\n")
    _prompt_to_close()
    return 0


def _prompt_to_close(message: str = "Press Enter to close.") -> None:
    """Flush any stale buffered keystrokes BEFORE showing the prompt, then wait for Enter."""
    try:
        if sys.stdin.isatty():
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except (OSError, termios.error):
        pass
    sys.stdout.write(message)
    sys.stdout.flush()
    try:
        input()
    except EOFError:
        pass


def _copy_winsize(src_fd: int, dst_fd: int) -> None:
    try:
        packed = fcntl.ioctl(src_fd, termios.TIOCGWINSZ, b"\x00" * 8)
        rows, cols, xpix, ypix = struct.unpack("HHHH", packed)
        if rows > 0 and cols > 0:
            fcntl.ioctl(dst_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, xpix, ypix))
    except OSError:
        pass


def _parse_download_marker(text: str) -> tuple[str, int]:
    """Return (sanitized_summary, percent) for the latest sciget download bar,
    or ('', -1) if none matched. Only structured sizes and percentage are emitted."""
    matches = list(DOWNLOAD_RE.finditer(text))
    if not matches:
        return "", -1
    m = matches[-1]
    pct = int(m.group(3))
    return sanitize_text(f"Downloading: {m.group(1)} of {m.group(2)} ({pct}%)"), pct


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        try:
            written = os.write(fd, view)
        except InterruptedError:
            continue
        if written <= 0:
            break
        view = view[written:]


NOTICE_PREFIXES = ("warning:", "WARNING:", "INFO:", "FATAL:", "ERROR:", "sciget:")
SCIGET_PROMPT_SUBSTRINGS = (
    "hasn't been downloaded.",
    "is not on this machine",
    "is not on the ",
    "If it should be, fix CVMFS",
    "If the share should have it",
    "Download it to ",
    "[y]es, [n]o, [A]lways",
)


def _is_startup_notice_line(line: str) -> bool:
    """True for sciget/apptainer diagnostic or pull-preamble lines emitted
    before an interactive shell is ready."""
    stripped = sanitize_text(line, max_len=240)
    if not stripped:
        return True
    if stripped.startswith(NOTICE_PREFIXES):
        return True
    return any(sub in stripped for sub in SCIGET_PROMPT_SUBSTRINGS)


def _is_pending_prefix(line: str) -> bool:
    """True when an unterminated fragment could still turn into a startup notice,
    sciget pull preamble, or download bar as more bytes arrive."""
    stripped = sanitize_text(line, max_len=240)
    if not stripped:
        return True
    if _is_startup_notice_line(stripped) or stripped.startswith("Downloading"):
        return True
    return any(p.startswith(stripped) for p in (*NOTICE_PREFIXES, "Downloading "))


PROMPT_SUFFIXES = (">", "$", "#", "%", ":", "»", "❯")


def _looks_like_prompt(line: str) -> bool:
    """True when an unterminated line looks like an interactive shell/REPL prompt
    rather than an in-progress status fragment (e.g. 'Resolving image...')."""
    stripped = sanitize_text(line, max_len=240)
    if not stripped or _is_pending_prefix(stripped):
        return False
    return stripped.endswith(PROMPT_SUFFIXES)


def _split_terminal_segments(
    current_line: str, decoded: str, pending_cr: bool = False,
) -> tuple[list[tuple[str, str]], str, bool]:
    """Split decoded PTY bytes on \\r\\n, \\n, and standalone \\r while
    preserving logical lines across chunk boundaries.

    Returns (segments, new_current_line, new_pending_cr) where each segment is
    (full_line, delim) with delim in ('\\n', '\\r', '\\r?', '').
    '\\r?' marks a held trailing-CR line so download bars are recognised
    immediately without treating ordinary CR progress lines as terminal prompts.
    """
    segments: list[tuple[str, str]] = []
    buf = current_line
    cr = pending_cr
    for ch in decoded:
        if ch == "\n":
            segments.append((buf, "\n"))
            buf = ""
            cr = False
        elif ch == "\r":
            if cr:
                segments.append((buf, "\r"))
                buf = ""
            cr = True
        else:
            if cr:
                segments.append((buf, "\r"))
                buf = ""
                cr = False
            buf += ch
    if buf:
        segments.append((buf, "\r?" if cr else ""))
    return segments, buf, cr


def _is_download_prompt(text: str) -> bool:
    return "[y]es, [n]o, [A]lways" in text or "Download it to " in text


def _run_in_terminal(mode: str, label: str, argv: list[str]) -> int:
    """Run a command inside an interactive PTY with live startup progress,
    transparently handing off to native raw PTY passthrough once interactive."""
    if not argv:
        return 2
    progress_file = os.environ.get(PROGRESS_ENV, "")
    child_env = {k: v for k, v in os.environ.items() if k != PROGRESS_ENV}
    safe_label = sanitize_text(label, max_len=80) or sanitize_text(argv[-1], max_len=80) or "application"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        try:
            proc = subprocess.run(argv, env=child_env)
            rc = proc.returncode
        except OSError as exc:
            append_trusted_progress(progress_file, f"{EVENT_FAILED_PREFIX}Could not launch command")
            sys.stderr.write(f"Could not start {safe_label}: {exc}\n")
            return 127
        if rc != 0:
            append_trusted_progress(progress_file, f"{EVENT_FAILED_PREFIX}Exited with code {rc}")
        elif mode == "terminal":
            append_trusted_progress(progress_file, EVENT_READY)
        return rc

    stdin_fd = sys.stdin.fileno()
    stdout_fd = sys.stdout.fileno()
    old_termios = None
    try:
        old_termios = termios.tcgetattr(stdin_fd)
    except termios.error:
        old_termios = None

    master_fd, slave_fd = pty.openpty()
    os.set_blocking(master_fd, False)
    _copy_winsize(stdout_fd, slave_fd)

    # Switch to raw mode before writing \r\n sequences so output is never \r\r\n.
    if old_termios is not None:
        tty.setraw(stdin_fd)

    header = (
        f"Starting {safe_label}\r\n"
        "First launch may download or stream from CVMFS and take a few minutes.\r\n\r\n"
    )
    _write_all(stdout_fd, header.encode("utf-8"))

    # Spawn asynchronously so a slow exec on cold CVMFS does not stall the spinner.
    spawn_result: dict = {"proc": None, "error": None, "done": threading.Event()}

    def _child_setup():
        os.setsid()
        try:
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
        except OSError:
            pass

    def _spawn():
        try:
            spawn_result["proc"] = subprocess.Popen(
                argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                preexec_fn=_child_setup,
                env=child_env,
            )
        except OSError as exc:
            spawn_result["error"] = exc
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass
            spawn_result["done"].set()

    threading.Thread(target=_spawn, daemon=True).start()

    def _on_winch(_signum, _frame):
        # TIOCSWINSZ on master_fd automatically delivers SIGWINCH to the child's
        # foreground process group without risking a PID-reuse race.
        _copy_winsize(stdout_fd, master_fd)

    stop_requested = False

    def _on_terminate(_signum, _frame):
        nonlocal stop_requested
        stop_requested = True
        p = spawn_result["proc"]
        if p is not None and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass

    prev_winch = signal.signal(signal.SIGWINCH, _on_winch)
    prev_term = signal.signal(signal.SIGTERM, _on_terminate)
    prev_hup = signal.signal(signal.SIGHUP, _on_terminate)

    tracker = ProcessTracker(0, label=safe_label, mode=mode)
    spinner_drawn = False
    spinner_paused = False
    passthrough = False
    typed_since_ready = False
    awaiting_download_confirm = False
    discard_confirm_echo = False
    gui_opened = False
    timed_out = False
    saw_download_bar = False
    download_pct = -1
    stdin_eof = False
    pending_input = bytearray()
    at_line_start = True
    active_wait_s = 0.0
    last_loop_ts = time.monotonic()
    last_spin_ts = 0.0
    last_marker = ""
    last_published_stage = ""
    last_published_msg = ""
    last_publish_ts = 0.0
    line_buf = ""
    current_line = ""
    pending_cr = False
    rolling_buf = ""
    frame = 0
    is_eessi = Path(argv[0]).name == "eessi-launch"
    eessi_exec_started = False
    proc = None
    child_exited_at = None

    def _clear_spinner():
        nonlocal spinner_drawn
        if spinner_drawn:
            _write_all(stdout_fd, b"\r\x1b[K")
            spinner_drawn = False

    def _write_child_out(data: bytes):
        nonlocal at_line_start
        if not data:
            return
        _write_all(stdout_fd, data)
        last = data[-1]
        at_line_start = last in (10, 13)  # \n or \r

    def _publish(msg: str, stage: str = "", force: bool = False):
        nonlocal last_published_stage, last_published_msg, last_publish_ts
        if timed_out:
            return
        now = time.monotonic()
        stage_changed = bool(stage and stage != last_published_stage)
        if force or stage_changed or (msg != last_published_msg and now - last_publish_ts >= 3.0):
            append_trusted_progress(progress_file, msg)
            if stage:
                last_published_stage = stage
            last_published_msg = msg
            last_publish_ts = now

    def _draw_spinner(force: bool = False):
        nonlocal spinner_drawn, frame, last_spin_ts
        if passthrough or spinner_paused or gui_opened or timed_out or not at_line_start:
            return
        now = time.monotonic()
        if not force and now - last_spin_ts < 0.25:
            return
        last_spin_ts = now
        cols = max(1, shutil.get_terminal_size((80, 24)).columns - 1)
        snap = tracker.sample(last_marker, now=now)
        spin = SPINNER[frame % len(SPINNER)]
        frame += 1
        elapsed_str = format_elapsed(snap["elapsed"])
        parts = [f"[{spin}] {snap['stage'].rstrip('.')}"]
        if snap["activity"] and snap["activity"] != "Starting...":
            parts.append(snap["activity"])
        parts.append(elapsed_str)
        line = " · ".join(parts)[:cols]
        _write_all(stdout_fd, f"\r\x1b[K{line}".encode("utf-8", errors="replace"))
        spinner_drawn = True
        if snap["summary"]:
            _publish(snap["summary"], stage=snap["stage"])

    try:
        _draw_spinner(force=True)
        while not stop_requested:
            if proc is None and spawn_result["done"].is_set():
                if spawn_result["error"] is not None:
                    break
                proc = spawn_result["proc"]
                if proc is not None:
                    tracker.set_root_pid(proc.pid)

            now_ts = time.monotonic()
            dt_loop = max(0.0, now_ts - last_loop_ts)
            last_loop_ts = now_ts
            # Do not burn the startup timeout budget while waiting on a user
            # download confirmation or actively pulling a container image.
            if not awaiting_download_confirm and not saw_download_bar:
                active_wait_s += dt_loop

            # Check watcher events (GUI_OPEN / TIMED_OUT) and runner fallback timeout.
            if not gui_opened and not timed_out and not passthrough:
                ev = ""
                if progress_file:
                    ev, _ = read_launch_event(progress_file)
                if mode == "gui" and ev == EVENT_GUI_OPEN:
                    gui_opened = True
                    passthrough = True
                    _clear_spinner()
                    _write_child_out(f"✓ {safe_label} is open on your desktop.\r\n".encode("utf-8"))
                elif (not awaiting_download_confirm and not saw_download_bar
                      and (ev == EVENT_TIMED_OUT or active_wait_s >= RUNNER_TIMEOUT_S)):
                    timed_out = True
                    _clear_spinner()
                    _write_child_out(
                        b"Still starting; check your desktop. You can leave this window open or minimize it.\r\n"
                    )

            if not passthrough and not spinner_paused and not gui_opened and not timed_out:
                _draw_spinner()

            read_fds = []
            write_fds = []
            if proc is not None:
                read_fds.append(master_fd)
                if not stdin_eof and len(pending_input) < 65536 and proc.poll() is None:
                    read_fds.append(stdin_fd)
            elif not stdin_eof and len(pending_input) < 65536:
                read_fds.append(stdin_fd)
            if pending_input:
                write_fds.append(master_fd)

            if proc is not None and proc.poll() is not None:
                if child_exited_at is None:
                    child_exited_at = time.monotonic()
                elif time.monotonic() - child_exited_at >= POST_EXIT_DRAIN_S:
                    break

            try:
                ready_r, ready_w, _ = select.select(read_fds, write_fds, [], 0.25)
            except InterruptedError:
                continue

            if stdin_fd in ready_r:
                try:
                    user_bytes = os.read(stdin_fd, 4096)
                except OSError:
                    user_bytes = b""
                if not user_bytes:
                    stdin_eof = True
                else:
                    if passthrough:
                        typed_since_ready = True
                    if awaiting_download_confirm and (b"\r" in user_bytes or b"\n" in user_bytes):
                        awaiting_download_confirm = False
                        discard_confirm_echo = True
                        spinner_paused = False
                        at_line_start = True
                        current_line = ""
                        pending_cr = False
                        rolling_buf = ""
                        last_marker = "Preparing container..."
                        _publish(last_marker, stage=last_marker, force=True)
                    # Queue input for non-blocking writes to master_fd so large
                    # pastes never deadlock while the child echoes output.
                    pending_input.extend(user_bytes)

            if master_fd in ready_w and pending_input:
                try:
                    written = os.write(master_fd, pending_input)
                    if written > 0:
                        del pending_input[:written]
                except (BlockingIOError, InterruptedError):
                    pass
                except OSError:
                    pending_input.clear()

            if master_fd in ready_r:
                try:
                    chunk = os.read(master_fd, 4096)
                except BlockingIOError:
                    continue
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        chunk = b""
                    else:
                        raise
                if not chunk:
                    break

                if passthrough:
                    _write_child_out(chunk)
                    continue

                decoded = chunk.decode("utf-8", errors="replace")

                # Handle [eessi] progress lines cleanly while keeping the live spinner active.
                if is_eessi and not eessi_exec_started:
                    line_buf += decoded
                    out_bytes = bytearray()
                    while "\n" in line_buf and not eessi_exec_started:
                        raw_line, line_buf = line_buf.split("\n", 1)
                        stripped = sanitize_text(raw_line, max_len=200)
                        if stripped.startswith("[eessi] "):
                            msg = stripped.removeprefix("[eessi] ").strip()
                            last_marker = msg
                            _publish(msg, stage=msg, force=True)
                            _clear_spinner()
                            out_bytes.extend(f"  • {msg}\r\n".encode("utf-8"))
                            if msg.startswith("Starting "):
                                eessi_exec_started = True
                        elif stripped:
                            _clear_spinner()
                            out_bytes.extend((raw_line.rstrip("\r") + "\r\n").encode("utf-8", errors="replace"))
                    if out_bytes:
                        _write_child_out(bytes(out_bytes))
                    if eessi_exec_started and line_buf:
                        remainder = line_buf
                        line_buf = ""
                        _clear_spinner()
                        _write_child_out(remainder.encode("utf-8", errors="replace"))
                        if mode == "terminal" and any(not _is_startup_notice_line(s) for s in remainder.splitlines()):
                            passthrough = True
                            append_trusted_progress(progress_file, EVENT_READY)
                    continue

                # Non-EESSI (and post-exec EESSI): always display child bytes cleanly,
                # then update state line-by-line so split or coalesced lines classify accurately.
                _clear_spinner()
                _write_child_out(chunk)

                if awaiting_download_confirm:
                    continue

                rolling_buf = (rolling_buf + decoded)[-1024:]
                segments, current_line, pending_cr = _split_terminal_segments(
                    current_line, decoded, pending_cr,
                )

                def _end_download_bar():
                    nonlocal saw_download_bar, spinner_paused, download_pct, last_marker, rolling_buf
                    completed = download_pct >= 100
                    saw_download_bar = False
                    spinner_paused = False
                    download_pct = -1
                    rolling_buf = ""
                    if completed:
                        last_marker = "Verifying and starting container..."
                        _publish(last_marker, stage=last_marker, force=True)
                    else:
                        last_marker = ""

                for seg_text, delim in segments:
                    # Skip the echoed download-confirmation answer (e.g. "y\r\n"
                    # when 'y' and Enter arrived together) before readiness checks.
                    if discard_confirm_echo:
                        if delim == "\n":
                            discard_confirm_echo = False
                            rolling_buf = ""
                        continue

                    # 1) Interactive download confirmation prompt (even if split across reads).
                    if _is_download_prompt(seg_text) or _is_download_prompt(rolling_buf):
                        if saw_download_bar:
                            _end_download_bar()
                        awaiting_download_confirm = True
                        spinner_paused = True
                        rolling_buf = ""
                        last_marker = "Waiting for download confirmation on desktop"
                        _publish(last_marker, stage=last_marker, force=True)
                        break

                    # 2) Live sciget download bar (supports host:port and split reads).
                    dl, pct = _parse_download_marker(seg_text)
                    if dl:
                        saw_download_bar = True
                        spinner_paused = True
                        if pct >= 0:
                            download_pct = max(download_pct, pct)
                        last_marker = dl
                        _publish(dl, stage="Downloading", force=(pct >= 100))
                        if delim == "\n":
                            _end_download_bar()
                        continue

                    if saw_download_bar:
                        if delim == "\r" and not sanitize_text(seg_text):
                            continue
                        if delim == "\n" and not sanitize_text(seg_text):
                            _end_download_bar()
                            continue
                        # Any non-bar content ends the download bar and continues
                        # through normal classification (handles coalesced 100%\nPrompt).
                        _end_download_bar()

                    # 3) Terminal readiness detection on reconstructed full lines.
                    if mode == "terminal" and not passthrough:
                        if delim == "\n":
                            is_ready = not _is_startup_notice_line(seg_text)
                        elif delim == "":
                            is_ready = _looks_like_prompt(seg_text)
                        else:
                            is_ready = False
                        if is_ready and (proc is None or proc.poll() is None):
                            passthrough = True
                            append_trusted_progress(progress_file, EVENT_READY)
                            break

        # Flush any unterminated EESSI line at EOF.
        if line_buf:
            _clear_spinner()
            _write_child_out(line_buf.encode("utf-8", errors="replace"))
            line_buf = ""
    finally:
        _clear_spinner()
        signal.signal(signal.SIGWINCH, prev_winch)
        signal.signal(signal.SIGTERM, prev_term)
        signal.signal(signal.SIGHUP, prev_hup)
        if old_termios is not None:
            try:
                termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_termios)
            except termios.error:
                pass
        try:
            os.close(master_fd)
        except OSError:
            pass

    spawn_result["done"].wait(timeout=5)
    if spawn_result["error"] is not None:
        append_trusted_progress(progress_file, f"{EVENT_FAILED_PREFIX}Could not launch command")
        _prompt_to_close(f"\nCould not start {safe_label}: {spawn_result['error']}\nPress Enter to close.")
        return 127

    proc = spawn_result["proc"]
    if proc is None:
        return 1
    if stop_requested and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
    rc = proc.wait()

    # Only report startup failure when the session failed BEFORE becoming ready
    # or timing out (never after a normal interactive shell, opened GUI, or
    # late-opening GUI exits non-zero).
    interactive_ready = passthrough or gui_opened or timed_out
    if rc != 0 and not interactive_ready and not stop_requested:
        append_trusted_progress(progress_file, f"{EVENT_FAILED_PREFIX}Exited with code {rc}")
        _prompt_to_close(f"\nCould not start {safe_label} (exit code {rc}).\nPress Enter to close.")
    elif rc != 0 and mode == "terminal" and passthrough and not typed_since_ready and not stop_requested:
        # Nothing was typed after READY, so the output may be an unread startup error.
        _prompt_to_close(f"\n{safe_label} exited with code {rc}.\nPress Enter to close.")
    elif mode == "terminal" and rc == 0 and not passthrough and not stop_requested:
        append_trusted_progress(progress_file, EVENT_READY)
    return rc


def main() -> int:
    if len(sys.argv) < 2:
        return 2
    mode = sys.argv[1]
    if mode == "gui-spinner" and len(sys.argv) >= 4:
        from launch_ui import run_gui_spinner

        offset = int(sys.argv[4]) if len(sys.argv) >= 5 else 0
        root_pid = int(sys.argv[5]) if len(sys.argv) >= 6 else 0
        allow_eessi = (sys.argv[6] != "0") if len(sys.argv) >= 7 else True
        return run_gui_spinner(sys.argv[2], sys.argv[3], offset, root_pid, allow_eessi)
    if mode == "gui-error" and len(sys.argv) >= 5:
        from launch_ui import run_gui_error

        offset = int(sys.argv[5]) if len(sys.argv) >= 6 else 0
        return run_gui_error(sys.argv[2], sys.argv[3], sys.argv[4], offset)
    if mode == "spinner" and len(sys.argv) >= 4:
        offset = int(sys.argv[4]) if len(sys.argv) >= 5 else 0
        root_pid = int(sys.argv[5]) if len(sys.argv) >= 6 else 0
        allow_eessi = (sys.argv[6] != "0") if len(sys.argv) >= 7 else True
        return _run_spinner(sys.argv[2], sys.argv[3], offset, root_pid, allow_eessi)
    if mode == "error" and len(sys.argv) >= 5:
        offset = int(sys.argv[5]) if len(sys.argv) >= 6 else 0
        return _run_error(sys.argv[2], sys.argv[3], sys.argv[4], offset)
    if mode == "run":
        run_mode = "terminal"
        label = ""
        i = 2
        while i < len(sys.argv):
            arg = sys.argv[i]
            if arg == "--":
                i += 1
                break
            if arg.startswith("--mode="):
                run_mode = arg.split("=", 1)[1]
                i += 1
            elif arg == "--mode" and i + 1 < len(sys.argv):
                run_mode = sys.argv[i + 1]
                i += 2
            elif arg.startswith("--label="):
                label = arg.split("=", 1)[1]
                i += 1
            elif arg == "--label" and i + 1 < len(sys.argv):
                label = sys.argv[i + 1]
                i += 2
            else:
                break
        if run_mode not in {"gui", "terminal"}:
            return 2
        return _run_in_terminal(run_mode, label, sys.argv[i:])
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
