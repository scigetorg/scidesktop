#!/usr/bin/env python3
"""Checkout unit tests for components/code-server's socket readiness launcher."""
from __future__ import annotations

import fnmatch
import importlib.util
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


if __name__ == "__main__":
    unittest.main()
