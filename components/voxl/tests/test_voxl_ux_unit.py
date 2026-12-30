#!/usr/bin/env python3
"""Unit tests for voxl UX polish: launcher tile metadata, title, and subtle
desktop background setup."""

import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[3]
VOXL_DIR = REPO_ROOT / "components/voxl"
VOXL_CFG = VOXL_DIR / "rootfs/etc/scidesktop/jupyter_server_config.d/voxl.py"
VOXL_SH = VOXL_DIR / "rootfs/opt/voxl/voxl.sh"
VOXL_SVG = VOXL_DIR / "rootfs/opt/voxl/voxl.svg"
SELKIES_CFG = REPO_ROOT / "components/selkies/rootfs/etc/scidesktop/jupyter_server_config.d/selkies.py"

# Exact traits accepted by jupyter-server-proxy 4.6.x LauncherEntry.
LAUNCHER_ENTRY_KEYS = {"enabled", "icon_path", "title", "path_info", "category"}


def _load_server_config(path: Path) -> dict:
    c = types.SimpleNamespace(
        ServerProxy=types.SimpleNamespace(servers={}),
        ServerApp=types.SimpleNamespace(jpserver_extensions={}),
    )
    fake_hardening = types.SimpleNamespace(
        make_request_headers=lambda *a, **kw: (lambda: {}),
        make_rewrite_response=lambda *a, **kw: (lambda r: r),
    )
    with patch.dict(sys.modules, {"proxy_hardening": fake_hardening}):
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"c": c})
    return c.ServerProxy.servers


class VoxlLauncherMetadataTests(unittest.TestCase):
    def test_launcher_entry_differentiates_voxl_from_standard_desktop(self) -> None:
        voxl_servers = _load_server_config(VOXL_CFG)
        selkies_servers = _load_server_config(SELKIES_CFG)

        self.assertEqual(list(voxl_servers), ["desktop-voxl"])
        le = voxl_servers["desktop-voxl"]["launcher_entry"]
        selkies_le = selkies_servers["desktop"]["launcher_entry"]

        self.assertLessEqual(set(le.keys()), LAUNCHER_ENTRY_KEYS)
        self.assertEqual(le["title"], "Desktop (voxl) — Low-Latency")
        self.assertNotEqual(le["title"], selkies_le["title"])
        # Preserves browser-check.mjs prefix matching for both tiles.
        self.assertTrue(le["title"].lower().startswith("desktop (voxl)"))
        self.assertEqual(le["path_info"], "desktop-voxl/")
        self.assertEqual(le["category"], "Scidesktop")
        self.assertEqual(le["icon_path"], "/opt/voxl/voxl.svg")

        svg = VOXL_SVG.read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("<title>", svg)
        self.assertIn("voxl", svg.lower())


