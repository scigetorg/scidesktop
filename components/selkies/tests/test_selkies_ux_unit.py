#!/usr/bin/env python3
"""Unit tests for Selkies UX polish: web UI patcher, desktop background setup,
UI streaming defaults, and launcher tile metadata."""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[3]
SELKIES_DIR = REPO_ROOT / "components/selkies"
PATCHER_PATH = SELKIES_DIR / "patch-selkies-web.py"
SESSION_SH = SELKIES_DIR / "rootfs/opt/scidesktop/session.sh"
START_DESKTOP_SH = SELKIES_DIR / "rootfs/opt/scidesktop/start_desktop.sh"
START_SELKIES_SH = SELKIES_DIR / "rootfs/opt/scidesktop/start_selkies.sh"
SELKIES_CFG = SELKIES_DIR / "rootfs/etc/scidesktop/jupyter_server_config.d/selkies.py"
DESKTOP_SVG = SELKIES_DIR / "rootfs/opt/scidesktop/desktop.svg"

# Exact traits accepted by jupyter-server-proxy 4.6.x LauncherEntry.
LAUNCHER_ENTRY_KEYS = {"enabled", "icon_path", "title", "path_info", "category"}


def _load_patcher():
    spec = importlib.util.spec_from_file_location("patch_selkies_web", PATCHER_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _seed_upstream_selkies(root: Path) -> Path:
    """Create a minimal Selkies 2.2.1 package layout containing every anchor
    expected by patch-selkies-web.py, plus upstream license & attribution."""
    patcher = _load_patcher()
    selkies_pkg = root / "selkies"
    web = selkies_pkg / "selkies_web"
    assets = web / "assets"
    codecs = web / "codecs/libopus-wasm"
    assets.mkdir(parents=True)
    codecs.mkdir(parents=True)

    (codecs / "LICENSE").write_text("BSD-3-Clause\n", encoding="utf-8")
    (codecs / "THIRD_PARTY_NOTICES.md").write_text("Third-party notices\n", encoding="utf-8")

    (web / "index.html").write_text(
        '<!doctype html><html lang="en"><head><title>Selkies</title>'
        '<link rel="manifest" href="manifest.json">'
        '<script type="module" crossorigin src="./assets/index-BD8uW1M7.js"></script>'
        '</head><body><script type="module" src="selkies-core.js"></script></body></html>',
        encoding="utf-8",
    )
    (web / "manifest.json").write_text(
        '{"name":"Selkies","short_name":"Selkies","display":"fullscreen",'
        '"background_color":"#000000","theme_color":"#000000",'
        '"icons":[{"src":"icon-512.png","type":"image/png","sizes":"512x512"}],"start_url":"."}',
        encoding="utf-8",
    )

    core_parts = [
        "/* This Source Code Form is subject to the terms of the Mozilla Public\n"
        " * License, v. 2.0. If a copy of the MPL was not distributed with this\n"
        " * file, You can obtain one at https://mozilla.org/MPL/2.0/. */\n"
    ]
    for _, old, _ in patcher.DENSITY_PATCHES:
        core_parts.append(old + "\n")
    for _, old, _ in patcher.CLIPBOARD_JS_PATCHES:
        core_parts.append(old + "\n")
    for _, old, _ in patcher.CORE_TITLE_PATCHES:
        core_parts.append(old + "\n")
    (web / "selkies-core.js").write_text("".join(core_parts), encoding="utf-8")

    ui_parts = [
        "/* Copyright Selkies contributors. Mozilla Public License, v. 2.0. */\n",
        'var Ap="https://github.com/selkies-project/selkies";\n',
        "function Lr(e){let t=e||{},n=e=>t[e]?.value!==!1,r={};"
        "r.videoSettings=n(`ui_sidebar_show_video_settings`);"
        "r.audioSettings=n(`ui_sidebar_show_audio_settings`);"
        "r.clipboard=n(`ui_sidebar_show_clipboard`)&&n(`clipboard_enabled`);"
        "r.files=n(`ui_sidebar_show_files`);"
        "r.shortcuts=n(`ui_sidebar_show_shortcuts`);"
        "r.gamingMode=n(`ui_sidebar_show_gaming_mode`);"
        "r.gamepads=n(`ui_sidebar_show_gamepads`);"
        "r.gamepadToggle=G(t.gamepad_enabled);return r}\n",
        'var Lf=[{label:Q(`sections.shortcuts.fullscreen`),combo:`Ctrl + Shift + F`},'
        '{label:Q(`sections.shortcuts.gamingMode`),combo:`Ctrl + Shift + X`},'
        '{label:Q(`sections.shortcuts.openMenu`),combo:`Ctrl + Shift + M`},'
        '{label:Q(`sections.shortcuts.toggleGamepad`),combo:`Ctrl + Shift + G`},'
        '{label:Q(`sections.shortcuts.pointerLock`),combo:`Ctrl + Shift + Left Click`}];\n',
        "function zf(){let e=Lr(Nr());return Lf.map((e,t)=>(0,V.jsxs)(`div`,{className:`shortcut-item`},t))}\n",
        "function qf(){let r=!0,n=!0,t=Lr(Nr());return{"
        "touchGamepad:r&&n?{className:`touch-gamepad-button`}:null,"
        "cite:t.shortcuts}}\n",
        "var Ce={uiTitle:t?.ui_title?.value??`Selkies`};\n",
    ]
    (assets / "index-BD8uW1M7.js").write_text("".join(ui_parts), encoding="utf-8")

    ih_parts = ["# MPL-2.0\n"]
    for _, old, _ in patcher.INPUT_HANDLER_PATCHES:
        ih_parts.append(old + "\n")
    (selkies_pkg / "input_handler.py").write_text("".join(ih_parts), encoding="utf-8")
    return selkies_pkg


class SelkiesWebPatcherTests(unittest.TestCase):
    def test_patches_title_manifest_ui_chrome_and_preserves_notices(self) -> None:
        patcher = _load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            pkg = _seed_upstream_selkies(Path(tmp))
            patcher.patch_selkies_tree(pkg)

            web = pkg / "selkies_web"
            html = (web / "index.html").read_text(encoding="utf-8")
            self.assertIn("<title>SciDesktop</title>", html)
            self.assertNotIn("<title>Selkies</title>", html)
            self.assertIn("mac-clipboard-shim.js", html)
            self.assertTrue((web / "mac-clipboard-shim.js").is_file())

            manifest = json.loads((web / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], "SciDesktop")
            self.assertEqual(manifest["short_name"], "SciDesktop")
            self.assertEqual(manifest["background_color"], "#182230")
            self.assertEqual(manifest["theme_color"], "#182230")

            core = (web / "selkies-core.js").read_text(encoding="utf-8")
            self.assertIn("document.title=`SciDesktop`", core)
            self.assertNotIn("document.title=`Selkies`", core)
            self.assertIn("__scidesktopCapDensity", core)
            self.assertIn("__scidesktopMacClipboard", core)
            self.assertIn("Mozilla Public", core)
            self.assertIn("License, v. 2.0", core)

            ui = (web / "assets/index-BD8uW1M7.js").read_text(encoding="utf-8")
            self.assertIn("uiTitle:t?.ui_title?.value??`SciDesktop`", ui)
            self.assertIn("cite:!1/*__scidesktopUiTidy*/", ui)
            self.assertNotIn("cite:t.shortcuts", ui)
            self.assertIn("r.gamepads=t.ui_sidebar_show_gamepads?.value===!0", ui)
            self.assertIn("r.gamingMode=t.ui_sidebar_show_gaming_mode?.value===!0", ui)
            self.assertIn("r.gamepadToggle=t.gamepad_enabled?.value===!0&&G(t.gamepad_enabled)", ui)
            self.assertIn("touchGamepad:r&&n&&t.gamepads?{className:`touch-gamepad-button`", ui)
            self.assertIn("Lf.filter(r=>!r.show||e[r.show]).map(", ui)
            # Core controls remain untouched.
            self.assertIn("r.videoSettings=n(`ui_sidebar_show_video_settings`)", ui)
            self.assertIn("r.audioSettings=n(`ui_sidebar_show_audio_settings`)", ui)
            self.assertIn("r.clipboard=n(`ui_sidebar_show_clipboard`)&&n(`clipboard_enabled`)", ui)
            self.assertIn("r.files=n(`ui_sidebar_show_files`)", ui)
            self.assertIn("r.shortcuts=n(`ui_sidebar_show_shortcuts`)", ui)
            # License and upstream attribution strictly preserved.
            self.assertIn("Mozilla Public License, v. 2.0", ui)
            self.assertIn("https://github.com/selkies-project/selkies", ui)
            self.assertTrue((web / "codecs/libopus-wasm/LICENSE").is_file())
            self.assertTrue((web / "codecs/libopus-wasm/THIRD_PARTY_NOTICES.md").is_file())

            # Idempotent on second run.
            snap = {p: p.read_text(encoding="utf-8") for p in [
                web / "index.html",
                web / "manifest.json",
                web / "selkies-core.js",
                web / "assets/index-BD8uW1M7.js",
                pkg / "input_handler.py",
            ]}
            patcher.patch_selkies_tree(pkg)
            for p, expected in snap.items():
                self.assertEqual(p.read_text(encoding="utf-8"), expected)

    def test_patched_shortcuts_filter_behavior_in_node(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        patcher = _load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            pkg = _seed_upstream_selkies(Path(tmp))
            patcher.patch_selkies_tree(pkg)
            ui_js = (pkg / "selkies_web/assets/index-BD8uW1M7.js").read_text(encoding="utf-8")
            script = (
                "const Q = k => k;\n"
                "const G = e => !e || !e.locked;\n"
                "const V = { jsxs: (_t, props) => props };\n"
                "const t = null;\n"
                "let current = null;\n"
                "const Nr = () => current;\n"
                + ui_js
                + "\n"
                "if (Ce.uiTitle !== 'SciDesktop') process.exit(9);\n"
                "const rDefault = Lr(null);\n"
                "if (rDefault.gamepads !== false || rDefault.gamingMode !== false || rDefault.gamepadToggle !== false) process.exit(10);\n"
                "if (rDefault.audioSettings !== true || rDefault.clipboard !== true || rDefault.files !== true) process.exit(11);\n"
                "if (qf().cite !== false || qf().touchGamepad !== null) process.exit(12);\n"
                "const defaultItems = Lf.filter(r => !r.show || rDefault[r.show]).map(x => x.label);\n"
                "if (defaultItems.includes('sections.shortcuts.toggleGamepad') || defaultItems.includes('sections.shortcuts.gamingMode')) process.exit(13);\n"
                "if (!defaultItems.includes('sections.shortcuts.fullscreen') || !defaultItems.includes('sections.shortcuts.openMenu')) process.exit(14);\n"
                "current = { ui_sidebar_show_gamepads: { value: true }, ui_sidebar_show_gaming_mode: { value: false }, gamepad_enabled: { value: true, locked: false } };\n"
                "const rOptIn = Lr(current);\n"
                "if (rOptIn.gamepads !== true || rOptIn.gamepadToggle !== true || rOptIn.gamingMode !== false) process.exit(15);\n"
                "if (qf().cite !== false || qf().touchGamepad === null) process.exit(16);\n"
                "const optInItems = Lf.filter(r => !r.show || rOptIn[r.show]).map(x => x.label);\n"
                "if (!optInItems.includes('sections.shortcuts.toggleGamepad') || optInItems.includes('sections.shortcuts.gamingMode')) process.exit(17);\n"
            )
            res = subprocess.run(["node", "-e", script], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"rc={res.returncode} err={res.stderr}")

    def test_missing_anchor_or_bundle_fails_loudly(self) -> None:
        patcher = _load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            pkg = _seed_upstream_selkies(Path(tmp))
            (pkg / "selkies_web/assets/index-BD8uW1M7.js").write_text("// changed upstream\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                patcher.patch_selkies_tree(pkg)

        with tempfile.TemporaryDirectory() as tmp:
            pkg = _seed_upstream_selkies(Path(tmp))
            (pkg / "selkies_web/assets/index-BD8uW1M7.js").unlink()
            with self.assertRaises(SystemExit):
                patcher.patch_selkies_tree(pkg)


class SessionBackgroundTests(unittest.TestCase):
    def _run_bg(self, home: Path, extra_env: dict[str, str] | None = None) -> tuple[list[str], bool]:
        """Source session.sh with a stub xsetroot on PATH; return (xsetroot args, has_bg_image)."""
        with tempfile.TemporaryDirectory() as rt_str:
            rt = Path(rt_str)
            os.chmod(rt, 0o700)
            bin_dir = rt / "bin"
            bin_dir.mkdir()
            log_file = rt / "xsetroot.log"
            stub = bin_dir / "xsetroot"
            stub.write_text(
                f'#!/bin/bash\nprintf "%s\\n" "$@" >> "{log_file}"\n',
                encoding="utf-8",
            )
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

            env = {
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                "HOME": str(home),
                "XDG_RUNTIME_DIR": str(rt),
            }
            if extra_env:
                env.update(extra_env)

            cmd = (
                f'set -euo pipefail; source "{SESSION_SH}"; '
                'apply_desktop_background; '
                'if icewm_user_has_bg_image; then echo HAS_IMG=1; else echo HAS_IMG=0; fi'
            )
            res = subprocess.run(["bash", "-c", cmd], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"stderr={res.stderr} stdout={res.stdout}")
            calls = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
            has_img = "HAS_IMG=1" in res.stdout.splitlines()
            return calls, has_img

    def test_default_applies_subtle_dark_slate_not_black(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls, has_img = self._run_bg(Path(tmp))
            self.assertEqual(calls, ["-solid", "#182230"])
            self.assertFalse(has_img)

    def test_env_override_and_invalid_flag_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            calls, _ = self._run_bg(Path(tmp), {"SCIDESKTOP_DESKTOP_BG_COLOR": "#243447"})
            self.assertEqual(calls, ["-solid", "#243447"])

            for bad in ("-cursor", "#182230 -name evil", "   "):
                calls, _ = self._run_bg(Path(tmp), {"SCIDESKTOP_DESKTOP_BG_COLOR": bad})
                self.assertEqual(calls, ["-solid", "#182230"], f"failed for {bad!r}")

    def test_respects_user_icewm_color_and_prefoverride_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            icewm = home / ".icewm"
            icewm.mkdir()
            (icewm / "preferences").write_text(
                '# DesktopBackgroundColor="#ff0000"\n'
                'DesktopBackgroundColor = "#102030"\n',
                encoding="utf-8",
            )
            calls, has_img = self._run_bg(home)
            self.assertEqual(calls, ["-solid", "#102030"])
            self.assertFalse(has_img)

            # prefoverride overrides preferences (including explicit black).
            (icewm / "prefoverride").write_text('DesktopBackgroundColor="#000000"\n', encoding="utf-8")
            calls, _ = self._run_bg(home)
            self.assertEqual(calls, ["-solid", "#000000"])

    def test_respects_xdg_config_home_over_dot_icewm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".icewm").mkdir()
            (home / ".icewm/preferences").write_text('DesktopBackgroundColor="#111111"\n', encoding="utf-8")
            xdg_root = home / "xdg"
            (xdg_root / "icewm").mkdir(parents=True)
            (xdg_root / "icewm/preferences").write_text('DesktopBackgroundColor="#223344"\n', encoding="utf-8")
            calls, _ = self._run_bg(home, {"XDG_CONFIG_HOME": str(xdg_root)})
            self.assertEqual(calls, ["-solid", "#223344"])

    def test_user_background_image_skips_xsetroot_and_enables_icewmbg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            icewm = home / ".icewm"
            icewm.mkdir()
            (icewm / "preferences").write_text(
                'DesktopBackgroundImage="/home/jovyan/wallpaper.png"\n',
                encoding="utf-8",
            )
            calls, has_img = self._run_bg(home)
            self.assertEqual(calls, [])
            self.assertTrue(has_img)

            # Clearing DesktopBackgroundImage in prefoverride restores solid bg.
            (icewm / "prefoverride").write_text('DesktopBackgroundImage=""\n', encoding="utf-8")
            calls, has_img = self._run_bg(home)
            self.assertEqual(calls, ["-solid", "#182230"])
            self.assertFalse(has_img)

    def test_start_desktop_invokes_background_helper_before_icewm(self) -> None:
        text = START_DESKTOP_SH.read_text(encoding="utf-8")
        bg_pos = text.index("apply_desktop_background")
        wm_pos = text.index("/usr/bin/icewm-session")
        self.assertLess(bg_pos, wm_pos)
        self.assertIn("if icewm_user_has_bg_image; then", text)


class StartSelkiesDefaultsTests(unittest.TestCase):
    def test_ui_chrome_defaults_and_core_controls_preserved(self) -> None:
        text = START_SELKIES_SH.read_text(encoding="utf-8")
        for expected in (
            'export SELKIES_UI_TITLE="${SELKIES_UI_TITLE:-SciDesktop}"',
            'export SELKIES_UI_SHOW_LOGO="${SELKIES_UI_SHOW_LOGO:-false}"',
            'export SELKIES_GAMEPAD_ENABLED="${SELKIES_GAMEPAD_ENABLED:-false|locked}"',
            'export SELKIES_UI_SIDEBAR_SHOW_GAMEPADS="${SELKIES_UI_SIDEBAR_SHOW_GAMEPADS:-false}"',
            'export SELKIES_UI_SIDEBAR_SHOW_GAMING_MODE="${SELKIES_UI_SIDEBAR_SHOW_GAMING_MODE:-false}"',
            'export SELKIES_ENABLE_PLAYER2="${SELKIES_ENABLE_PLAYER2:-false}"',
            'export SELKIES_ENABLE_PLAYER3="${SELKIES_ENABLE_PLAYER3:-false}"',
            'export SELKIES_ENABLE_PLAYER4="${SELKIES_ENABLE_PLAYER4:-false}"',
        ):
            self.assertIn(expected, text)

        # Core streaming controls must never be disabled by default here.
        for forbidden in (
            "SELKIES_AUDIO_ENABLED=false",
            "SELKIES_ENABLE_CLIPBOARD=false",
            "SELKIES_UI_SIDEBAR_SHOW_CLIPBOARD=false",
            "SELKIES_UI_SIDEBAR_SHOW_VIDEO_SETTINGS=false",
            "SELKIES_UI_SIDEBAR_SHOW_SCREEN_SETTINGS=false",
            "SELKIES_UI_SIDEBAR_SHOW_AUDIO_SETTINGS=false",
            "SELKIES_UI_SIDEBAR_SHOW_SHORTCUTS=false",
        ):
            self.assertNotIn(forbidden, text)


class SelkiesLauncherMetadataTests(unittest.TestCase):
    def test_launcher_entry_differentiates_standard_desktop(self) -> None:
        c = types.SimpleNamespace(
            ServerProxy=types.SimpleNamespace(servers={}),
            ServerApp=types.SimpleNamespace(jpserver_extensions={}),
        )
        fake_hardening = types.SimpleNamespace(
            make_request_headers=lambda *a, **kw: (lambda: {}),
            make_rewrite_response=lambda *a, **kw: (lambda r: r),
        )
        with patch.dict(sys.modules, {"proxy_hardening": fake_hardening}):
            exec(compile(SELKIES_CFG.read_text(encoding="utf-8"), str(SELKIES_CFG), "exec"), {"c": c})

        self.assertEqual(list(c.ServerProxy.servers), ["desktop"])
        le = c.ServerProxy.servers["desktop"]["launcher_entry"]
        self.assertLessEqual(set(le.keys()), LAUNCHER_ENTRY_KEYS)
        self.assertEqual(le["title"], "Desktop (Standard)")
        # Preserves browser-check.mjs prefix/exclusion matching.
        self.assertTrue(le["title"].lower().startswith("desktop"))
        self.assertNotIn("voxl", le["title"].lower())
        self.assertEqual(le["path_info"], "desktop")
        self.assertEqual(le["category"], "Scidesktop")
        self.assertEqual(le["icon_path"], "/opt/scidesktop/desktop.svg")

        svg = DESKTOP_SVG.read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("<title>", svg)
        self.assertIn("Desktop (Standard)", svg)


if __name__ == "__main__":
    unittest.main()
