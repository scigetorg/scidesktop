#!/usr/bin/env python3
"""Checkout unit tests for components/code-server's socket readiness launcher."""
from __future__ import annotations

import errno
import fnmatch
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = (
    ROOT
    / "components"
    / "code-server"
    / "rootfs"
    / "opt"
    / "scidesktop"
    / "code_server_ready.py"
)
PROXY_CONFIG = (
    ROOT
    / "components"
    / "code-server"
    / "rootfs"
    / "etc"
    / "scidesktop"
    / "jupyter_server_config.d"
    / "code-server.py"
)
DEFAULT_SETTINGS = (
    ROOT
    / "components"
    / "code-server"
    / "rootfs"
    / "etc"
    / "scidesktop"
    / "home-defaults"
    / ".local"
    / "share"
    / "code-server"
    / "User"
    / "settings.json"
)
CODE_SERVER_ROOTFS = ROOT / "components" / "code-server" / "rootfs"
CODE_SERVER_DOCKERFILE = ROOT / "components" / "code-server" / "Dockerfile"
MIGRATION_HOOK = (
    CODE_SERVER_ROOTFS / "usr" / "local" / "bin" / "before-notebook.d" / "26-code-server"
)

FAKE_CODE_SERVER = """\
import os, signal, socket, sys, time
from pathlib import Path

state = Path(sys.argv[1])
endpoint = sys.argv[sys.argv.index("--socket") + 1]
(state / "pid").write_text(str(os.getpid()))
(state / "socket-arg").write_text(endpoint)
if (state / "exit-early").exists():
    sys.exit(3)
def shut_down(signum, _frame):
    # Like libuv, unlink the bound path when the server closes.
    time.sleep(float((state / "shutdown-delay").read_text()) if (state / "shutdown-delay").exists() else 0)
    try:
        os.unlink(endpoint)
    except FileNotFoundError:
        pass
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)

signal.signal(signal.SIGTERM, shut_down)
server = socket.socket(socket.AF_UNIX)
server.bind(endpoint)
os.chmod(endpoint, 0o600)
server.listen()
while True:
    connection, _ = server.accept()
    with connection:
        request = connection.recv(4096)
        if (state / "unlink-and-exit").exists():
            try:
                os.unlink(endpoint)
            except FileNotFoundError:
                pass
            connection.sendall(b"HTTP/1.1 200 OK\\r\\nContent-Length: 0\\r\\nConnection: close\\r\\n\\r\\n")
            if (state / "shutdown-delay").exists():
                time.sleep(float((state / "shutdown-delay").read_text()))
            sys.exit(7)
        status = "200 OK" if (state / "routes").exists() else "404 Not Found"
        with (state / "requests").open("a") as log:
            log.write(status + "\\n")
        connection.sendall(f"HTTP/1.1 {status}\\r\\nContent-Length: 0\\r\\nConnection: close\\r\\n\\r\\n".encode())
"""


def load_launcher_module():
    spec = importlib.util.spec_from_file_location("code_server_ready", LAUNCHER)
    assert spec is not None and spec.loader is not None, LAUNCHER
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wait_until(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached")
        time.sleep(0.02)


def pid_running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    with open(f"/proc/{pid}/stat") as stat_file:
        return stat_file.read().rsplit(")", 1)[1].split()[0] != "Z"


def get_status(endpoint):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(endpoint))
        client.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        return client.recv(4096).split(b"\r\n", 1)[0]


class CodeServerReadyProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="code-server-ready-test-"))
        self.fake = self.tmp_dir / "code-server"
        self.fake.write_text(f"#!{sys.executable}\n{FAKE_CODE_SERVER}")
        self.fake.chmod(0o755)
        # Mirror the proxy's short mkdtemp() path; AF_UNIX paths are limited to 107 bytes.
        self.socket_dir = Path(tempfile.mkdtemp(prefix="jupyter-server-proxy-", dir="/tmp"))
        self.endpoint = self.socket_dir / "socket"
        self.processes: list[subprocess.Popen[bytes]] = []

    def tearDown(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
                process.wait()
        for pid_file in self.tmp_dir.glob("**/pid"):
            pid = int(pid_file.read_text())
            if pid_running(pid):
                os.kill(pid, signal.SIGKILL)
        shutil.rmtree(self.socket_dir, ignore_errors=True)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def start(self, state: Path | None = None):
        state = state or self.tmp_dir
        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(LAUNCHER),
                str(self.fake),
                str(state),
                "--auth",
                "none",
                "--socket",
                str(self.endpoint),
                "--socket-mode",
                "0600",
                str(self.tmp_dir),
            ],
        )
        self.processes.append(process)
        return process

    def test_socket_appears_only_after_code_server_routes_answer(self):
        process = self.start()

        wait_until(
            lambda: (self.tmp_dir / "requests").exists()
            and "404" in (self.tmp_dir / "requests").read_text()
        )
        staging = self.tmp_dir / "socket-arg"
        self.assertEqual(
            staging.read_text(),
            str(self.endpoint.parent / f".socket.{process.pid}.starting"),
        )
        self.assertEqual(os.path.dirname(staging.read_text()), str(self.endpoint.parent))
        self.assertFalse(self.endpoint.exists())

        (self.tmp_dir / "routes").touch()
        wait_until(self.endpoint.exists)

        self.assertEqual(self.endpoint.stat().st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(staging.read_text()))
        self.assertEqual(get_status(self.endpoint), b"HTTP/1.1 200 OK")

        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=10), 128 + signal.SIGTERM)
        self.assertFalse(pid_running(int((self.tmp_dir / "pid").read_text())))
        self.assertFalse(self.endpoint.exists())

    def test_launcher_leaves_a_socket_it_did_not_publish(self):
        process = self.start()
        (self.tmp_dir / "routes").touch()
        wait_until(self.endpoint.exists)

        with socket.socket(socket.AF_UNIX) as successor:
            replacement = self.endpoint.with_name("successor")
            successor.bind(str(replacement))
            os.replace(replacement, self.endpoint)

            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=10), 128 + signal.SIGTERM)
            self.assertTrue(self.endpoint.is_socket())

    def test_launcher_leaves_a_target_created_before_it_publishes(self):
        process = self.start()
        wait_until(lambda: (self.tmp_dir / "requests").exists())
        staging = Path((self.tmp_dir / "socket-arg").read_text())

        with socket.socket(socket.AF_UNIX) as successor:
            successor.bind(str(self.endpoint))
            successor_stat = self.endpoint.lstat()
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=10), 128 + signal.SIGTERM)
            self.assertTrue(self.endpoint.is_socket())
            current_stat = self.endpoint.lstat()
            self.assertEqual(
                (current_stat.st_dev, current_stat.st_ino),
                (successor_stat.st_dev, successor_stat.st_ino),
            )
            self.assertFalse(staging.exists())

    def test_orphan_from_a_timed_out_launch_keeps_off_the_next_socket(self):
        first_state = self.tmp_dir / "first"
        second_state = self.tmp_dir / "second"
        first_state.mkdir()
        second_state.mkdir()
        (first_state / "shutdown-delay").write_text("0.5")
        first = self.start(first_state)
        wait_until(lambda: (first_state / "requests").exists())

        first.kill()
        first.wait()
        second = self.start(second_state)
        wait_until(lambda: (second_state / "requests").exists())
        wait_until(lambda: not pid_running(int((first_state / "pid").read_text())))
        (second_state / "routes").touch()
        wait_until(self.endpoint.exists)

        self.assertEqual(get_status(self.endpoint), b"HTTP/1.1 200 OK")
        self.assertIsNone(second.poll())

    def test_code_server_exit_before_ready_is_reported(self):
        (self.tmp_dir / "exit-early").touch()

        self.assertEqual(self.start().wait(timeout=10), 3)
        self.assertFalse(self.endpoint.exists())

    def test_code_server_exit_during_publish_reports_exit_code(self):
        (self.tmp_dir / "unlink-and-exit").touch()
        (self.tmp_dir / "shutdown-delay").write_text("1.2")

        self.assertEqual(self.start().wait(timeout=10), 7)
        self.assertFalse(self.endpoint.exists())

    def test_killed_launcher_takes_code_server_with_it(self):
        process = self.start()
        wait_until((self.tmp_dir / "pid").exists)
        wait_until(lambda: (self.tmp_dir / "requests").exists())

        process.kill()
        process.wait()

        wait_until(lambda: not pid_running(int((self.tmp_dir / "pid").read_text())))


class SocketPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_launcher_module()

    def setUp(self):
        self.tmp_path = Path(tempfile.mkdtemp(prefix="socket-publication-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp_path, ignore_errors=True)

    def test_launcher_requires_exactly_one_socket_argument(self):
        for command in (
            ["code-server"],
            ["code-server", "--socket"],
            ["--socket", "/tmp/socket"],
            ["", "--socket", "/tmp/socket"],
            ["code-server", "--socket", "a", "--socket", "b"],
            ["code-server", "--socket", ""],
            ["code-server", "--socket", "/"],
            ["code-server", "--socket", "."],
            ["code-server", "--socket", ".."],
            ["code-server", "--socket", "entry/."],
            ["code-server", "--socket", "entry/.."],
            ["code-server", "--socket", "/tmp/dir/"],
        ):
            with self.assertRaises(ValueError):
                self.mod.SocketPublication.from_command(command)
            with self.assertRaises(ValueError):
                self.mod.staging_command(command)

    def test_staging_command_preserves_tuple_contract(self):
        target = self.tmp_path / "socket"
        staged_command, resolved_target, staging = self.mod.staging_command(
            ["code-server", "--socket", str(target), "--auth", "none"]
        )
        self.assertEqual(resolved_target, target)
        self.assertEqual(staging, target.with_name(f".{target.name}.{os.getpid()}.starting"))
        self.assertEqual(
            staged_command, ["code-server", "--socket", str(staging), "--auth", "none"]
        )

    def test_prepare_and_owned_cleanup(self):
        target = self.tmp_path / "socket"
        publication = self.mod.SocketPublication.from_command(
            ["code-server", "--socket", str(target)]
        )

        target.write_text("stale-target")
        publication.staging.write_text("stale-staging")
        publication.prepare()
        self.assertFalse(target.exists())
        self.assertFalse(publication.staging.exists())

        publication.staging.write_text("owned")
        publication.publish()
        self.assertEqual(target.read_text(), "owned")
        self.assertFalse(publication.staging.exists())

        publication.cleanup()
        self.assertFalse(target.exists())
        publication.cleanup()

    def test_cleanup_before_publish_removes_only_staging(self):
        target = self.tmp_path / "socket"
        publication = self.mod.SocketPublication.from_command(
            ["code-server", "--socket", str(target)]
        )
        publication.prepare()

        target.write_text("successor")
        publication.staging.write_text("unready")
        publication.cleanup()

        self.assertEqual(target.read_text(), "successor")
        self.assertFalse(publication.staging.exists())

    def test_leaves_replaced_or_symlinked_target(self):
        target = self.tmp_path / "socket"
        command = ["code-server", "--socket", str(target)]

        publication = self.mod.SocketPublication.from_command(command)
        publication.staging.write_text("owned")
        publication.publish()
        successor = self.tmp_path / "successor"
        successor.write_text("replacement")
        os.replace(successor, target)
        publication.cleanup()
        self.assertEqual(target.read_text(), "replacement")

        publication = self.mod.SocketPublication.from_command(command)
        publication.prepare()
        publication.staging.write_text("owned-again")
        publication.publish()
        relocated = self.tmp_path / "relocated"
        os.replace(target, relocated)
        target.symlink_to(relocated)
        publication.cleanup()
        self.assertTrue(target.is_symlink())
        self.assertEqual(target.read_text(), "owned-again")

    def test_records_identity_before_replacing_target(self):
        target = self.tmp_path / "socket"
        command = ["code-server", "--socket", str(target)]
        real_replace = self.mod.os.replace

        # Case 1: external process replaces target immediately after os.replace.
        publication = self.mod.SocketPublication.from_command(command)
        publication.prepare()
        publication.staging.write_text("owned")
        successor = self.tmp_path / "successor"
        successor.write_text("replacement")

        def replace_then_supersede(src, dst):
            real_replace(src, dst)
            real_replace(successor, dst)

        with mock.patch.object(self.mod.os, "replace", side_effect=replace_then_supersede):
            publication.publish()

        publication.cleanup()
        self.assertEqual(target.read_text(), "replacement")

        # Case 2: external process unlinks target immediately after os.replace;
        # publish() succeeds and missing-target cleanup releases under the lock.
        publication = self.mod.SocketPublication.from_command(command)
        publication.prepare()
        publication.staging.write_text("owned")

        def replace_then_unlink(src, dst):
            real_replace(src, dst)
            Path(dst).unlink()

        with mock.patch.object(self.mod.os, "replace", side_effect=replace_then_unlink):
            publication.publish()

        real_release = publication._release_published
        released_under_lock = False

        def release_checking_lock():
            nonlocal released_under_lock
            probe_fd = os.open(publication._lock_path, os.O_RDWR | os.O_CLOEXEC)
            try:
                with self.assertRaises(BlockingIOError):
                    self.mod.fcntl.flock(
                        probe_fd,
                        self.mod.fcntl.LOCK_EX | self.mod.fcntl.LOCK_NB,
                    )
            finally:
                os.close(probe_fd)
            released_under_lock = True
            real_release()

        publication._release_published = release_checking_lock
        publication.cleanup()
        self.assertTrue(released_under_lock)
        self.assertFalse(target.exists())

    def test_cleanup_and_reprepare_remain_retryable_after_unlink_error(self):
        target = self.tmp_path / "socket"
        publication = self.mod.SocketPublication.from_command(
            ["code-server", "--socket", str(target)]
        )
        publication.prepare()
        publication.staging.write_text("owned")
        publication.publish()

        real_unlink = Path.unlink
        failed_once = False

        def fail_first_target_unlink(path, *args, **kwargs):
            nonlocal failed_once
            if path == target and not failed_once:
                failed_once = True
                raise PermissionError("simulated transient failure")
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", autospec=True, side_effect=fail_first_target_unlink):
            with self.assertRaises(PermissionError):
                publication.cleanup()
            self.assertEqual(target.read_text(), "owned")

            publication.cleanup()
            self.assertFalse(target.exists())

            publication.staging.write_text("owned-again")
            publication.publish()
            failed_once = False
            with self.assertRaises(PermissionError):
                publication.prepare()
            self.assertEqual(target.read_text(), "owned-again")

            publication.cleanup()
            self.assertFalse(target.exists())

    def test_pins_inode_until_cleanup_releases_ownership(self):
        socket_dir = Path(tempfile.mkdtemp(prefix="jupyter-server-proxy-", dir="/tmp"))
        try:
            target = socket_dir / "socket"
            first = self.mod.SocketPublication(
                ["code-server"], target, socket_dir / ".socket.first.starting"
            )
            second = self.mod.SocketPublication(
                ["code-server"], target, socket_dir / ".socket.second.starting"
            )

            with socket.socket(socket.AF_UNIX) as first_sock:
                first_sock.bind(str(first.staging))
                first.publish()
                first_stat = target.lstat()
                pinned_fd = first._published_fd
                self.assertIsNotNone(pinned_fd)

            second.prepare()
            self.assertFalse(target.exists())

            created = []
            try:
                for index in range(32):
                    probe = socket_dir / f".probe.{index}"
                    sock = socket.socket(socket.AF_UNIX)
                    sock.bind(str(probe))
                    created.append((sock, probe))
                    probe_stat = probe.lstat()
                    self.assertNotEqual(
                        (probe_stat.st_dev, probe_stat.st_ino),
                        (first_stat.st_dev, first_stat.st_ino),
                    )
            finally:
                for sock, probe in created:
                    sock.close()
                    probe.unlink(missing_ok=True)

            with socket.socket(socket.AF_UNIX) as second_sock:
                second_sock.bind(str(second.staging))
                second_stat = second.staging.lstat()
                self.assertNotEqual(
                    (second_stat.st_dev, second_stat.st_ino),
                    (first_stat.st_dev, first_stat.st_ino),
                )
                second.publish()

                first.cleanup()
                self.assertIsNone(first._published_fd)
                with self.assertRaises(OSError):
                    os.fstat(pinned_fd)

                self.assertTrue(target.is_socket())
                current_stat = target.lstat()
                self.assertEqual(
                    (current_stat.st_dev, current_stat.st_ino),
                    (second_stat.st_dev, second_stat.st_ino),
                )
                second.cleanup()
                self.assertFalse(target.exists())
        finally:
            shutil.rmtree(socket_dir, ignore_errors=True)

    def test_serializes_cleanup_against_successor_publish(self):
        socket_dir = Path(tempfile.mkdtemp(prefix="jupyter-server-proxy-", dir="/tmp"))
        try:
            target = socket_dir / "socket"
            first = self.mod.SocketPublication(
                ["code-server"], target, socket_dir / ".socket.first.starting"
            )
            second = self.mod.SocketPublication(
                ["code-server"], target, socket_dir / ".socket.second.starting"
            )

            with (
                socket.socket(socket.AF_UNIX) as first_sock,
                socket.socket(socket.AF_UNIX) as second_sock,
            ):
                first_sock.bind(str(first.staging))
                second_sock.bind(str(second.staging))
                second_stat = second.staging.lstat()

                first.publish()

                checked_identity = threading.Event()
                allow_unlink = threading.Event()
                successor_attempting_lock = threading.Event()
                successor_finished = threading.Event()
                errors: list[BaseException] = []

                real_identity = first._identity
                real_flock = self.mod.fcntl.flock
                real_unlink = Path.unlink
                publish_thread_id: list[int | None] = [None]
                probed_lock_at_unlink = False

                def assert_lock_held():
                    probe_fd = os.open(first._lock_path, os.O_RDWR | os.O_CLOEXEC)
                    try:
                        with self.assertRaises(BlockingIOError):
                            real_flock(
                                probe_fd,
                                self.mod.fcntl.LOCK_EX | self.mod.fcntl.LOCK_NB,
                            )
                    finally:
                        os.close(probe_fd)

                def pausing_identity(path):
                    result = real_identity(path)
                    if path == target:
                        checked_identity.set()
                        assert allow_unlink.wait(timeout=5)
                    return result

                def instrumented_flock(fd, operation):
                    if (
                        operation == self.mod.fcntl.LOCK_EX
                        and threading.get_ident() == publish_thread_id[0]
                    ):
                        successor_attempting_lock.set()
                    return real_flock(fd, operation)

                def instrumented_unlink(path, *args, **kwargs):
                    nonlocal probed_lock_at_unlink
                    if path == target:
                        assert_lock_held()
                        probed_lock_at_unlink = True
                    return real_unlink(path, *args, **kwargs)

                first._identity = pausing_identity

                def run_cleanup():
                    try:
                        first.cleanup()
                    except BaseException as exc:
                        errors.append(exc)

                def run_successor_publish():
                    try:
                        publish_thread_id[0] = threading.get_ident()
                        second.publish()
                        successor_finished.set()
                    except BaseException as exc:
                        errors.append(exc)

                with (
                    mock.patch.object(
                        self.mod.fcntl, "flock", side_effect=instrumented_flock
                    ),
                    mock.patch.object(
                        Path, "unlink", autospec=True, side_effect=instrumented_unlink
                    ),
                ):
                    cleanup_thread = threading.Thread(target=run_cleanup)
                    publish_thread = threading.Thread(target=run_successor_publish)
                    cleanup_thread.start()
                    self.assertTrue(checked_identity.wait(timeout=5))

                    assert_lock_held()

                    publish_thread.start()
                    self.assertTrue(successor_attempting_lock.wait(timeout=5))
                    self.assertFalse(successor_finished.wait(timeout=0.05))

                    allow_unlink.set()
                    cleanup_thread.join(timeout=5)
                    publish_thread.join(timeout=5)
                    self.assertFalse(cleanup_thread.is_alive())
                    self.assertFalse(publish_thread.is_alive())
                    self.assertEqual(errors, [])
                    self.assertTrue(probed_lock_at_unlink)
                    self.assertTrue(successor_finished.is_set())
                    self.assertTrue(target.is_socket())
                    current_stat = target.lstat()
                    self.assertEqual(
                        (current_stat.st_dev, current_stat.st_ino),
                        (second_stat.st_dev, second_stat.st_ino),
                    )
                    second.cleanup()
        finally:
            shutil.rmtree(socket_dir, ignore_errors=True)

    def test_launcher_packaging_and_proxy_wiring(self):
        mode = stat.S_IMODE(LAUNCHER.stat().st_mode)
        # Check owner-exec bit (git mode 100755); the rootfs stage's `chmod -R a+rX,go-w`
        # propagates execute permission to group/other regardless of checkout umask.
        self.assertEqual(mode & 0o100, 0o100)
        self.assertEqual(
            LAUNCHER.read_text(encoding="utf-8").splitlines()[0],
            "#!/opt/conda/bin/python3 -I",
        )

        startup_opt = str(ROOT / "components/startup/rootfs/opt/scidesktop")
        sys.path.insert(0, startup_opt)
        try:
            c = SimpleNamespace(ServerProxy=SimpleNamespace(servers={}))
            exec(compile(PROXY_CONFIG.read_text(encoding="utf-8"), str(PROXY_CONFIG), "exec"), {"c": c})
        finally:
            if startup_opt in sys.path:
                sys.path.remove(startup_opt)
        vscode = c.ServerProxy.servers["vscode"]
        self.assertTrue(vscode["unix_socket"])
        self.assertTrue(callable(vscode.get("request_headers_override")))
        self.assertTrue(callable(vscode.get("rewrite_response")))
        self.assertEqual(
            vscode["command"][:2],
            ["/opt/scidesktop/code_server_ready.py", "/opt/code-server/bin/code-server"],
        )
        self.assertIn("--socket", vscode["command"])
        socket_idx = vscode["command"].index("--socket")
        self.assertEqual(vscode["command"][socket_idx + 1], "{unix_socket}")


class CodeServerDefaultsAndTrustTests(unittest.TestCase):
    @staticmethod
    def _load_proxy_server():
        startup_opt = str(ROOT / "components/startup/rootfs/opt/scidesktop")
        sys.path.insert(0, startup_opt)
        try:
            c = SimpleNamespace(ServerProxy=SimpleNamespace(servers={}))
            exec(
                compile(PROXY_CONFIG.read_text(encoding="utf-8"), str(PROXY_CONFIG), "exec"),
                {"c": c},
            )
            return c.ServerProxy.servers["vscode"]
        finally:
            if startup_opt in sys.path:
                sys.path.remove(startup_opt)

    @staticmethod
    def _matches_exclude(pattern: str, rel_path: str) -> bool:
        candidates = [rel_path]
        if pattern.startswith("**/"):
            suffix = pattern[3:]
            if fnmatch.fnmatch(rel_path, suffix):
                return True
            parts = rel_path.split("/")
            for i in range(len(parts)):
                if fnmatch.fnmatch("/".join(parts[i:]), suffix):
                    return True
        return any(fnmatch.fnmatch(c, pattern) for c in candidates)

    def test_proxy_flags_suppress_coder_promo_and_preserve_workspace_trust(self):
        vscode = self._load_proxy_server()
        cmd = vscode["command"]
        self.assertIn("--disable-telemetry", cmd)
        self.assertIn("--disable-update-check", cmd)
        self.assertIn("--disable-getting-started-override", cmd)
        self.assertIn("--builtin-extensions-dir", cmd)
        self.assertNotIn("--disable-file-downloads", cmd)
        self.assertNotIn("--disable-workspace-trust", cmd)
        for arg in cmd:
            self.assertNotIn("disable-workspace-trust", arg)

    def test_disable_downloads_env_adds_code_server_flag(self):
        prev = os.environ.get("SCIDESKTOP_DISABLE_DOWNLOADS")
        os.environ["SCIDESKTOP_DISABLE_DOWNLOADS"] = "true"
        try:
            vscode = self._load_proxy_server()
            self.assertIn("--disable-file-downloads", vscode["command"])
        finally:
            if prev is None:
                os.environ.pop("SCIDESKTOP_DISABLE_DOWNLOADS", None)
            else:
                os.environ["SCIDESKTOP_DISABLE_DOWNLOADS"] = prev

    def test_default_settings_polish_workbench_and_prevent_copilot_sdk_errors(self):
        settings = json.loads(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
        self.assertEqual(settings.get("update.mode"), "none")
        self.assertIs(settings.get("extensions.autoUpdate"), False)
        self.assertIs(settings.get("remote.autoForwardPorts"), False)
        self.assertIs(settings.get("remote.restoreForwardedPorts"), False)
        self.assertIs(settings.get("terminal.integrated.inheritEnv"), True)
        self.assertEqual(settings.get("telemetry.telemetryLevel"), "off")

        # Built-in AI features are disabled by default so VS Code's Agent Host
        # does not spawn against the pruned @microsoft/copilot-sdk native binary
        # or open an unauthenticated Copilot chat sidebar on first launch.
        self.assertIs(settings.get("chat.disableAIFeatures"), True)
        self.assertIs(settings.get("chat.defaultToCopilotHarness"), False)
        self.assertIs(settings.get("chat.editor.preferCopilotHarness"), False)

        # Clean first-run workbench without promotional/onboarding clutter.
        self.assertEqual(settings.get("workbench.startupEditor"), "none")
        self.assertEqual(
            settings.get("workbench.secondarySideBar.defaultVisibility"), "hidden"
        )
        self.assertIs(
            settings.get("workbench.welcomePage.walkthroughs.openOnInstall"), False
        )
        self.assertIs(
            settings.get("workbench.welcomePage.experimentalOnboarding"), False
        )

        # Dockerfile keeps pruning @microsoft/copilot-sdk-linux-* to avoid
        # ~223 MB bloat, matching the disabled-by-default AI runtime setting.
        dockerfile = CODE_SERVER_DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("@microsoft/copilot-sdk-linux-", dockerfile)

    def test_workspace_trust_is_strictly_preserved(self):
        raw_settings = DEFAULT_SETTINGS.read_text(encoding="utf-8")
        settings = json.loads(raw_settings)

        self.assertIsNot(settings.get("security.workspace.trust.enabled"), False)
        for key in settings:
            self.assertFalse(
                key.startswith("security.workspace.trust"),
                f"default settings must not override Workspace Trust key {key!r}",
            )
        self.assertNotIn("/home/jovyan", raw_settings)

        # No rootfs file may disable Workspace Trust or pre-seed a global trust
        # store for /home/jovyan.
        for path in CODE_SERVER_ROOTFS.rglob("*"):
            if not path.is_file() or path.is_symlink() or "__pycache__" in path.parts:
                continue
            self.assertNotIn(
                path.name,
                {"state.vscdb", "storage.json", "argv.json"},
                f"unexpected pre-seeded state/config file: {path}",
            )
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("--disable-workspace-trust", text, str(path))
            self.assertNotIn("security.workspace.trust.enabled", text, str(path))
            self.assertNotIn("trustedFolders", text, str(path))
            self.assertNotIn("/home/jovyan", text, str(path))

    def test_files_exclude_hides_internal_container_dotfiles_conservatively(self):
        settings = json.loads(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
        excludes = settings.get("files.exclude")
        self.assertIsInstance(excludes, dict)
        active_patterns = [pat for pat, enabled in excludes.items() if enabled]

        for hidden in (
            ".ipynb_checkpoints",
            "analysis/.ipynb_checkpoints",
            ".cache",
            ".local",
            ".vscode-oss-shared",
            ".dbus",
            ".lmod.d",
            ".apptainer",
            ".pki",
            ".nv",
            ".npm",
        ):
            self.assertTrue(
                any(self._matches_exclude(p, hidden) for p in active_patterns),
                f"expected internal container dotfile {hidden!r} to be hidden",
            )

        for preserved in (
            ".gitignore",
            "project/.gitignore",
            ".gitattributes",
            ".env",
            "project/.env.local",
            ".bashrc",
            ".profile",
            ".config",
            ".config/opencode/AGENTS.md",
            ".ssh",
            ".jupyter",
            ".claude",
            ".codex",
            ".vscode",
            ".github",
            "getting-started.ipynb",
            "work/analysis.py",
        ):
            self.assertFalse(
                any(self._matches_exclude(p, preserved) for p in active_patterns),
                f"must NOT hide important user file/directory {preserved!r}",
            )


class CodeServerSettingsMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_launcher_module()
        cls.default_settings = json.loads(DEFAULT_SETTINGS.read_text(encoding="utf-8"))

    def setUp(self):
        self.tmp_path = Path(tempfile.mkdtemp(prefix="code-server-migrate-test-"))
        self.data_dir = self.tmp_path / "home" / ".local" / "share" / "code-server"
        self.user_dir = self.data_dir / "User"
        self.settings_path = self.user_dir / "settings.json"
        self.marker_path = self.user_dir / self.mod.SETTINGS_MIGRATION_MARKER

    def tearDown(self):
        for root, dirs, files in os.walk(self.tmp_path):
            for name in dirs:
                p = Path(root) / name
                if not p.is_symlink():
                    try:
                        p.chmod(0o700)
                    except OSError:
                        pass
            for name in files:
                p = Path(root) / name
                if not p.is_symlink():
                    try:
                        p.chmod(0o600)
                    except OSError:
                        pass
        shutil.rmtree(self.tmp_path, ignore_errors=True)

    def _write_user_settings(self, text: str, mode: int = 0o644) -> None:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(text, encoding="utf-8")
        self.settings_path.chmod(mode)

    def test_pre_s7_returning_user_receives_s7_defaults_and_marker(self):
        pre_s7 = {
            "update.mode": "none",
            "extensions.autoUpdate": False,
            "remote.autoForwardPorts": False,
            "remote.restoreForwardedPorts": False,
            "terminal.integrated.inheritEnv": True,
        }
        self._write_user_settings(json.dumps(pre_s7, indent=4) + "\n", mode=0o640)

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir,
            defaults_path=DEFAULT_SETTINGS,
        )

        self.assertTrue(changed)
        self.assertTrue(self.marker_path.is_file())
        self.assertEqual(stat.S_IMODE(self.settings_path.stat().st_mode), 0o640)
        migrated = json.loads(self.settings_path.read_text(encoding="utf-8"))
        for key, value in self.default_settings.items():
            self.assertEqual(migrated[key], value)
        for key in migrated:
            self.assertFalse(key.startswith("security.workspace.trust"))

    def test_marker_prevents_reverting_user_who_reenables_copilot(self):
        pre_s7 = {
            "update.mode": "none",
            "extensions.autoUpdate": False,
            "remote.autoForwardPorts": False,
            "remote.restoreForwardedPorts": False,
            "terminal.integrated.inheritEnv": True,
        }
        self._write_user_settings(json.dumps(pre_s7, indent=4) + "\n")

        self.assertTrue(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertTrue(self.marker_path.is_file())

        # VS Code removes chat.disableAIFeatures when a user enables AI features
        # because upstream's schema default is false.
        current = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(current["chat.disableAIFeatures"], True)
        del current["chat.disableAIFeatures"]
        after_user_edit = json.dumps(current, indent=4) + "\n"
        self.settings_path.write_text(after_user_edit, encoding="utf-8")

        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), after_user_edit)
        reloaded = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertNotIn("chat.disableAIFeatures", reloaded)

    def test_existing_user_overrides_preserved_untouched(self):
        custom = {
            "chat.disableAIFeatures": False,
            "files.exclude": {"**/.DS_Store": True},
            "workbench.startupEditor": "welcomePage",
            "editor.fontSize": 15,
        }
        self._write_user_settings(json.dumps(custom, indent=4) + "\n")

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
        )

        self.assertTrue(changed)
        self.assertTrue(self.marker_path.is_file())
        migrated = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(migrated["chat.disableAIFeatures"], False)
        self.assertEqual(migrated["files.exclude"], {"**/.DS_Store": True})
        self.assertEqual(migrated["workbench.startupEditor"], "welcomePage")
        self.assertEqual(migrated["editor.fontSize"], 15)
        self.assertEqual(migrated["telemetry.telemetryLevel"], "off")
        self.assertIs(migrated["chat.defaultToCopilotHarness"], False)
        self.assertEqual(migrated["workbench.secondarySideBar.defaultVisibility"], "hidden")

    def test_jsonc_comments_bom_and_trailing_commas_supported(self):
        jsonc = (
            "\ufeff{\n"
            "  // User comment with URL https://example.com\n"
            '  "update.mode": "none", /* inline block comment */\n'
            '  "custom.url": "https://example.org/a/*not-a-comment*/,}",\n'
            '  "custom.escaped": "quote \\" // still string \\\\",\n'
            '  "custom.list": [\n'
            '    "one",\n'
            '    "two", // trailing comma in array\n'
            "  ],\n"
            '  "terminal.integrated.inheritEnv": true // inline comment on last entry\n'
            "}\n"
        )
        self._write_user_settings(jsonc)

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
        )

        self.assertTrue(changed)
        self.assertTrue(self.marker_path.is_file())
        updated_text = self.settings_path.read_text(encoding="utf-8")
        # User comments, BOM, URLs, and 2-space indentation must remain intact.
        self.assertTrue(updated_text.startswith("\ufeff{"))
        self.assertIn("// User comment with URL https://example.com", updated_text)
        self.assertIn("/* inline block comment */", updated_text)
        self.assertIn("// trailing comma in array", updated_text)
        self.assertIn("// inline comment on last entry", updated_text)
        self.assertIn('\n  "chat.disableAIFeatures": true', updated_text)
        migrated = self.mod._loads_jsonc(updated_text)
        self.assertIsInstance(migrated, dict)
        self.assertEqual(migrated["custom.url"], "https://example.org/a/*not-a-comment*/,}")
        self.assertEqual(migrated["custom.escaped"], 'quote " // still string \\')
        self.assertEqual(migrated["custom.list"], ["one", "two"])
        self.assertIs(migrated["chat.disableAIFeatures"], True)
        self.assertEqual(migrated["workbench.startupEditor"], "none")

        # Also verify trailing-comma JSONC objects and compact single-line objects.
        for name, raw in (
            ("trailing-comma", '{\n  "update.mode": "none", /* keep */\n}\n'),
            ("single-line", '{"update.mode": "none"}'),
            ("empty-object", "{}"),
        ):
            dd = self.tmp_path / f"jsonc-{name}"
            (dd / "User").mkdir(parents=True)
            sf = dd / "User" / "settings.json"
            sf.write_text(raw, encoding="utf-8")
            self.assertTrue(
                self.mod.migrate_user_settings(user_data_dir=dd, defaults_path=DEFAULT_SETTINGS),
                name,
            )
            out_text = sf.read_text(encoding="utf-8")
            if "/* keep */" in raw:
                self.assertIn("/* keep */", out_text)
            parsed = self.mod._loads_jsonc(out_text)
            self.assertIs(parsed["chat.disableAIFeatures"], True, name)

    def test_empty_and_comments_only_settings_treated_as_empty_object(self):
        cases = (
            ("empty", ""),
            ("whitespace", "   \n\t\n"),
            ("bom-whitespace", "\ufeff  \n"),
            ("line-comment-no-nl", "// user notes without trailing newline"),
            ("block-and-line-comments", "// header\n/* block comment */\n"),
        )
        for name, raw in cases:
            dd = self.tmp_path / f"empty-{name}"
            (dd / "User").mkdir(parents=True)
            sf = dd / "User" / "settings.json"
            sf.write_text(raw, encoding="utf-8")

            changed = self.mod.migrate_user_settings(
                user_data_dir=dd, defaults_path=DEFAULT_SETTINGS
            )

            self.assertTrue(changed, name)
            self.assertTrue((dd / "User" / self.mod.SETTINGS_MIGRATION_MARKER).is_file(), name)
            updated = sf.read_text(encoding="utf-8")
            if "// user notes" in raw:
                self.assertIn("// user notes without trailing newline", updated)
            if "/* block comment */" in raw:
                self.assertIn("/* block comment */", updated)
            parsed = self.mod._loads_jsonc(updated)
            self.assertEqual(parsed, self.default_settings, name)

    def test_existing_s7_home_with_copilot_reenabled_is_not_reverted(self):
        # Simulates a user whose home was created with S7 defaults (carrying
        # chat.defaultToCopilotHarness) and who opted back into Copilot (which
        # removes chat.disableAIFeatures) before the migration marker existed.
        s7_without_disable = dict(self.default_settings)
        del s7_without_disable["chat.disableAIFeatures"]
        raw = json.dumps(s7_without_disable, indent=4) + "\n"
        self._write_user_settings(raw)

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
        )

        self.assertFalse(changed)
        self.assertTrue(self.marker_path.is_file())
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), raw)
        self.assertNotIn("chat.disableAIFeatures", json.loads(raw))

    def test_brand_new_home_creates_marker_without_rewriting_settings(self):
        raw = "// Keep this formatting\n" + DEFAULT_SETTINGS.read_text(encoding="utf-8")
        self._write_user_settings(raw)

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
        )

        self.assertFalse(changed)
        self.assertTrue(self.marker_path.is_file())
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), raw)

    def test_missing_settings_file_seeds_defaults_and_respects_later_deletion(self):
        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
        )

        self.assertTrue(changed)
        self.assertTrue(self.marker_path.is_file())
        self.assertEqual(stat.S_IMODE(self.settings_path.stat().st_mode), 0o600)
        seeded = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(seeded, self.default_settings)

        self.settings_path.unlink()
        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertFalse(self.settings_path.exists())

    def test_malformed_and_non_object_json_left_untouched(self):
        deep_nested = (b'{"a":' * 200000) + b"1" + (b"}" * 200000)
        bad_payloads = [
            b'{"update.mode": "none"',
            b"{,}",
            b'{"a": 1,, }',
            b'{"a": 1} /* unterminated',
            b'{"a": "\\ud800"}',
            b'{"n": 1e999}',
            b'{"n": NaN}',
            b'{"n": Infinity}',
            deep_nested,
            b"[1, 2, 3]\n",
            b'"just a string"\n',
            b"42\n",
            b"null\n",
            b"true\n",
            b"\xff\xfe{invalid-utf8}",
        ]
        for idx, payload in enumerate(bad_payloads):
            data_dir = self.tmp_path / f"bad-{idx}"
            user_dir = data_dir / "User"
            user_dir.mkdir(parents=True)
            settings_file = user_dir / "settings.json"
            settings_file.write_bytes(payload)

            changed = self.mod.migrate_user_settings(
                user_data_dir=data_dir, defaults_path=DEFAULT_SETTINGS
            )

            self.assertFalse(changed, f"payload {idx}: {payload[:80]!r}")
            self.assertEqual(settings_file.read_bytes(), payload)
            self.assertFalse((user_dir / self.mod.SETTINGS_MIGRATION_MARKER).exists())

    def test_run_launches_child_even_on_pathological_settings_or_migration_error(self):
        deep_nested = (b'{"a":' * 200000) + b"1" + (b"}" * 200000)
        fake_cs = self.tmp_path / "fake-cs-ok"
        fake_cs.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(0)\n", encoding="utf-8")
        fake_cs.chmod(0o755)
        socket_dir = Path(tempfile.mkdtemp(prefix="jupyter-server-proxy-", dir="/tmp"))
        try:
            for name, payload in (
                ("surrogate", b'{"a":"\\ud800"}'),
                ("overflow", b'{"n":1e999}'),
                ("deep-nesting", deep_nested),
            ):
                dd = self.tmp_path / f"run-{name}"
                (dd / "User").mkdir(parents=True)
                sf = dd / "User" / "settings.json"
                sf.write_bytes(payload)
                with mock.patch.object(self.mod, "DEFAULT_SETTINGS_PATH", DEFAULT_SETTINGS):
                    rc = self.mod.run(
                        [
                            str(fake_cs),
                            "--user-data-dir",
                            str(dd),
                            "--socket",
                            str(socket_dir / "socket"),
                        ]
                    )
                self.assertEqual(rc, 0, name)
                self.assertEqual(sf.read_bytes(), payload, name)
                self.assertFalse((dd / "User" / self.mod.SETTINGS_MIGRATION_MARKER).exists(), name)

            # Even an unexpected error inside migrate_user_settings must not block startup.
            stderr = io.StringIO()
            with (
                mock.patch.object(
                    self.mod, "migrate_user_settings", side_effect=RuntimeError("boom")
                ),
                mock.patch.object(self.mod.sys, "stderr", stderr),
            ):
                rc = self.mod.run(
                    [
                        str(fake_cs),
                        "--socket",
                        str(socket_dir / "socket"),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertIn("warning: settings migration skipped (RuntimeError)", stderr.getvalue())
        finally:
            shutil.rmtree(socket_dir, ignore_errors=True)

    def test_symlink_settings_and_symlink_dirs_left_untouched(self):
        # Case 1: settings.json is a symlink to another file.
        outside = self.tmp_path / "outside.json"
        outside.write_text('{"update.mode": "none"}\n', encoding="utf-8")
        self.user_dir.mkdir(parents=True)
        self.settings_path.symlink_to(outside)

        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertTrue(self.settings_path.is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), '{"update.mode": "none"}\n')
        self.assertFalse(self.marker_path.exists())

        # Case 2: dangling symlink settings.json.
        dangling_dir = self.tmp_path / "dangling"
        (dangling_dir / "User").mkdir(parents=True)
        missing_target = self.tmp_path / "never-created.json"
        dangling_link = dangling_dir / "User" / "settings.json"
        dangling_link.symlink_to(missing_target)

        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=dangling_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertTrue(dangling_link.is_symlink())
        self.assertFalse(missing_target.exists())

        # Case 3: symlinked User directory logs a short stderr note and stays untouched.
        real_user_dir = self.tmp_path / "real-user-dir"
        real_user_dir.mkdir()
        (real_user_dir / "settings.json").write_text('{"update.mode": "none"}\n', encoding="utf-8")
        linked_data_dir = self.tmp_path / "linked-data"
        linked_data_dir.mkdir()
        (linked_data_dir / "User").symlink_to(real_user_dir)

        stderr = io.StringIO()
        with mock.patch.object(self.mod.sys, "stderr", stderr):
            self.assertFalse(
                self.mod.migrate_user_settings(
                    user_data_dir=linked_data_dir, defaults_path=DEFAULT_SETTINGS
                )
            )
        self.assertIn("symlinked directory", stderr.getvalue())
        self.assertEqual(
            (real_user_dir / "settings.json").read_text(encoding="utf-8"),
            '{"update.mode": "none"}\n',
        )
        self.assertFalse((real_user_dir / self.mod.SETTINGS_MIGRATION_MARKER).exists())

        # Case 3b: symlinked code-server directory also logs a short stderr note.
        real_cs_dir = self.tmp_path / "real-cs-dir"
        (real_cs_dir / "User").mkdir(parents=True)
        (real_cs_dir / "User" / "settings.json").write_text(
            '{"update.mode": "none"}\n', encoding="utf-8"
        )
        linked_cs_dir = self.tmp_path / "linked-cs"
        linked_cs_dir.symlink_to(real_cs_dir)

        stderr = io.StringIO()
        with mock.patch.object(self.mod.sys, "stderr", stderr):
            self.assertFalse(
                self.mod.migrate_user_settings(
                    user_data_dir=linked_cs_dir, defaults_path=DEFAULT_SETTINGS
                )
            )
        self.assertIn("symlinked directory", stderr.getvalue())
        self.assertFalse((real_cs_dir / "User" / self.mod.SETTINGS_MIGRATION_MARKER).exists())

        # Case 4: settings.json is a directory.
        dir_settings = self.tmp_path / "dir-settings"
        (dir_settings / "User" / "settings.json").mkdir(parents=True)
        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=dir_settings, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertTrue((dir_settings / "User" / "settings.json").is_dir())

    def test_readonly_home_and_readonly_settings_handled_gracefully(self):
        # Case 1: read-only settings.json (0400).
        original = '{"update.mode": "none"}\n'
        self._write_user_settings(original, mode=0o400)

        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=DEFAULT_SETTINGS
            )
        )
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), original)
        self.assertFalse(self.marker_path.exists())

        # Case 2: simulated EROFS (read-only filesystem) during write.
        rofs_dir = self.tmp_path / "rofs"
        (rofs_dir / "User").mkdir(parents=True)
        (rofs_dir / "User" / "settings.json").write_text(original, encoding="utf-8")
        with mock.patch.object(
            self.mod,
            "_atomic_write_dirfd",
            side_effect=OSError(errno.EROFS, "Read-only file system"),
        ):
            self.assertFalse(
                self.mod.migrate_user_settings(
                    user_data_dir=rofs_dir, defaults_path=DEFAULT_SETTINGS
                )
            )
        self.assertEqual((rofs_dir / "User" / "settings.json").read_text(encoding="utf-8"), original)
        self.assertFalse((rofs_dir / "User" / self.mod.SETTINGS_MIGRATION_MARKER).exists())

        # Case 3: real chmod 0500 directory when running non-root.
        if os.geteuid() != 0:
            ro_dir = self.tmp_path / "ro-dir"
            (ro_dir / "User").mkdir(parents=True)
            (ro_dir / "User" / "settings.json").write_text(original, encoding="utf-8")
            (ro_dir / "User").chmod(0o500)
            try:
                self.assertFalse(
                    self.mod.migrate_user_settings(
                        user_data_dir=ro_dir, defaults_path=DEFAULT_SETTINGS
                    )
                )
                self.assertEqual(
                    (ro_dir / "User" / "settings.json").read_text(encoding="utf-8"),
                    original,
                )
            finally:
                (ro_dir / "User").chmod(0o700)

    def test_migration_never_injects_workspace_trust_keys(self):
        poisoned_defaults = self.tmp_path / "poisoned-defaults.json"
        poisoned_defaults.write_text(
            json.dumps(
                {
                    "chat.disableAIFeatures": True,
                    "security.workspace.trust": False,
                    "security.workspace.trust.enabled": False,
                    "security.workspace.trust.untrustedFiles": "open",
                }
            ),
            encoding="utf-8",
        )
        self._write_user_settings('{"update.mode": "none"}\n')

        changed = self.mod.migrate_user_settings(
            user_data_dir=self.data_dir, defaults_path=poisoned_defaults
        )

        self.assertTrue(changed)
        migrated = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(migrated["chat.disableAIFeatures"], True)
        for key in migrated:
            self.assertFalse(key.startswith("security.workspace.trust"))

    def test_xdg_data_home_and_missing_defaults_behavior(self):
        self._write_user_settings('{"update.mode": "none"}\n')
        missing_defaults = self.tmp_path / "nonexistent-defaults.json"
        self.assertFalse(
            self.mod.migrate_user_settings(
                user_data_dir=self.data_dir, defaults_path=missing_defaults
            )
        )
        self.assertFalse(self.marker_path.exists())

        xdg_base = self.tmp_path / "xdg-data"
        xdg_user = xdg_base / "code-server" / "User"
        xdg_user.mkdir(parents=True)
        (xdg_user / "settings.json").write_text('{"update.mode": "none"}\n', encoding="utf-8")
        with mock.patch.dict(
            os.environ, {"HOME": str(self.tmp_path / "home"), "XDG_DATA_HOME": str(xdg_base)}, clear=False
        ):
            self.assertTrue(self.mod.migrate_user_settings(defaults_path=DEFAULT_SETTINGS))
        migrated = json.loads((xdg_user / "settings.json").read_text(encoding="utf-8"))
        self.assertIs(migrated["chat.disableAIFeatures"], True)
        self.assertTrue((xdg_user / self.mod.SETTINGS_MIGRATION_MARKER).is_file())

    def test_cli_migrate_settings_and_launcher_run_integration(self):
        self._write_user_settings('{"update.mode": "none"}\n')
        with (
            mock.patch.object(self.mod, "DEFAULT_SETTINGS_PATH", DEFAULT_SETTINGS),
            mock.patch.dict(
                os.environ,
                {"HOME": str(self.tmp_path / "home"), "XDG_DATA_HOME": ""},
                clear=False,
            ),
        ):
            self.assertEqual(self.mod.main(["--migrate-settings"]), 0)
        migrated = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertIs(migrated["chat.disableAIFeatures"], True)
        self.assertTrue(self.marker_path.is_file())

        # Verify run() invokes migration before starting code-server using --user-data-dir.
        launch_data = self.tmp_path / "launch-data"
        (launch_data / "User").mkdir(parents=True)
        (launch_data / "User" / "settings.json").write_text(
            '{"update.mode": "none"}\n', encoding="utf-8"
        )
        observed = self.tmp_path / "observed.json"
        fake_cs = self.tmp_path / "fake-code-server"
        fake_cs.write_text(
            f"#!{sys.executable}\n"
            "import shutil, sys\n"
            f"shutil.copyfile({str(launch_data / 'User' / 'settings.json')!r}, {str(observed)!r})\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        fake_cs.chmod(0o755)
        socket_dir = Path(tempfile.mkdtemp(prefix="jupyter-server-proxy-", dir="/tmp"))
        try:
            with mock.patch.object(self.mod, "DEFAULT_SETTINGS_PATH", DEFAULT_SETTINGS):
                rc = self.mod.run(
                    [
                        str(fake_cs),
                        "--user-data-dir",
                        str(launch_data),
                        "--socket",
                        str(socket_dir / "socket"),
                    ]
                )
            self.assertEqual(rc, 0)
            seen_at_start = json.loads(observed.read_text(encoding="utf-8"))
            self.assertIs(seen_at_start["chat.disableAIFeatures"], True)
            self.assertTrue((launch_data / "User" / self.mod.SETTINGS_MIGRATION_MARKER).is_file())
        finally:
            shutil.rmtree(socket_dir, ignore_errors=True)

    def test_before_notebook_hook_packaging_and_exit_zero(self):
        self.assertTrue(MIGRATION_HOOK.is_file())
        mode = stat.S_IMODE(MIGRATION_HOOK.stat().st_mode)
        self.assertEqual(mode & 0o100, 0o100)
        text = MIGRATION_HOOK.read_text(encoding="utf-8")
        self.assertIn("/opt/scidesktop/code_server_ready.py", text)
        self.assertIn("--migrate-settings", text)
        self.assertIn("/opt/scidesktop/run-as-user", text)

        env = dict(os.environ)
        env["HOME"] = str(self.tmp_path / "home")
        env["XDG_DATA_HOME"] = ""
        res = subprocess.run([str(MIGRATION_HOOK)], env=env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
