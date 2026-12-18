"""Offline checks for the shared application list and launch actions."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "components/selkies/rootfs/opt/scidesktop"))
import scidesktop_apps as apps  # noqa: E402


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
        self.assertEqual(cmd[:3], ["xfce4-terminal", "--disable-server", "-x"])
        self.assertEqual(cmd[-len(argv):], argv)

    def test_picker_uses_the_selected_action(self):
        def select(cmd, **kwargs):
            if cmd[0] == apps.SCIGET:
                return subprocess.CompletedProcess(cmd, 0, "[]")
            row = kwargs["input"].splitlines()[0]
            self.assertIn("napari", row)
            return subprocess.CompletedProcess(cmd, 0, row)
        with patch.object(subprocess, "run", side_effect=select), patch.object(os, "execvp") as start:
            apps.pick_application()
            start.assert_called_once_with("eessi-launch", ["eessi-launch", "napari", "napari"])


if __name__ == "__main__":
    unittest.main()
