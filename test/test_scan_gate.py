#!/usr/bin/env python3
"""Unit tests of .github/scripts/scan-gate."""
import contextlib
from datetime import date
from importlib.machinery import SourceFileLoader
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
loader = SourceFileLoader("scan_gate", str(ROOT / ".github/scripts/scan-gate"))
gate = importlib.util.module_from_spec(importlib.util.spec_from_loader("scan_gate", loader))
loader.exec_module(gate)

TODAY = date(2026, 12, 22)
ENTRY = "CVE-1-1 lib 1.0 app/lib.jar HIGH 2027-01-31 # not reachable"


def finding(severity="HIGH", fixed="", package="lib", advisory="CVE-1-1"):
    return {"VulnerabilityID": advisory, "PkgName": package, "InstalledVersion": "1.0",
            "Severity": severity, "FixedVersion": fixed}


def report(*library, os=(), layers=("a",), family="ubuntu"):
    return {"Metadata": {"DiffIDs": list(layers), "OS": {"Family": family}}, "Results": [
        {"Class": "os-pkgs", "Target": "img (ubuntu 26.04)", "Packages": [{}], "Vulnerabilities": list(os)},
        {"Class": "lang-pkgs", "Target": "app/lib.jar", "Vulnerabilities": list(library)}]}


class ScanGate(unittest.TestCase):
    def run_gate(self, data, exceptions=""):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "exceptions.txt").write_text(exceptions)
            (Path(folder) / "layers-img.json").write_text('["a"]')
            if data is not None:
                (Path(folder) / "trivy-img.json").write_text(json.dumps(data))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = gate.main(Path(folder) / "exceptions.txt", folder, ["img"], TODAY)
            return rc, out.getvalue()

    def test_clean_and_lower_severities_pass(self):
        self.assertEqual(self.run_gate(report())[0], 0)
        self.assertEqual(self.run_gate(report(finding("MEDIUM"), finding("LOW")))[0], 0)

    def test_library_high_fails_with_and_without_a_fix(self):
        self.assertEqual(self.run_gate(report(finding(fixed="2.0")))[0], 1)
        self.assertEqual(self.run_gate(report(finding()))[0], 1)

    def test_unfixed_critical_and_os_high_fail(self):
        self.assertEqual(self.run_gate(report(finding("CRITICAL")))[0], 1)
        self.assertEqual(self.run_gate(report(os=[finding()]))[0], 1)

    def test_exception_covers_only_its_own_finding(self):
        self.assertEqual(self.run_gate(report(finding()), ENTRY)[0], 0)
        self.assertEqual(self.run_gate(report(finding(), finding(advisory="CVE-2-2")), ENTRY)[0], 1)
        for changed in (ENTRY.replace(" 1.0 ", " 1.1 "), ENTRY.replace("app/", "other/")):
            self.assertEqual(self.run_gate(report(finding()), changed)[0], 1)

    def test_exception_covers_up_to_its_severity(self):
        rc, out = self.run_gate(report(finding("CRITICAL")), ENTRY)
        self.assertEqual(rc, 1)
        self.assertIn("CRITICAL, accepted as HIGH", out)
        self.assertNotIn("WARN", out)
        critical = ENTRY.replace("HIGH", "CRITICAL")
        self.assertEqual(self.run_gate(report(finding("CRITICAL")), critical)[0], 0)
        self.assertEqual(self.run_gate(report(finding()), critical)[0], 0)

    def test_expired_and_malformed_exceptions_fail(self):
        for entry, word in ((ENTRY.replace("2027-01-31", "2026-12-21"), "expired"),
                            (ENTRY.replace("2027-01-31", "2027-02-31"), "malformed"),
                            (ENTRY.replace(" HIGH", ""), "malformed"),
                            (ENTRY.split(" #")[0], "malformed")):
            rc, out = self.run_gate(report(finding()), entry)
            self.assertEqual(rc, 1)
            self.assertIn(word, out)

    def test_unused_exception_warns(self):
        for data in (report(), report(finding("MEDIUM"))):
            rc, out = self.run_gate(data, ENTRY)
            self.assertEqual(rc, 0)
            self.assertIn("[WARN] exceptions.txt:1: matches no finding", out)

    def test_incomplete_scans_fail(self):
        self.assertEqual(self.run_gate(None)[0], 1)
        self.assertEqual(self.run_gate(report(layers=("b",)))[0], 1)
        self.assertEqual(self.run_gate(report(family="debian"))[0], 1)

    def test_repository_exceptions_parse(self):
        entries, errors = gate.read_exceptions(ROOT / ".github/scan-exceptions.txt", TODAY)
        self.assertTrue(entries)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
