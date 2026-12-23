#!/usr/bin/env python3
"""Unit tests of .github/scripts/scan-published."""
from importlib.machinery import SourceFileLoader
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
loader = SourceFileLoader("scan_published", str(ROOT / ".github/scripts/scan-published"))
published = importlib.util.module_from_spec(importlib.util.spec_from_loader("scan_published", loader))
loader.exec_module(published)

SITE = "opt/conda/lib/python3.13/site-packages/"


def gate(*lines):
    def main(_exceptions, _folder, _images, _today):
        print("a: 3 excepted", *(f"  [FAIL] {line}" for line in lines), sep="\n")
        return 1 if lines else 0
    return SimpleNamespace(main=main)


def audit(hits=None, ignored=()):
    return SimpleNamespace(normal=str.lower, ignored=lambda: set(ignored),
                           query=lambda where: {p: ids for p, ids in (hits or {}).items() if p in where})


class ScanPublished(unittest.TestCase):
    def judge(self, gate, audit, images=("a", "b"), files=("numpy-2.0.dist-info/METADATA",)):
        packages = [{"Name": "NumPy", "Version": "2.0", "FilePath": SITE + f} for f in files]
        with tempfile.TemporaryDirectory() as tmp:
            for image in images:
                (Path(tmp) / f"trivy-{image}.json").write_text(json.dumps(
                    {"Results": [{"Type": "python-pkg", "Packages": packages}]}))
            return published.judge(Path(tmp), list(images), gate, audit)

    def test_clean_images(self):
        self.assertEqual(self.judge(gate(), audit()), {})

    def test_one_finding_in_two_images_is_listed_once(self):
        line = "CVE-1-1 lib 1.0 opt/app (HIGH, fix: none)"
        found = self.judge(gate(f"a: {line}", f"b: {line}"), audit())
        self.assertEqual(found, {("CVE-1-1", line): {"a", "b"}})
        result, = published.sarif(found)["runs"][0]["results"]
        self.assertEqual(result["ruleId"], "CVE-1-1")
        self.assertIn("Images: a, b", result["message"]["text"])
        # The alert stays the same one when a fixed release comes out.
        self.assertEqual(result["partialFingerprints"], {"finding/v1": "CVE-1-1 lib 1.0 opt/app"})
        self.assertEqual(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "lib/1.0/opt/app")

    def test_gate_errors_without_an_advisory_are_kept(self):
        found = self.judge(gate("a: Trivy scanned other layers than dockerd's image has"), audit())
        self.assertEqual([advisory for advisory, _ in found], [None])
        self.assertEqual(published.sarif(found)["runs"][0]["results"], [])

    def sarif_written(self, *lines):
        def scan(_registry, _arch, images, folder):
            package = {"Name": "NumPy", "Version": "2.0", "FilePath": SITE + "numpy-2.0.dist-info/METADATA"}
            for image in images:
                (folder / f"trivy-{image}.json").write_text(json.dumps(
                    {"Results": [{"Type": "python-pkg", "Packages": [package]}]}))
        modules = {"scan-gate": gate(*lines), "audit-conda-locks": audit()}
        with (tempfile.TemporaryDirectory() as tmp, mock.patch.object(published, "scan", scan),
              mock.patch.object(published, "load", modules.get)):
            output = Path(tmp) / "findings.sarif"
            self.assertEqual(published.main("registry", "amd64", output), 1 if lines else 0)
            return output.exists()

    def test_incomplete_scan_writes_no_sarif(self):
        self.assertTrue(self.sarif_written())
        self.assertTrue(self.sarif_written("scidesktop: CVE-1-1 lib 1.0 opt/app (HIGH, fix: none)"))
        self.assertTrue(self.sarif_written("scan-exceptions.txt:9: expired on 2026-12-01: CVE-1-1 lib"))
        for image in ("scidesktop", "nextflow"):
            self.assertFalse(self.sarif_written(f"{image}: no readable Trivy report: x"))

    def test_python_advisories_and_ignores(self):
        hits = {("numpy", "2.0"): ["GHSA-x", "PYSEC-1"]}
        found = self.judge(gate(), audit(hits, ignored=["GHSA-x"]))
        self.assertEqual(found, {("PYSEC-1", "PYSEC-1 numpy 2.0 Python"): {"a", "b"}})

    def test_vendored_copies_are_not_installed_packages(self):
        with self.assertRaisesRegex(RuntimeError, "no Python packages"):
            self.judge(gate(), audit(), files=["setuptools/_vendor/numpy-2.0.dist-info/METADATA"])

    def test_gate_that_fails_without_a_finding_is_an_error(self):
        broken = SimpleNamespace(main=lambda *_: 1)
        with self.assertRaisesRegex(RuntimeError, "scan-gate returned 1"):
            self.judge(broken, audit())


if __name__ == "__main__":
    unittest.main()
