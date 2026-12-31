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

    def test_run_first_attempt_success_without_sleeping(self):
        with (mock.patch.object(published.subprocess, "run",
                                return_value=SimpleNamespace(returncode=0, stdout=b"ok", stderr=b"")) as m_run,
              mock.patch.object(published.time, "sleep") as m_sleep):
            self.assertEqual(published.run(["crane", "digest", "ref"]), b"ok")
        self.assertEqual(m_run.call_count, 1)
        m_sleep.assert_not_called()

    def test_run_retries_transient_eof_removes_partial_output_and_backs_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            report.write_text('{"stale":', encoding="utf-8")
            seen_before = []
            calls = 0

            def fake_run(cmd, **_kwargs):
                nonlocal calls
                calls += 1
                seen_before.append(report.exists())
                if calls < 3:
                    report.write_text('{"Results":', encoding="utf-8")
                    return SimpleNamespace(returncode=1, stdout=b"", stderr=b"unexpected EOF\n")
                report.write_text('{"Results": []}', encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "run", side_effect=fake_run),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], output_json=report)

            self.assertEqual(calls, 3)
            self.assertEqual(seen_before, [False, False, False])
            self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(15)])
            self.assertEqual(json.loads(report.read_text(encoding="utf-8")), {"Results": []})

    def test_run_retries_corrupt_json_on_zero_exit_and_fails_cleanly_on_exhaustion(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            attempts = ['{"Results": [', "", '{"Results": []}']
            idx = 0

            def recover_run(_cmd, **_kwargs):
                nonlocal idx
                report.write_text(attempts[idx], encoding="utf-8")
                idx += 1
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "run", side_effect=recover_run),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], output_json=report)
            self.assertEqual(idx, 3)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(15)])

            def always_corrupt(_cmd, **_kwargs):
                report.write_text("not-json", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "run", side_effect=always_corrupt),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                with self.assertRaisesRegex(RuntimeError, "invalid JSON output.*after 4 attempts"):
                    published.run(["trivy", "image", "ref"], output_json=report)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(15), mock.call(30)])
            self.assertFalse(report.exists())

    def test_run_fails_fast_on_auth_error_but_retries_readonly_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"

            def auth_fail(_cmd, **_kwargs):
                report.write_text('{"partial":', encoding="utf-8")
                return SimpleNamespace(returncode=1, stdout=b"", stderr=b"UNAUTHORIZED: authentication required\n")

            with (mock.patch.object(published.subprocess, "run", side_effect=auth_fail) as m_run,
                  mock.patch.object(published.time, "sleep") as m_sleep):
                with self.assertRaisesRegex(RuntimeError, "exit 1: trivy image ref"):
                    published.run(["trivy", "image", "ref"], output_json=report)
            self.assertEqual(m_run.call_count, 1)
            m_sleep.assert_not_called()
            self.assertFalse(report.exists())

            responses = [
                SimpleNamespace(returncode=1, stdout=b"", stderr=b"DENIED: System is currently read-only\n"),
                SimpleNamespace(returncode=0, stdout=b"ok", stderr=b""),
            ]
            with (mock.patch.object(published.subprocess, "run", side_effect=responses) as m_run,
                  mock.patch.object(published.time, "sleep") as m_sleep):
                self.assertEqual(published.run(["crane", "digest", "ref"]), b"ok")
            self.assertEqual(m_run.call_count, 2)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5)])

    def test_run_retries_timeout_and_cleans_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            calls = 0

            def timeout_once(cmd, **_kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    report.write_text('{"partial":', encoding="utf-8")
                    raise published.subprocess.TimeoutExpired(cmd, 10, stderr=b"hanging\n")
                self.assertFalse(report.exists())
                report.write_text('{"Results": []}', encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "run", side_effect=timeout_once),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], timeout=10, output_json=report)
            self.assertEqual(calls, 2)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5)])

    def test_scan_retries_transient_errors_and_validates_outputs(self):
        digest = "sha256:" + "a" * 64
        config_bytes = json.dumps({"architecture": "amd64", "rootfs": {"diff_ids": ["sha256:1"]}}).encode("utf-8")
        counts = {"digest": 0, "config": 0, "trivy-image": 0, "export": 0, "trivy-rootfs": 0}
        seen_trivy_cmds = []

        def fake_run(cmd, **_kwargs):
            if cmd[:2] == ["crane", "digest"]:
                counts["digest"] += 1
                if counts["digest"] == 1:
                    return SimpleNamespace(returncode=0, stdout=b"sha256:short\n", stderr=b"")
                return SimpleNamespace(returncode=0, stdout=f"{digest}\n".encode("utf-8"), stderr=b"")
            if cmd[:2] == ["crane", "config"]:
                counts["config"] += 1
                if counts["config"] == 1:
                    return SimpleNamespace(returncode=0, stdout=b'{"architecture":', stderr=b"")
                return SimpleNamespace(returncode=0, stdout=config_bytes, stderr=b"")
            if cmd[0] == "trivy" and "image" in cmd:
                counts["trivy-image"] += 1
                seen_trivy_cmds.append(cmd)
                out = Path(cmd[cmd.index("--output") + 1])
                if counts["trivy-image"] == 1:
                    out.write_text('{"partial":', encoding="utf-8")
                    return SimpleNamespace(returncode=1, stdout=b"", stderr=b"unexpected EOF\n")
                out.write_text(json.dumps({"Results": []}), encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            if cmd[0] == "bash":
                counts["export"] += 1
                if counts["export"] == 1:
                    return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
                return SimpleNamespace(returncode=0, stdout=b"PK\x03\x04jar", stderr=b"")
            if cmd[0] == "trivy" and "rootfs" in cmd:
                counts["trivy-rootfs"] += 1
                seen_trivy_cmds.append(cmd)
                out = Path(cmd[cmd.index("--output") + 1])
                out.write_text(json.dumps({"Results": []}), encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
            raise AssertionError(f"unexpected command: {cmd}")

        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(published.subprocess, "run", side_effect=fake_run),
              mock.patch.object(published.time, "sleep") as m_sleep):
            folder = Path(tmp)
            published.scan("ghcr.io/org", "amd64", ["scidesktop"], folder)
            self.assertEqual(json.loads((folder / "layers-scidesktop.json").read_text(encoding="utf-8")), ["sha256:1"])
            self.assertEqual(json.loads((folder / "trivy-scidesktop.json").read_text(encoding="utf-8")), {"Results": []})
            self.assertEqual(json.loads((folder / "trivy-nextflow.json").read_text(encoding="utf-8")), {"Results": []})

        self.assertEqual(counts, {"digest": 2, "config": 2, "trivy-image": 2, "export": 2, "trivy-rootfs": 1})
        self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(5), mock.call(5), mock.call(5)])
        for cmd in seen_trivy_cmds:
            self.assertIn("--skip-version-check", cmd)
            self.assertIn("--timeout", cmd)


if __name__ == "__main__":
    unittest.main()
