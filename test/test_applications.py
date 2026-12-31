"""Offline checks for the shared application list, launch actions, and lifecycle."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import sys
import tempfile
import termios
import time
import types
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "components/selkies/rootfs/opt/scidesktop"))
import launch_status  # noqa: E402
import scidesktop_apps as apps  # noqa: E402

RUNNER_PATH = str(REPO_ROOT / "components/selkies/rootfs/opt/scidesktop/launch_status.py")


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
        class _HTTPError(Exception):
            def __init__(self, status_code=500, log_message=None, *args):
                super().__init__(log_message or str(status_code))
                self.status_code = status_code
        stubs["tornado"].web = types.SimpleNamespace(authenticated=lambda f: f, HTTPError=_HTTPError)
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


def _drive_runner_pty(mode, label, child_argv, progress_log, *, on_output=None, timeout=10.0):
    """Drive launch_status.py run inside a real PTY and return (rc, output_text, termios_restored)."""
    master_fd, slave_fd = pty.openpty()
    orig_attr = termios.tcgetattr(slave_fd)
    env = dict(os.environ, **{launch_status.PROGRESS_ENV: str(progress_log)})
    proc = subprocess.Popen(
        [sys.executable, RUNNER_PATH, "run", f"--mode={mode}", "--label", label, "--", *child_argv],
        stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
        close_fds=True, env=env,
    )
    os.close(slave_fd)
    captured = bytearray()
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master_fd], [], [], 0.05)
            if ready:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                captured.extend(chunk)
                if on_output is not None:
                    on_output(captured, master_fd)
            elif proc.poll() is not None:
                break
        rc = proc.wait(timeout=5)
        after_attr = termios.tcgetattr(master_fd)
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        raise
    finally:
        os.close(master_fd)
    # ICANON and ECHO flags must be restored after raw mode exits.
    restored = bool(after_attr[3] & termios.ICANON) == bool(orig_attr[3] & termios.ICANON)
    return rc, captured.decode("utf-8", errors="replace"), restored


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

    def test_multi_entry_action_labels_preserve_commands_and_raw_metadata(self):
        catalog = [
            dict(
                name="libreoffice/24.8", tool="libreoffice", version="24.8", catalog="office",
                categories=["productivity"], description="Office suite with **Writer** and `localc`.",
                shadowed=False, launchers=[
                    dict(label="libreofficeWriter", args=["lowriter", "--norestore"]),
                    dict(label="libreofficeCalc", args=["localc"]),
                    dict(label="libreofficeImpress", args=["loimpress"]),
                    dict(label="libreofficeDraw", args=["lodraw"]),
                    dict(label="libreofficeMath", args=["lomath"]),
                    dict(label="libreoffice", args=["libreoffice"]),
                ],
            ),
            dict(
                name="libreoffice_arm64/24.8", tool="libreoffice_arm64", version="24.8", catalog="office",
                categories=["productivity"], description="ARM64 Office suite.",
                shadowed=False, launchers=[
                    dict(label="libreofficeWriter", args=["lowriter"]),
                    dict(label="libreofficeCalc", args=["localc"]),
                    dict(label="libreoffice", args=["libreoffice"]),
                ],
            ),
            dict(
                name="whiterabbit/0.10.0", tool="whiterabbit", version="0.10.0", catalog="omop",
                categories=["data management"], description="Scan source tables for OMOP ETL.",
                shadowed=False, launchers=[
                    dict(label="WhiteRabbit", args=["whiteRabbit", "--gui"]),
                    dict(label="Rabbit-in-a-Hat", args=["rabbitInAHat"]),
                ],
            ),
            dict(
                name="plantseg/1.8", tool="plantseg", version="1.8", catalog="microscopy",
                categories=["image analysis"], description="Cell segmentation.",
                shadowed=False, launchers=[
                    dict(label="PlantSeg (PanSeg)", args=["plantseg-gui"]),
                ],
            ),
            dict(
                name="suite/1.0", tool="suite", version="1.0", catalog="general",
                categories=["tools"], description="Mixed launcher naming patterns.",
                shadowed=False, launchers=[
                    dict(label="nnInteractive", args=["nnInteractive"]),
                    dict(label="PyFluxPro", args=["PyFluxPro"]),
                    dict(label="fMRIPrep", args=["fmriprep"]),
                    dict(label="MRIcroGL", args=["MRIcroGL"]),
                    dict(label="OpenSim", args=["opensim"]),
                    dict(label="suite-gui", args=["suite-gui"]),
                    dict(label="suite_3d_viewer", args=["suite_3d_viewer"]),
                    dict(label="suite_dMRIPrep", args=["suite-dmriprep"]),
                    dict(label="FSLeyes", args=["fsleyes"]),
                    dict(label="ITK-SNAP", args=["itksnap"]),
                    dict(label="terminal", args=["suite-term-gui"]),
                ],
            ),
            dict(
                name="cellprofiler/4.2", tool="cellprofiler", version="4.2", catalog="microscopy",
                categories=["image analysis"], description="Shared leading letters must not be stripped.",
                shadowed=False, launchers=[
                    dict(label="clean", args=["clean"]),
                    dict(label="clear", args=["clear"]),
                    dict(label="cluster", args=["cluster"]),
                ],
            ),
            dict(
                name="freesurfer/7.4", tool="freesurfer", version="7.4", catalog="neuroimaging",
                categories=["image analysis"], description="Shared fs prefix must not be stripped.",
                shadowed=False, launchers=[
                    dict(label="fsleyes", args=["fsleyes"]),
                    dict(label="fslview", args=["fslview"]),
                    dict(label="fsaverage", args=["fsaverage"]),
                ],
            ),
            dict(
                name="dups/1.0", tool="dups", version="1.0", catalog="general",
                categories=["tools"], description="Colliding formatted labels fall back safely.",
                shadowed=False, launchers=[
                    dict(label="dups-alpha", args=["alpha1"]),
                    dict(label="dups_alpha", args=["alpha2"]),
                    dict(label="Terminal", args=["gui-term-1"]),
                    dict(label="terminal", args=["gui-term-2"]),
                ],
            ),
        ]
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(catalog))):
            data, commands = apps.applications()

        by_name = {app["name"]: app for app in data["apps"]}

        # LibreOffice (sciget catalog keys): primary "Open" first, clean Writer/Calc/Impress/Draw/Math
        # labels, raw launcher names in rawLabel, and exact sciget exec argv preserved.
        lo_actions = by_name["libreoffice"]["variants"][0]["actions"]
        self.assertEqual(
            [a["label"] for a in lo_actions],
            ["Open", "Writer", "Calc", "Impress", "Draw", "Math", "Terminal"],
        )
        self.assertEqual(
            [a.get("rawLabel", "") for a in lo_actions],
            [
                "libreoffice", "libreofficeWriter", "libreofficeCalc",
                "libreofficeImpress", "libreofficeDraw", "libreofficeMath", "",
            ],
        )
        lo_target = ["--catalog", "office", "--", "libreoffice/24.8"]
        self.assertEqual(commands[lo_actions[0]["id"]], [apps.SCIGET, "exec", *lo_target, "libreoffice"])
        self.assertEqual(commands[lo_actions[1]["id"]], [apps.SCIGET, "exec", *lo_target, "lowriter", "--norestore"])
        self.assertEqual(commands[lo_actions[2]["id"]], [apps.SCIGET, "exec", *lo_target, "localc"])
        self.assertEqual(commands[lo_actions[-1]["id"]], [apps.SCIGET, "shell", *lo_target])
        self.assertNotIn("--norestore", json.dumps(data))

        # _arm64 tool suffix strips cleanly for primary and prefix matching.
        lo_arm_actions = by_name["libreoffice_arm64"]["variants"][0]["actions"]
        self.assertEqual([a["label"] for a in lo_arm_actions], ["Open", "Writer", "Calc", "Terminal"])
        self.assertEqual(
            commands[lo_arm_actions[1]["id"]],
            [apps.SCIGET, "exec", "--catalog", "office", "--", "libreoffice_arm64/24.8", "lowriter"],
        )

        # WhiteRabbit: primary matches tool name -> "Open"; Rabbit-in-a-Hat stays intact.
        wr_actions = by_name["whiterabbit"]["variants"][0]["actions"]
        self.assertEqual([a["label"] for a in wr_actions], ["Open", "Rabbit-in-a-Hat", "Terminal"])
        self.assertEqual([a.get("rawLabel", "") for a in wr_actions], ["WhiteRabbit", "", ""])
        wr_target = ["--catalog", "omop", "--", "whiterabbit/0.10.0"]
        self.assertEqual(commands[wr_actions[0]["id"]], [apps.SCIGET, "exec", *wr_target, "whiteRabbit", "--gui"])
        self.assertEqual(commands[wr_actions[1]["id"]], [apps.SCIGET, "exec", *wr_target, "rabbitInAHat"])
        self.assertNotIn("--gui", json.dumps(data))

        # Parenthetical suffix must not lose its leading app name.
        ps_actions = by_name["plantseg"]["variants"][0]["actions"]
        self.assertEqual([a["label"] for a in ps_actions], ["PlantSeg (PanSeg)", "Terminal"])

        # Mixed-case product names stay intact; redundant app prefixes and acronyms normalize cleanly.
        suite_actions = by_name["suite"]["variants"][0]["actions"]
        self.assertEqual(
            [a["label"] for a in suite_actions],
            [
                "nnInteractive", "PyFluxPro", "fMRIPrep", "MRIcroGL", "OpenSim",
                "GUI", "3D Viewer", "dMRIPrep", "FSLeyes", "ITK-SNAP", "Launch terminal", "Terminal",
            ],
        )
        self.assertEqual(
            commands[suite_actions[10]["id"]],
            [apps.SCIGET, "exec", "--catalog", "general", "--", "suite/1.0", "suite-term-gui"],
        )

        # No speculative abbreviation stripping on ordinary words or shared fs prefixes.
        self.assertEqual(
            [a["label"] for a in by_name["cellprofiler"]["variants"][0]["actions"]],
            ["Clean", "Clear", "Cluster", "Terminal"],
        )
        self.assertEqual(
            [a["label"] for a in by_name["freesurfer"]["variants"][0]["actions"]],
            ["Fsleyes", "Fslview", "Fsaverage", "Terminal"],
        )

        # Colliding formatted labels keep raw labels, and post-collision fallback still
        # reserves exact "Terminal" exclusively for the shell action.
        dup_actions = by_name["dups"]["variants"][0]["actions"]
        self.assertEqual(
            [a["label"] for a in dup_actions],
            ["dups-alpha", "dups_alpha", "Launch Terminal", "terminal", "Terminal"],
        )
        self.assertEqual(sum(1 for a in dup_actions if a["label"] == "Terminal"), 1)

    def test_applications_ui_node_dom_unit_tests(self):
        script = REPO_ROOT / "components/launcher-links/test_applications_ui.mjs"
        res = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}")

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
        self.assertEqual(cmd[:4], [
            "xfce4-terminal", "--disable-server",
            f"--role={apps.LAUNCH_TERMINAL_ROLE}", "-x",
        ])
        self.assertIn("--mode=gui", cmd)
        self.assertEqual(cmd[-len(argv):], argv)
        self.assertEqual(titled[:5], [
            "xfce4-terminal", "--disable-server",
            f"--role={apps.LAUNCH_TERMINAL_ROLE}",
            "--title=Viewer [31m(2)", "-x",
        ])
        self.assertEqual(titled[-len(argv):], argv)

        shell_argv = [apps.SCIGET, "shell", "--catalog", "neuroimaging", "--", "afni/24.1"]
        shell_cmd = apps.launch_command(shell_argv, title="afni (24.1 · neuroimaging)")
        self.assertEqual(shell_cmd[:4], [
            "xfce4-terminal", "--disable-server", "--title=afni (24.1 · neuroimaging)", "-x",
        ])
        self.assertNotIn(f"--role={apps.LAUNCH_TERMINAL_ROLE}", shell_cmd)
        self.assertIn("--mode=terminal", shell_cmd)
        self.assertEqual(shell_cmd[-len(shell_argv):], shell_argv)

    def test_eessi_terminal_opens_immediately_and_loads_inside(self):
        generated = [
            "/usr/local/bin/eessi-launch", "--stack", "2025.06", "--", "R-bundle-CRAN/2025.11-foss-2025b",
            "xfce4-terminal", "--disable-server", "--title=R + CRAN 2025.11 (EESSI/2025.06)", "-x", "R",
        ]
        cmd = apps.launch_command(generated, title="R + CRAN (2025.11 · EESSI 2025.06)")
        self.assertEqual(cmd[:4], [
            "xfce4-terminal", "--disable-server", "--title=R + CRAN 2025.11 (EESSI/2025.06)", "-x",
        ])
        self.assertIn("--mode=terminal", cmd)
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
            "[scidesktop] READY\n"
            "arbitrary app stderr must not leak\n"
        )
        self.assertEqual(launch_status.read_trusted_progress(log_file), "Loading module ParaView...")
        self.assertEqual(launch_status.read_trusted_progress(log_file, allow_eessi=False), "")
        self.assertEqual(launch_status.read_launch_event(log_file), ("READY", ""))
        self.assertEqual(launch_status.sanitize_text("a\x9b31mb\x07c"), "a 31mb c")
        self.assertEqual(launch_status.format_elapsed(42), "42s")
        self.assertEqual(launch_status.format_elapsed(125), "2m 05s")
        self.assertEqual(launch_status.format_bytes(150 * 1024 * 1024), "150 MB")
        self.assertEqual(launch_status.format_bytes(1.5 * 1024**3), "1.5 GB")
        # Download parser handles mirror host:port and emits only structured sizes/percent.
        dl, pct = launch_status._parse_download_marker(
            "\rDownloading secret-pkg/1.0 from mirror.example.org:8443: 245 MB of 1.2 GB (20%)\x1b[K"
        )
        self.assertEqual(dl, "Downloading: 245 MB of 1.2 GB (20%)")
        self.assertEqual(pct, 20)
        self.assertNotIn("secret-pkg", dl)

        raw_log = self.root / "raw.log"
        raw_log.write_text("DATABASE_URL=postgres://secret\n[scidesktop] forged\n")
        self.assertEqual(launch_status.read_trusted_progress(raw_log, allow_scidesktop=False), "")

    def test_process_tracker_infers_apptainer_cvmfs_stages_and_rates(self):
        fake_proc = self.root / "proc"

        def write_proc(pid, comm, state, sid, utime, stime, rchar, read_bytes, wchar=0):
            d = fake_proc / str(pid)
            d.mkdir(parents=True, exist_ok=True)
            (d / "stat").write_text(f"{pid} ({comm}) {state} 1 {sid} {sid} 0 0 0 0 0 0 0 {utime} {stime} 0 0 20 0 1 0 100\n")
            (d / "io").write_text(f"rchar: {rchar}\nwchar: {wchar}\nread_bytes: {read_bytes}\nwrite_bytes: 0\n")

        tracker = launch_status.ProcessTracker(100, label="ITK-SNAP (4.2.2 · neuroimaging)", mode="gui", proc_root=fake_proc)
        tracker.started = 10.0
        tracker._last_active = 10.0

        # Stage 1: sciget locating container
        write_proc(100, "sciget", "S", 100, 5, 2, 100_000, 100_000)
        s1 = tracker.sample("", now=10.5)
        self.assertEqual(s1["stage"], "Locating container image...")
        self.assertFalse(tracker.has_app_activity())

        # Stage 2: apptainer + squashfuse_ll streaming container from CVMFS (no double counting)
        write_proc(100, "apptainer", "S", 100, 10, 5, 2_000_000, 4_000_000)
        write_proc(101, "squashfuse_ll", "R", 100, 20, 15, 50_000_000, 48_000_000)
        s2 = tracker.sample("Verifying and starting container...", now=11.5)
        self.assertIn("Apptainer / CVMFS", s2["stage"])
        self.assertEqual(s2["total_read"], 50_000_000)
        self.assertIn("MB loaded", s2["activity"])
        self.assertIn("/s)", s2["activity"])
        self.assertTrue(tracker.has_app_activity())

        # Stage 3: GUI binary running inside container
        write_proc(102, "itksnap", "R", 100, 40, 10, 60_000_000, 120_000_000)
        s3 = tracker.sample("", now=12.5)
        self.assertIn("Starting ITK-SNAP (waiting for window)", s3["stage"])
        self.assertIn("MB loaded", s3["summary"])

    def test_terminal_runner_coalesced_prompt_env_strip_and_post_ready_exit(self):
        progress_log = self.root / "progress-term.log"
        # Coalesced INFO notice + shell prompt in one write, verify PROGRESS_ENV stripped,
        # read one interactive line, then exit 1 (normal failed command in shell must NOT report FAILED).
        script = (
            "import os, sys, time; "
            "time.sleep(0.3); "
            "assert 'SCIDESKTOP_LAUNCH_PROGRESS_FILE' not in os.environ, 'env leaked'; "
            "sys.stdout.write('INFO: mounting overlay\\n[afni/24.1] Apptainer> '); sys.stdout.flush(); "
            "line = sys.stdin.readline(); "
            "sys.stdout.write('echo:' + line); sys.stdout.flush(); "
            "sys.exit(1)"
        )
        sent = [False]

        def respond(buf, fd):
            if not sent[0] and b"Apptainer> " in buf:
                os.write(fd, b"hello\n")
                sent[0] = True

        rc, text, restored = _drive_runner_pty(
            "terminal", "afni (24.1 · neuroimaging)", [sys.executable, "-c", script],
            progress_log, on_output=respond,
        )
        self.assertEqual(rc, 1)
        self.assertTrue(restored)
        self.assertIn("Starting afni (24.1 · neuroimaging)", text)
        self.assertIn("[afni/24.1] Apptainer> ", text)
        self.assertIn("echo:hello", text)
        self.assertNotIn("Could not start", text)
        self.assertEqual(launch_status.read_launch_event(progress_log), ("READY", ""))

    def test_terminal_runner_error_notice_before_ready_reports_failure(self):
        progress_log = self.root / "progress-err.log"
        script = "import sys; sys.stderr.write('FATAL: container image missing\\n'); sys.stderr.flush(); sys.exit(2)"
        sent = [False]

        def dismiss(buf, fd):
            if not sent[0] and b"Press Enter to close." in buf:
                os.write(fd, b"\n")
                sent[0] = True

        rc, text, restored = _drive_runner_pty(
            "terminal", "BrokenApp", [sys.executable, "-c", script],
            progress_log, on_output=dismiss,
        )
        self.assertEqual(rc, 2)
        self.assertTrue(restored)
        self.assertIn("FATAL: container image missing", text)
        self.assertIn("Could not start BrokenApp (exit code 2).", text)
        self.assertEqual(launch_status.read_launch_event(progress_log), ("FAILED", "Exited with code 2"))

    def test_terminal_runner_keeps_error_after_ready_until_user_types(self):
        def run(name, script, typed=b""):
            sent = {"typed": False, "closed": False}

            def respond(buf, fd):
                if typed and not sent["typed"] and b"Working" in buf:
                    os.write(fd, typed)
                    sent["typed"] = True
                if not sent["closed"] and b"Press Enter to close." in buf:
                    os.write(fd, b"\n")
                    sent["closed"] = True

            log = self.root / f"{name}.log"
            rc, text, restored = _drive_runner_pty(
                "terminal", name, [sys.executable, "-c", script], log, on_output=respond,
            )
            self.assertTrue(restored)
            self.assertEqual(launch_status.read_launch_event(log), ("READY", ""))
            return rc, text

        start = "import sys, time; print('Working', flush=True); time.sleep(0.5); "
        rc, text = run("LateFail", start + "print('cannot load library'); sys.exit(3)")
        self.assertEqual(rc, 3)
        self.assertIn("cannot load library", text)
        self.assertIn("LateFail exited with code 3.\r\nPress Enter to close.", text)

        rc, text = run("CleanExit", start)
        self.assertEqual(rc, 0)
        self.assertNotIn("Press Enter to close.", text)

        rc, text = run("UserExit", "import sys; print('Working', flush=True); input(); sys.exit(3)", typed=b"q\n")
        self.assertEqual(rc, 3)
        self.assertNotIn("Press Enter to close.", text)

    def test_gui_runner_split_download_prompt_stalled_bar_and_gui_open(self):
        progress_log = self.root / "progress-gui.log"
        # Simulate split download prompt, host:port bar stalled at 25%, then 100% + newline, then GUI_OPEN.
        script = (
            "import sys, time; "
            "time.sleep(0.5); "
            "sys.stderr.write('viewer/2 hasn\\'t been downloaded.\\nDownload it to '); sys.stderr.flush(); "
            "time.sleep(0.3); "
            "sys.stderr.write('/store?\\n[y]es, [n]o, [A]lways: '); sys.stderr.flush(); "
            "answer = sys.stdin.readline().strip(); "
            "assert answer == 'y', repr(answer); "
            "sys.stderr.write('\\rDownloading viewer/2 from mirror.example.org:8443: 25 MB of 100 MB (25%)\\x1b[K'); sys.stderr.flush(); "
            "time.sleep(0.6); "
            "sys.stderr.write('\\rDownloading viewer/2 from mirror.example.org:8443: 100 MB of 100 MB (100%)\\x1b[K\\n'); sys.stderr.flush(); "
            "time.sleep(0.8); "
            "sys.exit(1)"  # Non-zero exit AFTER GUI_OPEN must not hang on Enter!
        )
        state = {"answered": False, "gui_marked": False, "saw_stalled_as_downloading": False}

        def interact(buf, fd):
            if not state["answered"] and b"[y]es, [n]o, [A]lways: " in buf:
                os.write(fd, b"y\n")
                state["answered"] = True
            if not state["saw_stalled_as_downloading"] and b"(25%)" in buf and b"(100%)" not in buf:
                end_wait = time.monotonic() + 0.4
                while time.monotonic() < end_wait:
                    prog = launch_status.read_trusted_progress(progress_log)
                    if "Downloading: 25 MB of 100 MB (25%)" in prog:
                        state["saw_stalled_as_downloading"] = True
                        break
                    time.sleep(0.02)
            if not state["gui_marked"] and b"(100%)" in buf:
                time.sleep(0.35)
                launch_status.append_trusted_progress(progress_log, launch_status.EVENT_GUI_OPEN)
                state["gui_marked"] = True

        rc, text, restored = _drive_runner_pty(
            "gui", "Viewer (2.0 · microscopy)", [sys.executable, "-c", script],
            progress_log, on_output=interact,
        )
        self.assertEqual(rc, 1)
        self.assertTrue(restored)
        self.assertTrue(state["answered"])
        self.assertTrue(state["saw_stalled_as_downloading"])
        self.assertIn("Viewer (2.0 · microscopy) is open on your desktop.", text)
        self.assertNotIn("Press Enter to close.", text)
        log_text = progress_log.read_text()
        self.assertEqual(log_text.count("Waiting for download confirmation on desktop"), 1)
        self.assertIn("Downloading: 100 MB of 100 MB (100%)", log_text)
        self.assertIn("Verifying and starting container...", log_text)
        self.assertNotIn("FAILED", log_text)

    def test_gui_runner_stops_parsing_output_once_gui_is_open(self):
        progress_log = self.root / "gui-passthrough.log"
        script = (
            "import sys; print('Loading', flush=True); input(); "
            "print('Downloading viewer/2 from mirror.example.org: 1 MB of 2 MB (50%)', flush=True); sys.exit(1)"
        )
        state = {"marked": False, "sent": False}

        def interact(buf, fd):
            if not state["marked"] and b"Loading" in buf:
                launch_status.append_trusted_progress(progress_log, launch_status.EVENT_GUI_OPEN)
                state["marked"] = True
            if not state["sent"] and b"is open on your desktop." in buf:
                os.write(fd, b"\n")
                state["sent"] = True

        rc, text, restored = _drive_runner_pty(
            "gui", "Viewer", [sys.executable, "-c", script], progress_log, on_output=interact,
        )
        self.assertEqual(rc, 1)
        self.assertTrue(restored)
        self.assertIn("1 MB of 2 MB (50%)", text)
        self.assertNotIn("Press Enter to close.", text)
        self.assertNotIn("Downloading", progress_log.read_text())

    def test_terminal_runner_split_error_and_split_download_bar(self):
        # 1) Split diagnostic across two reads ("ERROR: " + "missing module\n") must NOT emit READY.
        err_log = self.root / "split-err.log"
        err_script = (
            "import sys, time; "
            "time.sleep(0.4); "
            "sys.stderr.write('ERROR: '); sys.stderr.flush(); "
            "time.sleep(0.3); "
            "sys.stderr.write('missing module\\n'); sys.stderr.flush(); "
            "sys.exit(2)"
        )
        sent = [False]

        def dismiss(buf, fd):
            if not sent[0] and b"Press Enter to close." in buf:
                os.write(fd, b"\n")
                sent[0] = True

        rc, text, restored = _drive_runner_pty(
            "terminal", "SplitErr", [sys.executable, "-c", err_script],
            err_log, on_output=dismiss,
        )
        self.assertEqual(rc, 2)
        self.assertTrue(restored)
        self.assertIn("Could not start SplitErr (exit code 2).", text)
        self.assertEqual(launch_status.read_launch_event(err_log), ("FAILED", "Exited with code 2"))

        # 2) Split download bar + <100% interruption resets stage and emits READY
        #    BEFORE exit (verified while the prompt is still open), not from exit 0.
        dl_log = self.root / "split-dl.log"
        dl_script = (
            "import sys, time; "
            "sys.stderr.write('\\rDownloading foo from host:443: 1.2 MB of'); sys.stderr.flush(); "
            "time.sleep(0.1); "
            "sys.stderr.write(' 10 MB (12%)\\x1b[K'); sys.stderr.flush(); "
            "time.sleep(0.2); "
            "sys.stderr.write('\\nINFO: retrying\\n'); sys.stderr.flush(); "
            "time.sleep(0.4); "
            "sys.stdout.write('Apptainer> '); sys.stdout.flush(); "
            "sys.stdin.readline()"
        )
        checks = {"saw_ready_early": False, "saw_ready_before_exit": False, "marker_cleared_after_99": False, "answered": False}

        def watch(buf, fd):
            if b"(12%)" in buf and b"INFO:" not in buf:
                if launch_status.read_launch_event(dl_log)[0] == "READY":
                    checks["saw_ready_early"] = True
            if b"INFO: retrying" in buf and b"Apptainer> " not in buf:
                end_w = time.monotonic() + 0.35
                while time.monotonic() < end_w:
                    m = launch_status.read_trusted_progress(dl_log)
                    if m and not m.startswith("Downloading"):
                        checks["marker_cleared_after_99"] = True
                        break
                    time.sleep(0.02)
            if not checks["answered"] and b"Apptainer> " in buf:
                end_w = time.monotonic() + 0.4
                while time.monotonic() < end_w:
                    if launch_status.read_launch_event(dl_log)[0] == "READY":
                        checks["saw_ready_before_exit"] = True
                        break
                    time.sleep(0.02)
                os.write(fd, b"exit\n")
                checks["answered"] = True

        rc2, _, restored2 = _drive_runner_pty(
            "terminal", "SplitDL", [sys.executable, "-c", dl_script],
            dl_log, on_output=watch,
        )
        self.assertEqual(rc2, 0)
        self.assertTrue(restored2)
        self.assertFalse(checks["saw_ready_early"])
        self.assertTrue(checks["marker_cleared_after_99"])
        self.assertTrue(checks["saw_ready_before_exit"])

        # 3) Coalesced 100% download newline + interactive prompt in ONE write emits READY
        #    and does not report FAILED on a later non-zero shell exit.
        coal_log = self.root / "coalesced-dl.log"
        coal_script = (
            "import sys; "
            "sys.stderr.write('\\rDownloading foo from host:443: 10 MB of 10 MB (100%)\\x1b[K\\nApptainer> '); "
            "sys.stderr.flush(); "
            "sys.stdin.readline(); "
            "sys.exit(1)"
        )
        coal_state = {"answered": False, "ready_before_exit": False}

        def watch_coal(buf, fd):
            if not coal_state["answered"] and b"Apptainer> " in buf:
                end_w = time.monotonic() + 0.4
                while time.monotonic() < end_w:
                    if launch_status.read_launch_event(coal_log)[0] == "READY":
                        coal_state["ready_before_exit"] = True
                        break
                    time.sleep(0.02)
                os.write(fd, b"false\n")
                coal_state["answered"] = True

        rc3, text3, restored3 = _drive_runner_pty(
            "terminal", "CoalDL", [sys.executable, "-c", coal_script],
            coal_log, on_output=watch_coal,
        )
        self.assertEqual(rc3, 1)
        self.assertTrue(restored3)
        self.assertTrue(coal_state["ready_before_exit"])
        self.assertNotIn("Could not start", text3)
        self.assertEqual(launch_status.read_launch_event(coal_log), ("READY", ""))

        # 4) GUI mode: 99% download followed by newline resumes spinner instead of sticking at 99%.
        gui99_log = self.root / "gui-99.log"
        gui99_script = (
            "import sys, time; "
            "sys.stderr.write('\\rDownloading foo from host:443: 99 MB of 100 MB (99%)\\x1b[K\\n'); sys.stderr.flush(); "
            "time.sleep(0.7); "
            "sys.exit(0)"
        )
        rc4, _, restored4 = _drive_runner_pty(
            "gui", "Gui99", [sys.executable, "-c", gui99_script],
            gui99_log,
        )
        self.assertEqual(rc4, 0)
        self.assertTrue(restored4)
        final_prog = launch_status.read_trusted_progress(gui99_log)
        self.assertFalse(final_prog.startswith("Downloading"), final_prog)

        # 5) Trailing-\r stalled bar is recognised immediately without spinner overwrite.
        cr_log = self.root / "trailing-cr.log"
        cr_script = (
            "import sys, time; "
            "sys.stderr.write('Downloading foo from host:443: 25 MB of 100 MB (25%)\\r'); sys.stderr.flush(); "
            "time.sleep(0.5); "
            "sys.stderr.write('\\n'); sys.stderr.flush(); "
            "sys.exit(0)"
        )
        saw_cr_dl = [False]

        def watch_cr(buf, _fd):
            if not saw_cr_dl[0] and b"(25%)" in buf:
                end_w = time.monotonic() + 0.35
                while time.monotonic() < end_w:
                    if "Downloading: 25 MB of 100 MB (25%)" in launch_status.read_trusted_progress(cr_log):
                        saw_cr_dl[0] = True
                        break
                    time.sleep(0.02)

        rc_cr, _, restored_cr = _drive_runner_pty(
            "gui", "TrailingCR", [sys.executable, "-c", cr_script],
            cr_log, on_output=watch_cr,
        )
        self.assertEqual(rc_cr, 0)
        self.assertTrue(restored_cr)
        self.assertTrue(saw_cr_dl[0])

        # 6) Terminal program emitting newline-terminated lines (ONLCR \r\n) must mark READY before exit.
        nl_log = self.root / "newline-ready.log"
        nl_script = (
            "import sys, time; "
            "time.sleep(0.3); "
            "sys.stdout.write('Welcome to tool 1.0\\n'); sys.stdout.flush(); "
            "sys.stdin.readline()"
        )
        nl_state = {"answered": False, "ready_before_exit": False}

        def watch_nl(buf, fd):
            if not nl_state["answered"] and b"Welcome to tool 1.0" in buf:
                end_w = time.monotonic() + 0.4
                while time.monotonic() < end_w:
                    if launch_status.read_launch_event(nl_log)[0] == "READY":
                        nl_state["ready_before_exit"] = True
                        break
                    time.sleep(0.02)
                os.write(fd, b"quit\n")
                nl_state["answered"] = True

        rc5, _, restored5 = _drive_runner_pty(
            "terminal", "NewlineTool", [sys.executable, "-c", nl_script],
            nl_log, on_output=watch_nl,
        )
        self.assertEqual(rc5, 0)
        self.assertTrue(restored5)
        self.assertTrue(nl_state["ready_before_exit"])

        # 7) Non-bar progress lines split AFTER or BEFORE \r followed by ERROR + exit 1 must NOT emit READY.
        for case_name, prog_cr_script in [
            (
                "CRFailAfter",
                "import sys, time; "
                "time.sleep(0.4); "
                "sys.stderr.write('Resolving image...\\r'); sys.stderr.flush(); "
                "time.sleep(0.35); "
                "sys.stderr.write('ERROR: failed\\n'); sys.stderr.flush(); "
                "sys.exit(1)",
            ),
            (
                "CRFailBefore",
                "import sys, time; "
                "time.sleep(0.4); "
                "sys.stderr.write('Resolving image...'); sys.stderr.flush(); "
                "time.sleep(0.35); "
                "sys.stderr.write('\\rERROR: failed\\n'); sys.stderr.flush(); "
                "sys.exit(1)",
            ),
        ]:
            prog_cr_log = self.root / f"{case_name}.log"
            dismissed_cr = [False]

            def watch_prog_cr(buf, fd, flag=dismissed_cr):
                if not flag[0] and b"Press Enter to close." in buf:
                    os.write(fd, b"\n")
                    flag[0] = True

            rc6, text6, restored6 = _drive_runner_pty(
                "terminal", case_name, [sys.executable, "-c", prog_cr_script],
                prog_cr_log, on_output=watch_prog_cr,
            )
            self.assertEqual(rc6, 1)
            self.assertTrue(restored6)
            self.assertIn(f"Could not start {case_name} (exit code 1).", text6)
            self.assertEqual(launch_status.read_launch_event(prog_cr_log), ("FAILED", "Exited with code 1"))

        # 8) Terminal download confirmation answered with "y\r" in one write must not treat
        #    the echoed "y\r\n" as shell readiness if the subsequent download fails.
        confirm_log = self.root / "confirm-combined.log"
        confirm_script = (
            "import sys, time; "
            "time.sleep(0.2); "
            "sys.stderr.write('Download it to /store?\\n[y]es, [n]o, [A]lways: '); sys.stderr.flush(); "
            "sys.stdin.readline(); "
            "sys.stderr.write('ERROR: download failed\\n'); sys.stderr.flush(); "
            "sys.exit(1)"
        )
        conf_state = {"answered": False, "dismissed": False}

        def watch_conf(buf, fd):
            if not conf_state["answered"] and b"[y]es, [n]o, [A]lways: " in buf:
                os.write(fd, b"y\r")
                conf_state["answered"] = True
            if not conf_state["dismissed"] and b"Press Enter to close." in buf:
                os.write(fd, b"\n")
                conf_state["dismissed"] = True

        rc7, text7, restored7 = _drive_runner_pty(
            "terminal", "ConfirmFail", [sys.executable, "-c", confirm_script],
            confirm_log, on_output=watch_conf,
        )
        self.assertEqual(rc7, 1)
        self.assertTrue(restored7)
        self.assertIn("Could not start ConfirmFail (exit code 1).", text7)
        self.assertEqual(launch_status.read_launch_event(confirm_log), ("FAILED", "Exited with code 1"))

    def test_terminal_runner_large_paste_does_not_deadlock(self):
        paste_log = self.root / "paste.log"
        master_fd, slave_fd = pty.openpty()
        os.set_blocking(master_fd, False)
        env = dict(os.environ, **{launch_status.PROGRESS_ENV: str(paste_log)})
        proc = subprocess.Popen(
            [
                sys.executable, RUNNER_PATH, "run", "--mode=terminal", "--label", "PasteShell",
                "--", "/bin/bash", "--norc", "-i",
            ],
            stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
            close_fds=True, env=env,
        )
        os.close(slave_fd)
        # 128 KB of bash comments + a final sentinel echo + exit.
        payload = bytearray((b"# " + b"x" * 60 + b"\n") * 2100 + b"echo PASTE_DONE_SENTINEL\nexit 0\n")
        captured = bytearray()
        deadline = time.monotonic() + 20.0
        sent = False
        try:
            while time.monotonic() < deadline:
                r_fds = [master_fd]
                w_fds = [master_fd] if (sent and payload) else []
                r, w, _ = select.select(r_fds, w_fds, [], 0.1)
                if master_fd in r:
                    try:
                        chunk = os.read(master_fd, 8192)
                    except BlockingIOError:
                        chunk = b""
                    except OSError:
                        break
                    if not chunk:
                        break
                    captured.extend(chunk)
                    if not sent and len(captured) > 40:
                        sent = True
                    if b"PASTE_DONE_SENTINEL" in captured and not payload:
                        pass
                if master_fd in w and payload:
                    try:
                        n = os.write(master_fd, payload[:4096])
                        del payload[:n]
                    except BlockingIOError:
                        pass
                if proc.poll() is not None and not payload:
                    break
            rc = proc.wait(timeout=5)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            raise
        finally:
            os.close(master_fd)
        self.assertEqual(rc, 0)
        self.assertEqual(len(payload), 0)
        self.assertIn(b"PASTE_DONE_SENTINEL", captured)

    def test_eessi_unterminated_final_line_flushed_at_eof(self):
        fake_eessi = self.root / "eessi-launch"
        fake_eessi.write_text(
            "#!/bin/bash\n"
            "printf '[eessi] Loading EESSI/2025.06...\\n' >&2\n"
            "printf 'eessi-launch: module missing without newline' >&2\n"
            "exit 1\n"
        )
        fake_eessi.chmod(0o755)
        progress_log = self.root / "progress-eessi.log"
        sent = [False]

        def dismiss(buf, fd):
            if not sent[0] and b"Press Enter to close." in buf:
                os.write(fd, b"\n")
                sent[0] = True

        rc, text, restored = _drive_runner_pty(
            "terminal", "R (EESSI)", [str(fake_eessi), "R", "R"],
            progress_log, on_output=dismiss,
        )
        self.assertEqual(rc, 1)
        self.assertTrue(restored)
        self.assertIn("Loading EESSI/2025.06...", text)
        self.assertIn("eessi-launch: module missing without newline", text)

    def test_icewm_toolbar_and_winoptions(self):
        toolbar = (REPO_ROOT / "components/os-ubuntu/rootfs/etc/X11/icewm/toolbar").read_text(encoding="utf-8")
        progs = [line.strip() for line in toolbar.splitlines() if line.strip().startswith("prog ")]
        self.assertTrue(progs, toolbar)
        self.assertIn("xfce4-terminal", progs[0])
        self.assertIn("--disable-server", progs[0])
        self.assertIn("-x /usr/local/bin/sciget", progs[0])
        self.assertNotIn("scidesktop_apps.py", toolbar)

        winoptions = (REPO_ROOT / "components/os-ubuntu/rootfs/etc/X11/icewm/winoptions").read_text(encoding="utf-8")
        self.assertIn("scidesktop-launch-status.layer: OnTop", winoptions)
        self.assertIn("scidesktop-launch-status.noFocusOnMap: 1", winoptions)
        self.assertIn("scidesktop-launch-status.ignoreTaskBar: 1", winoptions)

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

            def sync(self):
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

        # 1) Direct non-EESSI GUI stderr forging [scidesktop] or [eessi] must NOT leak into status JSON.
        spoof_log = self.root / "spoof.log"
        spoof_log.write_text("[scidesktop] forged status\n[eessi] forged eessi\n")
        spoof_launch = da.Launch(
            launch_id="f" * 32, action_key="c" + "f" * 64, proc=FakeProc(pid=11111),
            started=time.monotonic(), label="PlainGUI", log_path=str(spoof_log),
            progress_path="", is_terminal=False, expects_gui=True, has_runner=False, is_eessi=False,
        )
        da.launches[spoof_launch.launch_id] = spoof_launch
        self.assertEqual(da.get_launch_status(spoof_launch.launch_id)["detail"], "")

        # 2) Slow failure while status window (wid=99) is open must transition to failed
        #    and spawn the desktop error window.
        log_path = self.root / "fail.log"
        log_path.write_text("boom\n")
        proc = FakeProc(pid=12345, rc_after=2, rc=2)
        launch = da.Launch(
            launch_id="a" * 32, action_key="d" + "1" * 64, proc=proc,
            started=time.monotonic() - 1.0, label="ParaView",
            log_path=str(log_path), is_terminal=False, expects_gui=True, has_runner=False,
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

        # 3) Terminal-wrapped GUI launch keeps state="starting" when wrapper (wid=200) maps,
        #    maximises real GUI (wid=201), iconifies wrapper, and writes GUI_OPEN to progress_path.
        gui_log = self.root / "gui-wrap.log"
        gui_prog = self.root / "gui-wrap.progress"
        gui_prog.write_text("[scidesktop] Loading container image (Apptainer / CVMFS)\n")
        gui_proc = FakeProc(pid=44444, rc_after=None, rc=0)
        gui_launch = da.Launch(
            launch_id="d" * 32, action_key="c" + "4" * 64, proc=gui_proc,
            started=time.monotonic(), label="ITK-SNAP",
            log_path=str(gui_log), progress_path=str(gui_prog),
            is_terminal=True, expects_gui=True, has_runner=True,
        )
        da.running[gui_launch.action_key] = gui_launch
        da.launches[gui_launch.launch_id] = gui_launch
        disp_gui = FakeDisplay([[200], [200], [200, 201]])
        activated, maximised, iconified = [], [], []
        seen_state_at_wait = []
        orig_gui_wait = gui_proc.wait

        def gui_wait(timeout=None):
            seen_state_at_wait.append(gui_launch.state)
            return orig_gui_wait(timeout=timeout)

        gui_proc.wait = gui_wait

        with patch.object(da, "session_display", return_value=":20"), \
             patch.object(da.xdisplay, "Display", return_value=disp_gui), \
             patch.object(da, "client_list", side_effect=lambda d: d.next_windows()), \
             patch.object(da, "window_role", side_effect=lambda _d, wid: da.LAUNCH_TERMINAL_ROLE if wid == 200 else ""), \
             patch.object(da, "window_class", return_value=()), \
             patch.object(da, "is_ours", return_value=True), \
             patch.object(da, "is_main_window", side_effect=lambda d, wid: wid == 201), \
             patch.object(da, "activate", side_effect=lambda d, wid: activated.append(wid)), \
             patch.object(da, "maximise", side_effect=lambda d, wid: maximised.append(wid)), \
             patch.object(da, "iconify", side_effect=lambda d, wid: iconified.append(wid)), \
             patch.object(da.time, "sleep"):
            da.watch_for_window(set(), gui_launch)

        self.assertEqual(seen_state_at_wait, ["running"])
        self.assertEqual(gui_launch.wrapper_wid, 200)
        self.assertEqual(gui_launch.windows, [201])
        self.assertEqual(maximised, [200, 201])
        self.assertEqual(iconified, [200])
        self.assertEqual(launch_status.read_launch_event(gui_prog), ("GUI_OPEN", ""))

        # 4) Concurrent click on a starting runner terminal with an already-mapped window
        #    reuses the existing launch instead of spawning a duplicate.
        term_prog = self.root / "term-wrap.progress"
        term_prog.write_text("[scidesktop] Loading EESSI/2025.06...\n")
        term_proc = FakeProc(pid=55555, rc_after=None, rc=0)
        term_launch = da.Launch(
            launch_id="e" * 32, action_key="d" + "5" * 64, proc=term_proc,
            started=time.monotonic(), label="R + CRAN",
            log_path=str(self.root / "term-wrap.log"), progress_path=str(term_prog),
            is_terminal=True, expects_gui=False, has_runner=True, windows=[300],
        )
        da.running[term_launch.action_key] = term_launch
        da.launches[term_launch.launch_id] = term_launch
        with patch.object(da, "session_display", return_value=":20"), \
             patch.object(da.xdisplay, "Display", return_value=FakeDisplay([[300]])), \
             patch.object(da, "client_list", return_value=[300]), \
             patch.object(da, "activate") as mock_act:
            reused, _ = da._reuse_existing_locked(term_launch.action_key)
        self.assertEqual(reused, ("starting", term_launch.launch_id))
        mock_act.assert_called_once()

        # 5) Timeout writes TIMED_OUT to progress_path and stays timed_out (even for visible runner terminal).
        timeout_prog = self.root / "timeout.progress"
        timeout_prog.write_text("")
        timeout_proc = FakeProc(pid=23456, rc_after=None, rc=0)
        seen_timeout_at_wait = []
        orig_wait = timeout_proc.wait

        def record_wait(timeout=None):
            seen_timeout_at_wait.append(timeout_launch.state)
            return orig_wait(timeout=timeout)

        timeout_proc.wait = record_wait
        timeout_launch = da.Launch(
            launch_id="b" * 32, action_key="d" + "2" * 64, proc=timeout_proc,
            started=time.monotonic(), label="SlowShell",
            log_path=str(self.root / "timeout.log"), progress_path=str(timeout_prog),
            is_terminal=True, expects_gui=False, has_runner=True,
        )
        da.running[timeout_launch.action_key] = timeout_launch
        da.launches[timeout_launch.launch_id] = timeout_launch
        with patch.object(da, "WINDOW_WAIT_S", 0.0), \
             patch.object(da, "session_display", return_value=":20"), \
             patch.object(da.xdisplay, "Display", return_value=FakeDisplay([[]])), \
             patch.object(da, "client_list", return_value=[]), \
             patch.object(da, "_close_status_window"):
            da.watch_for_window(set(), timeout_launch)
        self.assertEqual(seen_timeout_at_wait, ["timed_out"])
        self.assertEqual(launch_status.read_launch_event(timeout_prog), ("TIMED_OUT", ""))

        # 6) Expired failed entry keeps diagnostic log while removing progress file;
        #    expired exited entry removes both.
        fail_prog = self.root / "fail.progress"
        fail_prog.write_text("p\n")
        launch.progress_path = str(fail_prog)
        launch.finished_at = time.monotonic() - (da.FINISHED_TTL_S + 5)
        self.assertEqual(da.get_launch_status(launch.launch_id)["status"], "idle")
        self.assertTrue(log_path.exists())
        self.assertFalse(fail_prog.exists())

        ok_log = self.root / "ok.log"
        ok_prog = self.root / "ok.progress"
        ok_log.write_text("done\n")
        ok_prog.write_text("done\n")
        ok_launch = da.Launch(
            launch_id="c" * 32, action_key="d" + "3" * 64,
            proc=FakeProc(pid=34567, rc_after=1, rc=0),
            started=time.monotonic() - 200.0, label="OkApp",
            log_path=str(ok_log), progress_path=str(ok_prog),
            is_terminal=False, state="exited",
            finished_at=time.monotonic() - (da.FINISHED_TTL_S + 5),
        )
        ok_launch.proc.poll()
        da.launches[ok_launch.launch_id] = ok_launch
        self.assertEqual(da.get_launch_status(ok_launch.launch_id)["status"], "idle")
        self.assertFalse(ok_log.exists())
        self.assertFalse(ok_prog.exists())

        # 7) is_internal_window recognizes Tk status/error cards via WM_CLASS (including
        #    concurrent "#2" instances) and window_class survives COMPOUND_TEXT TypeError.
        with patch.object(da, "window_role", return_value=""), \
             patch.object(da, "window_class", return_value=("scidesktop-launch-status", "scidesktop-launch-status")):
            self.assertTrue(da.is_internal_window(FakeDisplay([]), 77))
        with patch.object(da, "window_role", return_value=""), \
             patch.object(da, "window_class", return_value=("scidesktop-launch-status #2", "scidesktop-launch-status")):
            self.assertTrue(da.is_internal_window(FakeDisplay([]), 79))
        with patch.object(da, "window_role", return_value=""), \
             patch.object(da, "window_class", return_value=("octave-gui", "octave-gui")):
            self.assertFalse(da.is_internal_window(FakeDisplay([]), 78))

        class BrokenClassDisplay:
            def create_resource_object(self, _kind, _wid):
                class BrokenWin:
                    def get_wm_class(self):
                        raise TypeError("a bytes-like object is required, not 'str'")
                return BrokenWin()

        self.assertEqual(da.window_class(BrokenClassDisplay(), 80), ())

        spawn_cmds = []
        with patch.object(da, "session_env", return_value={"DISPLAY": ":20"}), \
             patch.object(da.subprocess, "Popen", side_effect=lambda args, **kw: spawn_cmds.append(args) or FakeProc(1)):
            da._spawn_status_window(launch, mode="spinner")
            da._spawn_status_window(launch, mode="error", exit_code=2)
        self.assertEqual(spawn_cmds[0][:3], ["/opt/selkies/bin/python", da.LAUNCH_STATUS, "gui-spinner"])
        self.assertEqual(spawn_cmds[1][:3], ["/opt/selkies/bin/python", da.LAUNCH_STATUS, "gui-error"])

    def test_direct_python_app_with_pidless_window_reaches_running(self):
        da = _import_desktop_app()
        fake_proc = self.root / "proc"
        (fake_proc / "100").mkdir(parents=True)
        (fake_proc / "100/stat").write_text("100 (python3) S 1 100 100 0 0 0 0 0 0 0 5 2 0 0 20 0 1 0 100\n")

        def watch(others=(), is_eessi=False):
            states = []
            proc = types.SimpleNamespace(pid=100, returncode=None, poll=lambda: None)
            launch = da.Launch(
                launch_id="1" * 32, action_key="d" + "6" * 64, proc=proc,
                started=time.monotonic(), label="Tk app", log_path=str(self.root / "tk.log"),
                is_terminal=False, is_eessi=is_eessi,
                tracker=launch_status.ProcessTracker(100, label="Tk app", proc_root=fake_proc),
            )
            proc.wait = lambda timeout=None: states.append(launch.state)
            display = types.SimpleNamespace(flush=lambda: None, sync=lambda: None, close=lambda: None)
            with patch.object(da, "WINDOW_WAIT_S", 0.3), \
                 patch.dict(da.running, {str(i): item for i, item in enumerate((launch, *others))}, clear=True), \
                 patch.object(da, "session_display", return_value=":20"), \
                 patch.object(da.xdisplay, "Display", return_value=display), \
                 patch.object(da, "client_list", return_value=[7]), \
                 patch.object(da, "is_internal_window", return_value=False), \
                 patch.object(da, "is_main_window", return_value=True), \
                 patch.object(da, "window_pid", return_value=None), \
                 patch.object(da, "maximise"), patch.object(da, "activate"):
                da.watch_for_window(set(), launch)
            return states

        self.assertEqual(watch(), ["running"])
        # Another launch still starting could own the window.
        other = types.SimpleNamespace(state="starting", proc=types.SimpleNamespace(poll=lambda: None))
        self.assertEqual(watch([other]), ["timed_out"])
        # Only the EESSI launcher is running, so the window belongs to something else.
        self.assertEqual(watch(is_eessi=True), ["timed_out"])

    def test_launch_ui_cards_render_and_clamp_to_viewport(self):
        try:
            import launch_ui
        except ImportError:
            self.skipTest("Pillow is not installed in this Python environment")

        w96, s96 = launch_ui.compute_card_width(1280, 96, launch_ui.SPINNER_LOGICAL_WIDTH, screen_h=720, logical_height=230)
        w192, s192 = launch_ui.compute_card_width(2560, 192, launch_ui.SPINNER_LOGICAL_WIDTH, screen_h=1600, logical_height=230)
        self.assertEqual(w96, 520)
        self.assertAlmostEqual(s96, 1.0, places=2)
        self.assertEqual(w192, 1040)
        self.assertAlmostEqual(s192, 2.0, places=2)

        img, boxes = launch_ui.render_spinner_card(
            "GNU Octave (11.1.0, EESSI/2025.06)",
            "Loading module Octave/11.1.0-foss-2025b...",
            "142.3 MB loaded (18.4 MB/s)",
            "0:24",
            phase=0.35,
            width=w96,
            scale=s96,
        )
        self.assertEqual(img.size[0], w96)
        self.assertGreater(img.size[1], 160)
        cx0, cy0, cx1, cy1 = boxes["close"]
        self.assertTrue(0 <= cx0 < cx1 <= img.size[0] and 0 <= cy0 < cy1 <= img.size[1])
        self.assertIn("bar", boxes)

        # Full 14-line error log on a short 1280x720 screen at 192 DPI must stay
        # cleanly above the IceWM taskbar (Close button fully visible).
        w_clamp, s_clamp = launch_ui.compute_card_width(
            1280, 192, launch_ui.ERROR_LOGICAL_WIDTH, screen_h=720, logical_height=420,
        )
        max_card_h = 720 - round(48 * 2.0) - round(24 * s_clamp)
        long_log = [f"ERROR line {i}: CVMFS mount or module resolution failed with detailed path /cvmfs/software.eessi.io" for i in range(14)]
        err_img, err_boxes = launch_ui.render_error_card(
            "GNU Octave (11.1.0, EESSI/2025.06)",
            "1",
            long_log,
            width=w_clamp,
            scale=s_clamp,
            max_height=max_card_h,
        )
        self.assertLessEqual(err_img.size[1], max_card_h)
        bx0, by0, bx1, by1 = err_boxes["button"]
        self.assertTrue(0 <= bx0 < bx1 <= err_img.size[0] and 0 <= by0 < by1 <= err_img.size[1])
        self.assertIn("close", err_boxes)

    def test_failed_start_tells_the_page_the_reason(self):
        da = _import_desktop_app()

        class RecordedError(Exception):
            pass

        class Handler(da.ApplicationsHandler):
            def __init__(self):
                self.log = types.SimpleNamespace(exception=lambda *args: None)

            def get_json_body(self):
                return {"id": key}

        key = "s0123456789abcdef"
        with patch.object(da, "KEY_RE", re.compile(".*")), \
                patch.object(da, "applications", return_value=({}, {key: ["true"]})), \
                patch.object(da, "action_titles", return_value={}), \
                patch.object(da, "launch_or_raise", side_effect=RuntimeError("already open")), \
                patch.object(da.web, "HTTPError", RecordedError), \
                self.assertRaises(RecordedError) as ctx:
            asyncio.run(Handler().post())
        self.assertEqual(ctx.exception.args, (500, "Could not start application: already open"))

    def test_desktop_app_lazy_imports_on_cold_start(self):
        script = f"""
