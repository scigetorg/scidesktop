#!/usr/bin/env python3
"""Checkout unit tests for components/jupyterlab-scigethelpers UI rendering and safety."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "components" / "jupyterlab-scigethelpers"
LIB_DIR = COMPONENT / "labextension" / "lib"
STYLE_CSS = COMPONENT / "labextension" / "style" / "index.css"
RENDER_TEST = COMPONENT / "tests" / "render.test.mjs"


class TestJupyterlabScigethelpersUI(unittest.TestCase):
    def test_render_dom_unit_suite(self) -> None:
        result = subprocess.run(
            ["node", str(RENDER_TEST)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("jupyterlab-scigethelpers UI unit tests passed.", result.stdout)

    def test_js_syntax_checks(self) -> None:
        for js_file in sorted(LIB_DIR.glob("*.js")):
            result = subprocess.run(
                ["node", "--check", str(js_file)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(result.returncode, 0, f"{js_file}: {result.stdout}{result.stderr}")

    def test_no_unsafe_html_sinks_in_extension_js(self) -> None:
        forbidden = re.compile(r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b")
        for js_file in sorted(LIB_DIR.glob("*.js")):
            text = js_file.read_text(encoding="utf-8")
            self.assertIsNone(
                forbidden.search(text),
                f"{js_file.name} must not use unsafe HTML sinks",
            )

    def test_index_delegates_rendering_to_render_module(self) -> None:
        index_src = (LIB_DIR / "index.js").read_text(encoding="utf-8")
        self.assertIn('from "./render.js"', index_src)
        self.assertIn("renderEnvironment(", index_src)
        self.assertIn("renderChecks(", index_src)
        self.assertIn("appendTextWithInlineCode(", index_src)
        self.assertNotIn("`${comps.length} installed (${comps.join(", index_src)

    def test_styles_cover_collapsible_sections_and_inline_code(self) -> None:
        css = STYLE_CSS.read_text(encoding="utf-8")
        for selector in (
            ".jp-ScigetHelpers-inlineCode",
            ".jp-ScigetHelpers-details",
            ".jp-ScigetHelpers-detailsSummary",
            ".jp-ScigetHelpers-slugList",
            ".jp-ScigetHelpers-diagnosticsKv",
            ".jp-ScigetHelpers-countBadge",
        ):
            self.assertIn(selector, css)


if __name__ == "__main__":
    unittest.main()
