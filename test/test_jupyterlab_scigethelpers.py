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
RENDER_TEST = COMPONENT / "tests" / "render.test.mjs"


class TestJupyterlabScigethelpersUI(unittest.TestCase):
    def test_render_dom_unit_suite(self) -> None:
        subprocess.run(["node", str(RENDER_TEST)], check=True, timeout=30)

    def test_no_unsafe_html_sinks_in_extension_js(self) -> None:
        forbidden = re.compile(r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b")
        for js_file in sorted(LIB_DIR.glob("*.js")):
            text = js_file.read_text(encoding="utf-8")
            self.assertIsNone(
                forbidden.search(text),
                f"{js_file.name} must not use unsafe HTML sinks",
            )


if __name__ == "__main__":
    unittest.main()
