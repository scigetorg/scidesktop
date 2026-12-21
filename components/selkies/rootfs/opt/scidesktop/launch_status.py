"""Sanitized progress helpers and compact on-desktop launch feedback windows.

Kept free of Xlib and Jupyter imports so desktop_app.py and offline unit tests
can import its helpers directly.

CLI modes:
  launch_status.py spinner <label> <log_path> [offset]
  launch_status.py error <label> <exit_code> <log_path> [offset]
"""

from pathlib import Path
import re
import shutil
import signal
import sys
import termios
import time

SPINNER = ("|", "/", "-", "\\")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def sanitize_text(text: str, max_len: int = 160) -> str:
    """Strip ANSI escapes and control characters so untrusted output is safe
    in terminal titles, progress lines, and status JSON."""
    cleaned = CTRL_RE.sub(" ", ANSI_RE.sub("", text)).strip()
    return cleaned[:max_len]


def _read_bounded(log_path: str | Path, offset: int = 0, max_bytes: int = 4096) -> str:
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


def read_trusted_progress(log_path: str | Path, offset: int = 0, max_bytes: int = 4096) -> str:
    """Return the latest sanitized `[eessi]` progress marker from a launch log
    (ignoring unmarked stderr lines)."""
    text = _read_bounded(log_path, offset=offset, max_bytes=max_bytes)
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("[eessi] "):
            return sanitize_text(stripped.removeprefix("[eessi] "))
    return ""


def read_log_tail(log_path: str | Path, offset: int = 0, max_lines: int = 10, max_bytes: int = 8192) -> list[str]:
    """Return the last sanitized non-empty lines of a private launch log for
    local on-desktop error display."""
    text = _read_bounded(log_path, offset=offset, max_bytes=max_bytes)
    lines = [sanitize_text(line, max_len=240) for line in text.splitlines()]
    return [line for line in lines if line][-max_lines:]


def _stop(_signum, _frame):
    sys.stdout.write("\x1b[?25h")
    sys.stdout.flush()
    raise SystemExit(0)


def _run_spinner(label: str, log_path: str, offset: int) -> int:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    safe_label = sanitize_text(label, max_len=80) or "application"
    started = time.monotonic()
    frame = 0
    sys.stdout.write("\x1b[?25l\x1b[2J")
    sys.stdout.flush()
    try:
        while True:
            cols = max(24, shutil.get_terminal_size((64, 8)).columns - 4)
            elapsed = int(time.monotonic() - started)
            detail = read_trusted_progress(log_path, offset=offset) or "Loading application (first launch may take a minute)..."
            spin = SPINNER[frame % len(SPINNER)]
            frame += 1
            lines = [
                "",
                f"  [{spin}] Starting {safe_label}"[:cols],
                "",
                f"  {detail}"[:cols],
                "",
                f"  Elapsed: {elapsed}s"[:cols],
            ]
            sys.stdout.write("\x1b[H" + "".join(f"{line}\x1b[K\n" for line in lines))
            sys.stdout.flush()
            time.sleep(0.25)
    finally:
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()


def _run_error(label: str, exit_code: str, log_path: str, offset: int) -> int:
    safe_label = sanitize_text(label, max_len=80) or "application"
    safe_rc = sanitize_text(exit_code, max_len=16) or "1"
    sys.stdout.write("\x1b[?25h\x1b[H\x1b[2J")
    sys.stdout.write(f"Could not start {safe_label} (exit code {safe_rc})\n\n")
    tail = read_log_tail(log_path, offset=offset)
    if tail:
        sys.stdout.write("\n".join(tail) + "\n\n")
    sys.stdout.write("Press Enter to close.")
    sys.stdout.flush()
    try:
        if sys.stdin.isatty():
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except (OSError, termios.error):
        pass
    try:
        input()
    except EOFError:
        pass
    return 0


def main() -> int:
    if len(sys.argv) < 4:
        return 2
    mode = sys.argv[1]
    if mode == "spinner":
        offset = int(sys.argv[4]) if len(sys.argv) >= 5 else 0
        return _run_spinner(sys.argv[2], sys.argv[3], offset)
    if mode == "error" and len(sys.argv) >= 5:
        offset = int(sys.argv[5]) if len(sys.argv) >= 6 else 0
        return _run_error(sys.argv[2], sys.argv[3], sys.argv[4], offset)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