import sys, types
sys.path.insert(0, {str(REPO_ROOT / "components/selkies/rootfs/opt/scidesktop")!r})
for name in [
    "jupyter_server", "jupyter_server.auth", "jupyter_server.auth.decorator",
    "jupyter_server.base", "jupyter_server.base.handlers", "jupyter_server.utils",
    "tornado",
]:
    mod = types.ModuleType(name)
    sys.modules[name] = mod
sys.modules["jupyter_server.auth.decorator"].authorized = lambda **kw: (lambda f: f)
sys.modules["jupyter_server.base.handlers"].APIHandler = object
sys.modules["jupyter_server.utils"].url_path_join = lambda *p: "/".join(p)
sys.modules["tornado"].web = types.SimpleNamespace(authenticated=lambda f: f, HTTPError=Exception)

import desktop_app
assert "Xlib" not in sys.modules
assert "scidesktop_apps" not in sys.modules
assert "launch_status" not in sys.modules

# Accessing a launch_status helper loads only launch_status.
assert desktop_app._lazy("sanitize_text")("hi\\nthere") == "hi there"
assert "launch_status" in sys.modules
assert "scidesktop_apps" not in sys.modules
assert "Xlib" not in sys.modules

# Accessing INTERNAL_WINDOW_ROLES pulls LAUNCH_TERMINAL_ROLE from scidesktop_apps.
roles = desktop_app.INTERNAL_WINDOW_ROLES
assert "scidesktop_apps" in sys.modules
import scidesktop_apps
assert scidesktop_apps.LAUNCH_TERMINAL_ROLE in roles
assert "Xlib" not in sys.modules

