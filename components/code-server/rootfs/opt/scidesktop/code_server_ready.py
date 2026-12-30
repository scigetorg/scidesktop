#!/opt/conda/bin/python3 -I
"""Expose code-server's Unix socket only after its routes are registered.

code-server 4.145.2 listens and applies ``--socket-mode`` before it registers
``/healthz`` and the editor routes. jupyter-server-proxy 4.6.1 treats any HTTP
response as ready, so it could forward a user's first request to the empty
router and show a 404. Start code-server on a staging socket beside the
proxy's path and rename it into place once ``/healthz`` answers 200.

Usage: code_server_ready.py CODE_SERVER [ARGS...] --socket PATH [ARGS...]
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import ctypes
import errno
import fcntl
import json
import os
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path


PR_SET_PDEATHSIG = 1
FORWARDED_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
DEFAULT_SETTINGS_PATH = Path(
    "/etc/scidesktop/home-defaults/.local/share/code-server/User/settings.json"
)
SETTINGS_FILENAME = "settings.json"
SETTINGS_MIGRATION_MARKER = ".scidesktop-defaults-v1"
S7_SENTINEL_KEY = "chat.defaultToCopilotHarness"
MAX_SETTINGS_BYTES = 10 * 1024 * 1024
_FORBIDDEN_KEY_PREFIX = "security.workspace.trust"


def _is_forbidden_setting_key(key: str) -> bool:
    return key == _FORBIDDEN_KEY_PREFIX or key.startswith(f"{_FORBIDDEN_KEY_PREFIX}.")


def _reject_json_constant(token: str) -> object:
    raise ValueError(f"non-standard JSON constant: {token}")


def _strip_jsonc_comments(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\":
                if i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                i += 2
                while i < n and text[i] not in ("\r", "\n"):
                    i += 1
                continue
            if nxt == "*":
                end = text.find("*/", i + 2)
                if end == -1:
                    raise ValueError("unterminated block comment")
                i = end + 2
                out.append(" ")
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    last_sig = ""
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\":
                if i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
            elif ch == '"':
                in_string = False
                last_sig = '"'
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "," and last_sig not in ("", "{", "[", ","):
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
        out.append(ch)
        if ch not in " \t\r\n":
            last_sig = ch
        i += 1
    return "".join(out)


def _loads_jsonc(text: str) -> object:
    if text.startswith("\ufeff"):
        text = text[1:]
    return json.loads(
        _strip_trailing_commas(_strip_jsonc_comments(text)),
        parse_constant=_reject_json_constant,
    )


def _scan_top_level_object(text: str) -> tuple[int, str, int, str] | None:
    """Locate the closing '}' and last significant token of a JSONC object.

    Returns (close_idx, last_tok_char, last_tok_end, indent), or None if the
    text is not a single top-level JSONC object.
    """
    i = 1 if text.startswith("\ufeff") else 0
    n = len(text)
    in_string = False
    depth = 0
    open_seen = False
    close_idx: int | None = None
    last_tok_char = ""
    last_tok_end = -1
    detected_indent: str | None = None

    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_string = False
                if depth == 1:
                    last_tok_char = '"'
                    last_tok_end = i + 1
            i += 1
            continue

        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                i += 2
                while i < n and text[i] not in ("\r", "\n"):
                    i += 1
                continue
            if nxt == "*":
                end = text.find("*/", i + 2)
                if end == -1:
                    return None
                i = end + 2
                continue

        if ch in " \t\r\n":
            i += 1
            continue

        if ch == '"':
            if depth == 1 and detected_indent is None:
                line_start = text.rfind("\n", 0, i) + 1
                prefix = text[line_start:i]
                if prefix and all(c in " \t" for c in prefix):
                    detected_indent = prefix
            in_string = True
            i += 1
            continue

        if ch == "{":
            if close_idx is not None:
                return None
            depth += 1
            if depth == 1:
                open_seen = True
                last_tok_char = "{"
                last_tok_end = i + 1
            i += 1
            continue

        if ch == "}":
            if depth == 0:
                return None
            depth -= 1
            if depth == 0:
                close_idx = i
            elif depth == 1:
                last_tok_char = "}"
                last_tok_end = i + 1
            i += 1
            continue

        if ch == "[":
            depth += 1
            i += 1
            continue

        if ch == "]":
            if depth == 0:
                return None
            depth -= 1
            if depth == 1:
                last_tok_char = "]"
                last_tok_end = i + 1
            i += 1
            continue

        if depth == 1:
            last_tok_char = ch
            last_tok_end = i + 1
        i += 1

    if not open_seen or depth != 0 or close_idx is None or last_tok_end < 0:
        return None
    return close_idx, last_tok_char, last_tok_end, (detected_indent or "    ")


def _splice_missing_keys(
    raw_text: str, missing_items: list[tuple[str, object]]
) -> str | None:
    scan = _scan_top_level_object(raw_text)
    if scan is None:
        return None
    close_idx, last_tok_char, last_tok_end, indent = scan
    nl = "\r\n" if "\r\n" in raw_text else "\n"

    entries: list[str] = []
    for key, value in missing_items:
        key_json = json.dumps(key, ensure_ascii=False, allow_nan=False)
        val_json = json.dumps(
            value, indent=indent, ensure_ascii=False, allow_nan=False
        )
        if nl != "\n":
            val_json = val_json.replace("\n", nl)
        val_json = val_json.replace(nl, nl + indent)
        entries.append(f"{indent}{key_json}: {val_json}")
    block = ("," + nl).join(entries)

    need_comma = last_tok_char not in ("{", ",")
    prefix = raw_text[:last_tok_end] + ("," if need_comma else "")
    between = raw_text[last_tok_end:close_idx]

    trailing_ws = ""
    split_pos = len(between)
    while split_pos > 0 and between[split_pos - 1] in " \t":
        split_pos -= 1
    if split_pos > 0 and between[split_pos - 1] == "\n":
        trailing_ws = between[split_pos:]
        between = between[:split_pos]

    inserted = f"{block}{nl}" if between.endswith("\n") else f"{nl}{block}{nl}"
    return f"{prefix}{between}{inserted}{trailing_ws}{raw_text[close_idx:]}"


def _format_new_settings(
    merged: dict[str, object], raw_prefix: str = ""
) -> str:
    body = json.dumps(merged, indent=4, ensure_ascii=False, allow_nan=False) + "\n"
    if not raw_prefix or not raw_prefix.strip():
        bom = "\ufeff" if raw_prefix.startswith("\ufeff") else ""
        return bom + body
    sep = "" if raw_prefix.endswith(("\n", "\r")) else "\n"
    return f"{raw_prefix}{sep}{body}"


def _default_user_data_dir() -> Path | None:
    xdg_data_home = os.environ.get("XDG_DATA_HOME", "")
    if xdg_data_home and os.path.isabs(xdg_data_home):
        return Path(xdg_data_home) / "code-server"
    home = os.environ.get("HOME", "")
    if not home or not os.path.isabs(home):
        return None
    return Path(home) / ".local" / "share" / "code-server"


def _extract_user_data_dir(command: list[str]) -> Path | None:
    for idx, arg in enumerate(command[1:], start=1):
        if arg == "--user-data-dir" and idx + 1 < len(command) and command[idx + 1]:
            return Path(command[idx + 1])
        if arg.startswith("--user-data-dir=") and len(arg) > len("--user-data-dir="):
            return Path(arg.split("=", 1)[1])
    return None


def _load_default_settings(defaults_path: Path) -> dict[str, object] | None:
    try:
        parsed = json.loads(
            defaults_path.read_text(encoding="utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _open_user_dir(user_data_dir: Path) -> int | None:
    user_dir = user_data_dir / "User"
    try:
        if user_data_dir.is_symlink() or user_dir.is_symlink():
            print(
                f"[code-server] skipping settings migration: symlinked directory {user_dir}",
                file=sys.stderr,
            )
            return None
        try:
            return os.open(
                user_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
        except FileNotFoundError:
            user_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if user_data_dir.is_symlink() or user_dir.is_symlink():
                print(
                    f"[code-server] skipping settings migration: symlinked directory {user_dir}",
                    file=sys.stderr,
                )
                return None
            return os.open(
                user_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            print(
                f"[code-server] skipping settings migration: symlinked directory {user_dir}",
                file=sys.stderr,
            )
        return None


def _read_jsonc_object(
    filename: str, *, dir_fd: int
) -> tuple[dict[str, object], str, bool] | None:
    fd = os.open(
        filename,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
        dir_fd=dir_fd,
    )
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SETTINGS_BYTES:
            return None
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SETTINGS_BYTES:
                return None
            chunks.append(chunk)
    finally:
        os.close(fd)
    try:
        raw_text = b"".join(chunks).decode("utf-8")
        body = raw_text[1:] if raw_text.startswith("\ufeff") else raw_text
        stripped = _strip_jsonc_comments(body)
        if not stripped.strip():
            return {}, raw_text, True
        parsed = json.loads(
            _strip_trailing_commas(stripped),
            parse_constant=_reject_json_constant,
        )
        if not isinstance(parsed, dict):
            return None
        # Reject lone surrogates or non-finite floats (e.g. 1e999 -> inf).
        json.dumps(parsed, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return parsed, raw_text, False
    except (UnicodeError, ValueError, RecursionError):
        return None


def _atomic_write_dirfd(
    filename: str, payload: bytes, mode: int, *, dir_fd: int
) -> None:
    tmp_name = f".{filename}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
        dir_fd=dir_fd,
    )
    try:
        try:
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fchmod(fd, mode)
            try:
                os.fsync(fd)
            except OSError:
                pass
        finally:
            os.close(fd)
        os.replace(tmp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _create_marker_dirfd(filename: str, *, dir_fd: int) -> None:
    try:
        fd = os.open(
            filename,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=dir_fd,
        )
    except FileExistsError:
        return
    try:
        os.write(fd, b"v1\n")
    finally:
        os.close(fd)


def migrate_user_settings(
    user_data_dir: Path | None = None,
    defaults_path: Path | None = None,
) -> bool:
    """Merge missing default keys into code-server's User/settings.json once.

    Returns True if settings.json was updated, False otherwise. Never raises on
    malformed JSON, symlinks, encoding errors, or read-only homes so startup
    cannot break.
    """
    resolved_defaults = (
        defaults_path if defaults_path is not None else DEFAULT_SETTINGS_PATH
    )
    default_settings = _load_default_settings(resolved_defaults)
    if default_settings is None:
        return False

    target_data_dir = user_data_dir if user_data_dir is not None else _default_user_data_dir()
    if target_data_dir is None:
        return False

    dir_fd = _open_user_dir(target_data_dir)
    if dir_fd is None:
        return False

    try:
        try:
            os.lstat(SETTINGS_MIGRATION_MARKER, dir_fd=dir_fd)
            return False
        except FileNotFoundError:
            pass

        existing_mode: int | None = None
        raw_text: str | None = None
        empty_or_comments_only = False
        try:
            st = os.lstat(SETTINGS_FILENAME, dir_fd=dir_fd)
        except FileNotFoundError:
            st = None

        if st is not None:
            if not stat.S_ISREG(st.st_mode) or not (st.st_mode & stat.S_IWUSR):
                return False
            existing_mode = stat.S_IMODE(st.st_mode)
            loaded = _read_jsonc_object(SETTINGS_FILENAME, dir_fd=dir_fd)
            if loaded is None:
                return False
            user_settings, raw_text, empty_or_comments_only = loaded
        else:
            user_settings = {}

        # Homes that already received S7 defaults before this marker existed
        # carry S7_SENTINEL_KEY; do not re-inject chat.disableAIFeatures if the
        # user intentionally opted back into Copilot.
        if S7_SENTINEL_KEY in user_settings:
            _create_marker_dirfd(SETTINGS_MIGRATION_MARKER, dir_fd=dir_fd)
            return False

        missing_items: list[tuple[str, object]] = []
        merged = dict(user_settings)
        for key, value in default_settings.items():
            if _is_forbidden_setting_key(key):
                continue
            if key not in merged:
                merged[key] = value
                missing_items.append((key, value))

        added = bool(missing_items)
        if added:
            if raw_text is None or empty_or_comments_only:
                updated_text = _format_new_settings(merged, raw_text or "")
            else:
                updated_text = _splice_missing_keys(raw_text, missing_items)
                if updated_text is None:
                    return False
            payload = updated_text.encode("utf-8")
            verified = _loads_jsonc(updated_text)
            if not isinstance(verified, dict) or not all(k in verified for k in merged):
                return False
            target_mode = existing_mode if existing_mode is not None else 0o600
            _atomic_write_dirfd(SETTINGS_FILENAME, payload, target_mode, dir_fd=dir_fd)

        _create_marker_dirfd(SETTINGS_MIGRATION_MARKER, dir_fd=dir_fd)
        return added
    except (OSError, ValueError, UnicodeError, RecursionError):
        return False
    finally:
        os.close(dir_fd)


class SocketPublication:
    """Own one launch's staging path and any socket it publishes.

    The target path can outlive this launcher when a successor replaces it.
    Holding an ``O_PATH`` reference to the published inode prevents inode reuse
    while this launch is alive, and serializing target mutations with a sibling
    lock file keeps cleanup scoped to the socket this instance placed there.
    """

    def __init__(self, command: list[str], target: Path, staging: Path) -> None:
        self.command = command
        self.target = target
        self.staging = staging
        self._lock_path = target.with_name(f".{target.name}.lock")
        self._published_identity: tuple[int, int] | None = None
        self._published_fd: int | None = None

    def __del__(self) -> None:
        fd = getattr(self, "_published_fd", None)
        if fd is not None:
            self._published_fd = None
            try:
                os.close(fd)
            except OSError:
                pass

    def _release_published(self) -> None:
        self._published_identity = None
        if self._published_fd is not None:
            fd = self._published_fd
            self._published_fd = None
            os.close(fd)

    @classmethod
    def from_command(cls, command: list[str]) -> SocketPublication:
        if command.count("--socket") != 1:
            raise ValueError("expected exactly one '--socket PATH' argument")
        index = command.index("--socket")
        if index == 0 or not command[0] or index + 1 >= len(command):
            raise ValueError("expected executable and '--socket PATH' argument")
        raw_target = command[index + 1]
        if os.path.basename(raw_target) in ("", ".", ".."):
            raise ValueError("expected '--socket PATH' to name a socket file")
        target = Path(raw_target)
        # A per-launch name keeps an orphan from a timed-out launch, which
        # libuv unlinks by path on shutdown, from removing this launch's socket.
        staging = target.with_name(f".{target.name}.{os.getpid()}.starting")
        staged_command = [
            *command[: index + 1],
            str(staging),
            *command[index + 2 :],
        ]
        return cls(staged_command, target, staging)

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        status = path.lstat()
        return status.st_dev, status.st_ino

    @contextmanager
    def _target_lock(self) -> Iterator[None]:
        # Keep the lock file in place; unlinking it would let concurrent
        # launchers open and lock distinct inodes for the same target path.
        fd = os.open(
            self._lock_path,
            os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
        )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def prepare(self) -> None:
        """Remove paths left by an earlier launch before starting the child."""
        with self._target_lock():
            for stale in (self.target, self.staging):
                stale.unlink(missing_ok=True)
            self._release_published()

    def publish(self) -> None:
        """Move the ready socket into place and remember that exact socket."""
        with self._target_lock():
            published_fd = os.open(
                self.staging, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
            )
            try:
                status = os.fstat(published_fd)
                identity = (status.st_dev, status.st_ino)
                os.replace(self.staging, self.target)
            except BaseException:
                os.close(published_fd)
                raise
            self._release_published()
            self._published_fd = published_fd
            self._published_identity = identity

    def cleanup(self) -> None:
        """Remove this launch's paths without touching a successor's target."""
        self.staging.unlink(missing_ok=True)
        if self._published_identity is None:
            return
        try:
            with self._target_lock():
                try:
                    if self._identity(self.target) == self._published_identity:
                        self.target.unlink()
                except FileNotFoundError:
                    pass
                self._release_published()
        except FileNotFoundError:
            self._release_published()


def staging_command(command: list[str]) -> tuple[list[str], Path, Path]:
    """Return *command* listening on a staging socket, and both socket paths."""
    publication = SocketPublication.from_command(command)
    return publication.command, publication.target, publication.staging


def healthz_status(endpoint: Path) -> int | None:
    """Return the HTTP status of ``GET /healthz``, or None if unreachable."""
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(endpoint))
            client.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            response = b""
            while b"\r\n" not in response and (chunk := client.recv(4096)):
                response += chunk
    except OSError:
        return None
    fields = response.split(b"\r\n", 1)[0].split(b" ")
    return int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else None


def _die_with_parent(parent: int) -> None:
    # Jupyter Server Proxy may SIGKILL this launcher; take code-server with it.
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
    if os.getppid() != parent:
        os._exit(1)


def run(command: list[str], poll_interval: float = 0.05) -> int:
    publication = SocketPublication.from_command(command)
    try:
        migrate_user_settings(user_data_dir=_extract_user_data_dir(command))
    except Exception as exc:
        print(
            f"[code-server] warning: settings migration skipped ({exc.__class__.__name__})",
            file=sys.stderr,
        )
    publication.prepare()

    parent = os.getpid()
    child = subprocess.Popen(
        publication.command, preexec_fn=lambda: _die_with_parent(parent)
    )
    for signum in FORWARDED_SIGNALS:
        signal.signal(signum, lambda received, _frame: child.send_signal(received))

    try:
        while child.poll() is None:
            if healthz_status(publication.staging) == 200:
                try:
                    publication.publish()
                except FileNotFoundError:
                    # The child may have unlinked its staging socket while
                    # shutting down right after answering /healthz; wait for it
                    # to exit and report its actual status.
                    pass
                break
            time.sleep(poll_interval)
        returncode = child.wait()
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        publication.cleanup()
    return 128 - returncode if returncode < 0 else returncode


def main(argv: list[str]) -> int:
    if argv == ["--migrate-settings"]:
        try:
            migrate_user_settings()
        except Exception as exc:
            print(
                f"[code-server] warning: settings migration skipped ({exc.__class__.__name__})",
                file=sys.stderr,
            )
        return 0
    if not argv:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    return run(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
