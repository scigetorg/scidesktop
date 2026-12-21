"""Offline checks for the shared application list, launch actions, and lifecycle."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "components/selkies/rootfs/opt/scidesktop"))
import launch_status  # noqa: E402
import scidesktop_apps as apps  # noqa: E402


def _import_desktop_app():
    """Import desktop_app with lightweight stubs when Xlib/Jupyter are absent."""
    stubs = {}
    for name in [
        "jupyter_server", "jupyter_server.auth", "jupyter_server.auth.decorator",
        "jupyter_server.base", "jupyter_server.base.handlers", "jupyter_server.utils",
        "tornado", "Xlib", "Xlib.protocol",
    ]:
        if name not in sys.modules:
            mod = types.ModuleType(name)
            sys.modules[name] = mod
            stubs[name] = mod
    if "jupyter_server.auth.decorator" in stubs:
        stubs["jupyter_server.auth.decorator"].authorized = lambda **kw: (lambda f: f)
    if "jupyter_server.base.handlers" in stubs:
        stubs["jupyter_server.base.handlers"].APIHandler = object
    if "jupyter_server.utils" in stubs:
        stubs["jupyter_server.utils"].url_path_join = lambda *p: "/".join(p)
    if "tornado" in stubs:
        stubs["tornado"].web = types.SimpleNamespace(authenticated=lambda f: f, HTTPError=RuntimeError)
    if "Xlib" in stubs:
        class _XError(Exception):
            pass
        stubs["Xlib"].X = types.SimpleNamespace(AnyPropertyType=0, CurrentTime=0, SubstructureRedirectMask=0, SubstructureNotifyMask=0)
        stubs["Xlib"].display = types.SimpleNamespace(Display=None)
        stubs["Xlib"].error = types.SimpleNamespace(XError=_XError)
    if "Xlib.protocol" in stubs:
        stubs["Xlib.protocol"].event = types.SimpleNamespace()
    import desktop_app
    return desktop_app


class ApplicationsTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.enterContext(patch.dict(os.environ, SCIDESKTOP_APP_DIRS=root.name))
        self.entry("napari", "napari 0.6 (EESSI/2025.06)", "eessi-launch napari napari",
                   "X-Scidesktop-Category=EESSI\nCategories=Science;Graphics;")

    def entry(self, slug, name, command, extra=""):
        (self.root / f"{slug}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec={command}\n{extra}\n"
        )

    def test_mixed_versions_and_commands(self):
        catalog = [
            dict(name=f"Napari/{v}", tool="Napari", version=v, catalog=c, categories=["visualization"],
                 description="Image viewer", shadowed=c == "lab", launchers=[
                     dict(label="Alternative", args=["napari-alt"]),
                     dict(label="napari", args=["napari", "--viewer"]),
                 ])
            for v, c in [("0.9", "microscopy"), ("0.10", "microscopy"), ("0.10", "lab")]
        ]
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(catalog))):
            data, commands = apps.applications()
            self.assertEqual(apps.applications()[1], commands)
        app, = data["apps"]
        self.assertEqual(app["name"], "napari")
        self.assertEqual([v["version"] for v in app["variants"]], ["0.10", "0.9", "0.6"])
        latest, _, alternate = app["variants"]
        self.assertEqual(alternate["categories"], ["science", "visualization"])
        primary, other, terminal = [commands[action["id"]] for action in latest["actions"]]
        target = ["--catalog", "microscopy", "--", "Napari/0.10"]
        self.assertEqual(primary, [apps.SCIGET, "exec", *target, "napari", "--viewer"])
        self.assertEqual(other[-1], "napari-alt")
        self.assertEqual(terminal, [apps.SCIGET, "shell", *target])
        self.assertEqual(commands[alternate["actions"][0]["id"]], ["eessi-launch", "napari", "napari"])
        self.assertNotIn("eessi-launch", json.dumps(data))
        self.assertNotIn("--viewer", json.dumps(data))

    def test_shortcuts_survive_catalog_failure_and_refresh(self):
        self.entry("hidden", "Hidden", "false", "Hidden=true")
        self.entry("bad", "Bad", '"unterminated')
        self.entry("ignored", "Ignored", "false", "NoDisplay=true")
        self.entry("space", "A tool", 'tool "one argument" %F 100%%', "Terminal=true")
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("sciget", 5)):
            data, commands = apps.applications()
        self.assertTrue(data["warning"])
        self.assertEqual([a["name"] for a in data["apps"]], ["A tool", "napari"])
        action = data["apps"][0]["variants"][0]["actions"][0]
        self.assertEqual(commands[action["id"]], [
            "xfce4-terminal", "--disable-server", "-x", "tool", "one argument", "100%",
        ])
        self.entry("space", "A tool", "changed")
        self.assertNotIn(action["id"], apps.applications(include_catalog=False)[1])

    def test_downloads_are_interactive_and_ready_guis_direct(self):
        argv = [apps.SCIGET, "exec", "--catalog", "microscopy", "--", "viewer/2", "view", "$HOME"]
        with patch.object(subprocess, "run") as check:
            check.return_value.returncode = 0
            self.assertEqual(apps.launch_command(argv), argv)
            self.assertEqual(check.call_args.args[0], [*argv[:2], "--dry-run", *argv[2:]])
            check.return_value.returncode = 1
            cmd = apps.launch_command(argv)
            titled = apps.launch_command(argv, title="Viewer\n\x1b[31m(2)")
        self.assertEqual(cmd[:3], ["xfce4-terminal", "--disable-server", "-x"])
        self.assertEqual(cmd[-len(argv):], argv)
        self.assertEqual(titled[:4], ["xfce4-terminal", "--disable-server", "--title=Viewer [31m(2)", "-x"])
        self.assertEqual(titled[-len(argv):], argv)

    def test_eessi_terminal_opens_immediately_and_loads_inside(self):
        generated = [
            "/usr/local/bin/eessi-launch", "--stack", "2025.06", "--", "R-bundle-CRAN/2025.11-foss-2025b",
            "xfce4-terminal", "--disable-server", "--title=R + CRAN 2025.11 (EESSI/2025.06)", "-x", "R",
        ]
        cmd = apps.launch_command(generated, title="R + CRAN (2025.11 · EESSI 2025.06)")
        self.assertEqual(cmd[:4], [
            "xfce4-terminal", "--disable-server", "--title=R + CRAN 2025.11 (EESSI/2025.06)", "-x",
        ])
        self.assertEqual(cmd[-6:], [
            "/usr/local/bin/eessi-launch", "--stack", "2025.06", "--", "R-bundle-CRAN/2025.11-foss-2025b", "R",
        ])

        static = [
            "/usr/local/bin/eessi-launch", "R-bundle-CRAN",
            "xfce4-terminal", "--disable-server", "--title=R + CRAN (EESSI)", "-e", "R",
        ]
        cmd_static = apps.launch_command(static)
        self.assertEqual(cmd_static[:4], [
            "xfce4-terminal", "--disable-server", "--title=R + CRAN (EESSI)", "-x",
        ])
        self.assertEqual(cmd_static[-3:], ["/usr/local/bin/eessi-launch", "R-bundle-CRAN", "R"])

        # Unsupported trailing arguments after -e fall back unchanged.
        trailing = ["/usr/local/bin/eessi-launch", "R", "xfce4-terminal", "-e", "R", "--extra"]
        self.assertEqual(apps.launch_command(trailing), trailing)

        # Non-terminal EESSI GUI launcher stays direct.
        gui = ["/usr/local/bin/eessi-launch", "--stack", "2025.06", "--", "ParaView/6.0.1", "paraview"]
        self.assertEqual(apps.launch_command(gui, title="ParaView"), gui)

    def test_action_titles_and_sanitized_progress_helpers(self):
        data, _ = apps.applications(include_catalog=False)
        titles = apps.action_titles(data)
        self.assertEqual(list(titles.values()), ["napari (0.6 · EESSI 2025.06)"])

        log_file = self.root / "app.log"
        log_file.write_text(
            "secret token=abc123\n"
            "[eessi] Loading \x1b[32mEESSI/2025.06\x1b[0m...\n"
            "[eessi] Loading module ParaView...\n"
            "arbitrary app stderr must not leak\n"
        )
        # Only trusted [eessi] lines are returned by read_trusted_progress, with C0/C1 control chars stripped.
        self.assertEqual(launch_status.read_trusted_progress(log_file), "Loading module ParaView...")
        self.assertEqual(launch_status.sanitize_text("a\x9b31mb\x07c"), "a 31mb c")
        self.assertEqual(launch_status.read_log_tail(log_file, max_lines=2), [
            "[eessi] Loading module ParaView...",
            "arbitrary app stderr must not leak",
        ])
        # A log with no [eessi] markers returns empty progress (never raw stderr).
        raw_log = self.root / "raw.log"
        raw_log.write_text("DATABASE_URL=postgres://secret\n")
        self.assertEqual(launch_status.read_trusted_progress(raw_log), "")

    def test_icewm_toolbar_launches_go_sciget(self):
        toolbar = (REPO_ROOT / "components/os-ubuntu/rootfs/etc/X11/icewm/toolbar").read_text(encoding="utf-8")
        progs = [line.strip() for line in toolbar.splitlines() if line.strip().startswith("prog ")]
        self.assertTrue(progs, toolbar)
        self.assertIn("xfce4-terminal", progs[0])
        self.assertIn("--disable-server", progs[0])
        self.assertIn("-x /usr/local/bin/sciget", progs[0])
        self.assertNotIn("scidesktop_apps.py", toolbar)

    def test_desktop_app_lifecycle_slow_failure_timeout_and_expiry(self):
        da = _import_desktop_app()
        da.running.clear()
        da.launches.clear()

        class FakeDisplay:
            def __init__(self, windows_seq):
                self._seq = iter(windows_seq)
                self._last = []
                self.closed = False

            def next_windows(self):
                try:
                    self._last = next(self._seq)
                except StopIteration:
                    pass
                return list(self._last)

            def flush(self):
                pass

            def close(self):
                self.closed = True

        class FakeProc:
            def __init__(self, pid, rc_after=None, rc=0):
                self.pid = pid
                self._rc_after = rc_after
                self._rc = rc
                self.returncode = None
                self._polls = 0
                self.waited = False

            def poll(self):
                self._polls += 1
                if self._rc_after is not None and self._polls >= self._rc_after:
                    self.returncode = self._rc
                return self.returncode

            def wait(self, timeout=None):
                self.waited = True
                if self.returncode is None:
                    self.returncode = self._rc
                return self.returncode

        # 1) Slow failure while status window (wid=99) is open must still transition
        #    to failed and spawn the desktop error window.
        log_path = self.root / "fail.log"
        log_path.write_text("boom\n")
        proc = FakeProc(pid=12345, rc_after=2, rc=2)
        launch = da.Launch(
            launch_id="a" * 32, action_key="d" + "1" * 64, proc=proc,
            started=time.monotonic() - 1.0, label="ParaView",
            log_path=str(log_path), is_terminal=False,
        )
        da.running[launch.action_key] = launch
        da.launches[launch.launch_id] = launch
        disp = FakeDisplay([[99], [99], [99]])
        spawned = []

        def fake_spawn(item, mode="spinner", exit_code=None):
            spawned.append((mode, exit_code))
            return FakeProc(pid=99999, rc_after=1, rc=0)

        with patch.object(da, "session_display", return_value=":20"), \
             patch.object(da.xdisplay, "Display", return_value=disp), \
             patch.object(da, "client_list", side_effect=lambda d: d.next_windows()), \
             patch.object(da, "is_internal_window", side_effect=lambda d, wid: wid == 99), \
             patch.object(da, "is_main_window", side_effect=lambda d, wid: wid != 99), \
             patch.object(da, "_spawn_status_window", side_effect=fake_spawn), \
             patch.object(da, "_close_status_window"), \
             patch.object(da.time, "sleep"):
            da.watch_for_window(set(), launch)

        self.assertEqual(launch.state, "failed")
        self.assertEqual(launch.detail, "Exited with code 2")
        self.assertIn(("error", 2), spawned)
        self.assertTrue(proc.waited)

        status = da.get_launch_status(launch.launch_id)
        self.assertEqual(status["status"], "failed")
        self.assertEqual(status["detail"], "Exited with code 2")

        # 2) Timeout transitions to timed_out before proc.wait() blocks.
        timeout_proc = FakeProc(pid=23456, rc_after=None, rc=0)
        seen_state_at_wait = []
        orig_wait = timeout_proc.wait

        def record_wait(timeout=None):
            seen_state_at_wait.append(timeout_launch.state)
            return orig_wait(timeout=timeout)

        timeout_proc.wait = record_wait
        timeout_launch = da.Launch(
            launch_id="b" * 32, action_key="d" + "2" * 64, proc=timeout_proc,
            started=time.monotonic(), label="WhiteRabbit",
            log_path=str(self.root / "timeout.log"), is_terminal=False,
        )
        da.running[timeout_launch.action_key] = timeout_launch
        da.launches[timeout_launch.launch_id] = timeout_launch
        disp2 = FakeDisplay([[]])
        with patch.object(da, "WINDOW_WAIT_S", 0.0), \
             patch.object(da, "session_display", return_value=":20"), \
             patch.object(da.xdisplay, "Display", return_value=disp2), \
             patch.object(da, "client_list", return_value=[]), \
             patch.object(da, "_close_status_window"):
            da.watch_for_window(set(), timeout_launch)
        self.assertEqual(seen_state_at_wait, ["timed_out"])

        # 3) Expired failed entry is pruned from memory while keeping its diagnostic log;
        #    expired exited entry removes its log file.
        launch.finished_at = time.monotonic() - (da.FINISHED_TTL_S + 5)
        self.assertEqual(da.get_launch_status(launch.launch_id)["status"], "idle")
        self.assertTrue(log_path.exists())

        ok_log = self.root / "ok.log"
        ok_log.write_text("done\n")
        ok_launch = da.Launch(
            launch_id="c" * 32, action_key="d" + "3" * 64,
            proc=FakeProc(pid=34567, rc_after=1, rc=0),
            started=time.monotonic() - 200.0, label="OkApp",
            log_path=str(ok_log), is_terminal=False, state="exited",
            finished_at=time.monotonic() - (da.FINISHED_TTL_S + 5),
        )
        ok_launch.proc.poll()
        da.launches[ok_launch.launch_id] = ok_launch
        self.assertEqual(da.get_launch_status(ok_launch.launch_id)["status"], "idle")
        self.assertFalse(ok_log.exists())


if __name__ == "__main__":
    unittest.main()