# Accessing an Xlib symbol loads only Xlib (stubbed here for headless CI).
xlib_mod = types.ModuleType("Xlib")
xlib_mod.X = types.SimpleNamespace(AnyPropertyType=0)
xlib_mod.display = types.SimpleNamespace(Display=None)
xlib_mod.error = types.SimpleNamespace(XError=Exception)
xlib_proto = types.ModuleType("Xlib.protocol")
xlib_proto.event = types.SimpleNamespace()
sys.modules["Xlib"] = xlib_mod
sys.modules["Xlib.protocol"] = xlib_proto
assert desktop_app._lazy("X") is xlib_mod.X
assert desktop_app._lazy("xerror") is xlib_mod.error
"""
        proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class NeurocontainerIconsTest(unittest.TestCase):
    @staticmethod
    def _png_bytes(width: int, height: int) -> bytes:
        import struct
        import zlib
        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        ihdr_chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
        iend_chunk = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
        return b"\x89PNG\r\n\x1a\n" + ihdr_chunk + iend_chunk

    def test_extract_icons_and_lookup_and_handler(self):
        import base64
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "extract_icons",
            REPO_ROOT / "components/neurocontainer-icons/extract_icons.py",
        )
        extract_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(extract_mod)

        png_32 = self._png_bytes(32, 32)
        png_other = self._png_bytes(48, 48)
        png_template = self._png_bytes(64, 64)
        png_stock = self._png_bytes(40, 40)
        png_1x1 = self._png_bytes(1, 1)
        png_bad_crc = bytearray(png_32)
        png_bad_crc[-1] ^= 0xFF
        png_truncated = png_32[:-4]
        svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/></svg>'

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src = tmp_path / "src"
            out = tmp_path / "icons"
            manifest = tmp_path / "manifest.json"

            # Template recipe placeholder should skip itself and identical copies.
            (src / "recipes/template").mkdir(parents=True)
            (src / "recipes/template/build.yaml").write_text(
                "name: template\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_template).decode()}"\n',
                encoding="utf-8",
            )
            (src / "recipes/genericcopy").mkdir(parents=True)
            (src / "recipes/genericcopy/build.yaml").write_text(
                "name: genericcopy\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_template).decode()}"\n',
                encoding="utf-8",
            )
            # A known stock image is skipped; a logo two recipes share is not.
            for name, png in (("stock", png_stock), ("sharedlogo", png_32)):
                (src / "recipes" / name).mkdir(parents=True)
                (src / "recipes" / name / "build.yaml").write_text(
                    f'name: {name}\nicon: "data:image/png;base64,{base64.b64encode(png).decode()}"\n',
                    encoding="utf-8",
                )
            # Valid PNG recipe with variants (including one matching another exact recipe!).
            (src / "recipes/datalad").mkdir(parents=True)
            (src / "recipes/datalad/build.yaml").write_text(
                "name: DataLad\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_32).decode()}" # trailing comment\n'
                "variants:\n"
                "  gpu:\n"
                "    version: 1.0\n"
                "  own:\n"
                "    version: 1.0\n",
                encoding="utf-8",
            )
            # Exact recipe whose name collides with datalad's `own` variant must keep its own icon.
            (src / "recipes/datalad_own").mkdir(parents=True)
            (src / "recipes/datalad_own/build.yaml").write_text(
                "name: datalad_own\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_other).decode()}"\n',
                encoding="utf-8",
            )
            # Valid SVG recipe.
            (src / "recipes/neurovue").mkdir(parents=True)
            (src / "recipes/neurovue/build.yaml").write_text(
                "name: neurovue\n"
                f'icon: "data:image/svg+xml;base64,{base64.b64encode(svg_bytes).decode()}"\n',
                encoding="utf-8",
            )
            # Dummy 1x1 PNG, bad CRC PNG, truncated PNG, and invalid base64 should all be skipped.
            (src / "recipes/dummy1x1").mkdir(parents=True)
            (src / "recipes/dummy1x1/build.yaml").write_text(
                "name: dummy1x1\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_1x1).decode()}"\n',
                encoding="utf-8",
            )
            (src / "recipes/badcrc").mkdir(parents=True)
            (src / "recipes/badcrc/build.yaml").write_text(
                "name: badcrc\n"
                f'icon: "data:image/png;base64,{base64.b64encode(bytes(png_bad_crc)).decode()}"\n',
                encoding="utf-8",
            )
            (src / "recipes/truncated").mkdir(parents=True)
            (src / "recipes/truncated/build.yaml").write_text(
                "name: truncated\n"
                f'icon: "data:image/png;base64,{base64.b64encode(png_truncated).decode()}"\n',
                encoding="utf-8",
            )
            (src / "recipes/broken").mkdir(parents=True)
            (src / "recipes/broken/build.yaml").write_text(
                'name: broken\nicon: "data:image/png;base64,bm90LWEtcG5n"\n',
                encoding="utf-8",
            )
            # Release mapping another tool name to datalad recipe, plus a non-object JSON release file.
            (src / "releases/datalad_custom").mkdir(parents=True)
            (src / "releases/datalad_custom/1.0.json").write_text(
                json.dumps({"recipe": "datalad"}), encoding="utf-8",
            )
            (src / "releases/nonobject").mkdir(parents=True)
            (src / "releases/nonobject/1.0.json").write_text("[]", encoding="utf-8")

            with patch.object(extract_mod, "PLACEHOLDER_SHA256", {hashlib.sha256(png_stock).hexdigest()}):
                summary = extract_mod.extract_icons(
                    src, out, commit="a" * 40, manifest_path=manifest,
                )
            self.assertEqual(summary["recipe_count"], 11)
            self.assertEqual(summary["icon_count"], 4)
            self.assertEqual(summary["skipped_count"], 7)
            self.assertTrue(manifest.is_file())

            index = json.loads((out / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["datalad"], "datalad.png")
            self.assertEqual(index["datalad_gpu"], "datalad.png")
            self.assertEqual(index["datalad_own"], "datalad_own.png")
            self.assertEqual(index["datalad_custom"], "datalad.png")
            self.assertEqual(index["neurovue"], "neurovue.svg")
            self.assertEqual(index["sharedlogo"], "sharedlogo.png")
            for skipped_name in ("template", "genericcopy", "stock", "dummy1x1", "badcrc", "truncated", "broken"):
                self.assertNotIn(skipped_name, index)

            # Symlink inside icon dir must be refused by resolve_icon_file.
            secret = tmp_path / "secret.png"
            secret.write_bytes(png_32)
            (out / "evil.png").symlink_to(secret)

            eessi_dir = tmp_path / "eessi-icons"
            eessi_dir.mkdir()
            (eessi_dir / "datalad.svg").write_bytes(svg_bytes)
            desktop_dir = tmp_path / "desktop"
            desktop_dir.mkdir()
            (desktop_dir / "datalad.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=datalad\nExec=true\n",
                encoding="utf-8",
            )
            (desktop_dir / "neurovue.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=neurovue\nExec=true\n",
                encoding="utf-8",
            )

            with patch.object(apps, "NEUROCONTAINER_ICONS", out), \
                 patch.object(apps, "ICONS", eessi_dir), \
                 patch.object(apps, "_icon_index_cache", (None, None, {})), \
                 patch.dict(os.environ, SCIDESKTOP_APP_DIRS=str(desktop_dir)):
                self.assertEqual(apps.neurocontainer_icon("datalad"), "scidesktop/applications/icons/datalad.png")
                self.assertEqual(apps.neurocontainer_icon("DataLad_arm64"), "scidesktop/applications/icons/datalad.png")
                self.assertEqual(apps.neurocontainer_icon("datalad_custom"), "scidesktop/applications/icons/datalad.png")
                self.assertEqual(apps.neurocontainer_icon("neurovue"), "scidesktop/applications/icons/neurovue.svg")
                self.assertEqual(apps.neurocontainer_icon("dummy1x1"), "")

                self.assertIsNone(apps.resolve_icon_file("../secret.png"))
                self.assertIsNone(apps.resolve_icon_file("index.json"))
                self.assertIsNone(apps.resolve_icon_file("evil.png"))
                self.assertEqual(apps.resolve_icon_file("datalad.png"), (out / "datalad.png", "image/png"))
                self.assertEqual(apps.resolve_icon_file("neurovue.svg"), (out / "neurovue.svg", "image/svg+xml"))

                # Catalog fills in icon for neurovue (shortcut had no EESSI SVG),
                # while datalad keeps its EESSI SVG icon from shortcuts().
                catalog = [
                    dict(name="datalad/1.0", tool="datalad", version="1.0", catalog="datascience",
                         categories=["data"], description="DataLad", shadowed=False, launchers=[]),
                    dict(name="neurovue/1.0", tool="neurovue", version="1.0", catalog="neuroimaging",
                         categories=["viz"], description="NeuroVue", shadowed=False, launchers=[]),
                    dict(name="dbt/1.12", tool="dbt", version="1.12", catalog="omop",
                         categories=["etl"], description="dbt", shadowed=False, launchers=[]),
                ]
                with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(catalog))):
                    data, _ = apps.applications()
                by_name = {a["name"]: a for a in data["apps"]}
                self.assertTrue(by_name["datalad"]["icon"].startswith("data:image/svg+xml;base64,"))
                self.assertEqual(by_name["neurovue"]["icon"], "scidesktop/applications/icons/neurovue.svg")
                self.assertEqual(by_name["dbt"]["icon"], "")

                # ApplicationIconHandler headers and 404 checks.
                # Match jupyter_server APIHandler.finish, which resets Content-Type to
                # application/json unless set_content_type is explicitly passed.
                da = _import_desktop_app()

                class FakeIconHandler(da.ApplicationIconHandler):
                    def __init__(self):
                        self.headers = {}
                        self.body = None

                    def set_header(self, name, value):
                        self.headers[name] = value

                    def finish(self, chunk=None, set_content_type="application/json"):
                        if set_content_type is not None:
                            self.headers["Content-Type"] = set_content_type
                        self.body = chunk

                png_h = FakeIconHandler()
                png_h.get("datalad.png")
                self.assertEqual(png_h.headers["Content-Type"], "image/png")
                self.assertEqual(png_h.headers["X-Content-Type-Options"], "nosniff")
                self.assertNotIn("Content-Security-Policy", png_h.headers)
                self.assertEqual(png_h.body, png_32)

                svg_h = FakeIconHandler()
                svg_h.get("neurovue.svg")
                self.assertEqual(svg_h.headers["Content-Type"], "image/svg+xml")
                self.assertEqual(svg_h.headers["Content-Security-Policy"], "default-src 'none'; sandbox")
                self.assertEqual(svg_h.body, svg_bytes)

                with self.assertRaises(da.web.HTTPError) as ctx:
                    FakeIconHandler().get("evil.png")
                self.assertEqual(ctx.exception.status_code, 404)
                with self.assertRaises(da.web.HTTPError) as ctx:
                    FakeIconHandler().get("../secret.png")
                self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