class VoxlSessionBackgroundAndTitleTests(unittest.TestCase):
    def _extract_bg_snippet(self) -> str:
        text = VOXL_SH.read_text(encoding="utf-8")
        start = text.index("_voxl_icewm_setting()")
        end = text.index("# Dedicated xsettingsd config")
        return text[start:end]

    def _run_voxl_bg(
        self,
        home: Path,
        extra_env: dict[str, str] | None = None,
        fail_colors: set[str] | None = None,
    ) -> tuple[list[str], str]:
        snippet = self._extract_bg_snippet()
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            log_file = tmp / "xsetroot.log"
            stub = bin_dir / "xsetroot"
            fail_checks = "".join(
                f'if [ "${{2:-}}" = {c!r} ]; then exit 1; fi\n'
                for c in sorted(fail_colors or ())
            )
            stub.write_text(
                f'#!/bin/bash\nprintf "%s\\n" "$@" >> "{log_file}"\n{fail_checks}',
                encoding="utf-8",
            )
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

            env = {
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(home),
            }
            if extra_env:
                env.update(extra_env)

            cmd = (
                "set -euo pipefail\n"
                + snippet
                + '\nprintf "USER_BG_IMAGE=%s\\n" "${voxl_user_bg_image}"\n'
            )
            res = subprocess.run(["bash", "-c", cmd], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"stderr={res.stderr} stdout={res.stdout}")
            calls = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
            img = ""
            for line in res.stdout.splitlines():
                if line.startswith("USER_BG_IMAGE="):
                    img = line.split("=", 1)[1]
            return calls, img

    def test_voxl_title_is_consistent_scidesktop_branding(self) -> None:
        text = VOXL_SH.read_text(encoding="utf-8")
        self.assertIn('--title "SciDesktop (voxl)"', text)

    def test_voxl_launches_xvfb_with_noreset(self) -> None:
        text = VOXL_SH.read_text(encoding="utf-8")
        start = text.index("start_xvfb()")
        end = text.index("xvfb_pid=$!", start)
        xvfb_cmd = text[start:end]
        self.assertIn("-noreset", xvfb_cmd)

    def test_voxl_default_and_user_background_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            calls, img = self._run_voxl_bg(home)
            self.assertEqual(calls, ["-solid", "#182230"])
            self.assertEqual(img, "")

            calls, _ = self._run_voxl_bg(home, {"SCIDESKTOP_DESKTOP_BG_COLOR": "#1f2d3d"})
            self.assertEqual(calls, ["-solid", "#1f2d3d"])

            calls, _ = self._run_voxl_bg(home, {"SCIDESKTOP_DESKTOP_BG_COLOR": "-badflag"})
            self.assertEqual(calls, ["-solid", "#182230"])

            # Unusable env color that makes xsetroot fail falls back to #182230.
            calls, _ = self._run_voxl_bg(
                home,
                {"SCIDESKTOP_DESKTOP_BG_COLOR": "not-a-color"},
                fail_colors={"not-a-color"},
            )
            self.assertEqual(calls, ["-solid", "not-a-color", "-solid", "#182230"])

            icewm = home / ".icewm"
            icewm.mkdir()
            (icewm / "preferences").write_text('DesktopBackgroundColor="#203040"\n', encoding="utf-8")
            calls, img = self._run_voxl_bg(home)
            self.assertEqual(calls, ["-solid", "#203040"])
            self.assertEqual(img, "")

            # Inline comments after quoted or unquoted values are stripped cleanly.
            (icewm / "preferences").write_text(
                'DesktopBackgroundImage="" # default comment\n'
                'DesktopBackgroundColor="#203040" # user slate\n',
                encoding="utf-8",
            )
            calls, img = self._run_voxl_bg(home)
            self.assertEqual(calls, ["-solid", "#203040"])
            self.assertEqual(img, "")

            (icewm / "preferences").write_text(
                'DesktopBackgroundImage="" # ""\n'
                'DesktopBackgroundColor=#2a3b4c # unquoted hex with comment\n',
                encoding="utf-8",
            )
            calls, img = self._run_voxl_bg(home)
            self.assertEqual(calls, ["-solid", "#2a3b4c"])
            self.assertEqual(img, "")

            # Unusable user color from ~/.icewm/preferences falls back to #182230.
            (icewm / "preferences").write_text(
                'DesktopBackgroundImage="" # comment\n'
                'DesktopBackgroundColor="not-a-color" # bogus\n',
                encoding="utf-8",
            )
            calls, img = self._run_voxl_bg(home, fail_colors={"not-a-color"})
            self.assertEqual(calls, ["-solid", "not-a-color", "-solid", "#182230"])
            self.assertEqual(img, "")

            (icewm / "prefoverride").write_text(
                'DesktopBackgroundImage="/home/jovyan/custom.png" # user wallpaper\n',
                encoding="utf-8",
            )
            calls, img = self._run_voxl_bg(home)
            self.assertEqual(calls, [])
            self.assertEqual(img, "/home/jovyan/custom.png")


if __name__ == "__main__":
    unittest.main()
