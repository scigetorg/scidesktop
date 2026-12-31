#!/usr/bin/env python3
"""Unit tests of .github/scripts/scan-published."""
from importlib.machinery import SourceFileLoader
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCAN_PUBLISHED_SCRIPT = ROOT / ".github/scripts/scan-published"
OSV_RETRY_SCRIPT = ROOT / ".github/scripts/osv-retry"
loader = SourceFileLoader("scan_published", str(SCAN_PUBLISHED_SCRIPT))
published = importlib.util.module_from_spec(importlib.util.spec_from_loader("scan_published", loader))
loader.exec_module(published)

SITE = "opt/conda/lib/python3.13/site-packages/"


class FakePopen:
    """Minimal subprocess.Popen stand-in for unit tests."""

    def __init__(self, returncode=0, stdout=b"", stderr=b"", timeout_exc=None, pid=999999):
        self.pid = pid
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._timeout_exc = timeout_exc
        self._timed_out = False

    def communicate(self, timeout=None):
        if self._timeout_exc is not None and not self._timed_out:
            self._timed_out = True
            raise self._timeout_exc
        return self._stdout, self._stderr

    def poll(self):
        return self.returncode

    def wait(self):
        return self.returncode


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
        with (mock.patch.object(published.subprocess, "Popen",
                                return_value=FakePopen(returncode=0, stdout=b"ok", stderr=b"")) as m_popen,
              mock.patch.object(published.time, "sleep") as m_sleep):
            self.assertEqual(published.run(["crane", "digest", "ref"]), b"ok")
        self.assertEqual(m_popen.call_count, 1)
        m_sleep.assert_not_called()

    def test_run_retries_transient_eof_removes_partial_output_and_backs_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            report.write_text('{"stale":', encoding="utf-8")
            seen_before = []
            calls = 0

            def fake_popen(cmd, **_kwargs):
                nonlocal calls
                calls += 1
                seen_before.append(report.exists())
                if calls < 3:
                    report.write_text('{"Results":', encoding="utf-8")
                    return FakePopen(returncode=1, stdout=b"", stderr=b"unexpected EOF\n")
                report.write_text('{"Results": []}', encoding="utf-8")
                return FakePopen(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "Popen", side_effect=fake_popen),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], output_json=report)

            self.assertEqual(calls, 3)
            self.assertEqual(seen_before, [False, False, False])
            self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(15)])
            self.assertEqual(json.loads(report.read_text(encoding="utf-8")), {"Results": []})

    def test_run_retries_corrupt_or_non_object_json_on_zero_exit_and_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            attempts = ['{"Results": [', "", "null", "[]", '{"v": NaN}', '{"Results": []}']
            idx = 0

            def recover_popen(_cmd, **_kwargs):
                nonlocal idx
                report.write_text(attempts[idx], encoding="utf-8")
                idx += 1
                return FakePopen(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "Popen", side_effect=recover_popen),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], attempts=6, output_json=report)
            self.assertEqual(idx, 6)
            self.assertEqual(
                m_sleep.call_args_list,
                [mock.call(5), mock.call(15), mock.call(30), mock.call(30), mock.call(30)],
            )

            def always_corrupt(_cmd, **_kwargs):
                report.write_text('{"v": NaN}', encoding="utf-8")
                return FakePopen(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "Popen", side_effect=always_corrupt),
                  mock.patch.object(published.time, "sleep") as m_sleep):
                with self.assertRaisesRegex(RuntimeError, "invalid JSON output.*after 4 attempts"):
                    published.run(["trivy", "image", "ref"], output_json=report)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5), mock.call(15), mock.call(30)])
            self.assertFalse(report.exists())

    def test_run_fails_fast_on_auth_error_but_retries_substrings_and_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"

            for auth_stderr in (b"UNAUTHORIZED: authentication required\n", b"403 Forbidden\n"):
                def auth_fail(_cmd, msg=auth_stderr, **_kwargs):
                    report.write_text('{"partial":', encoding="utf-8")
                    return FakePopen(returncode=1, stdout=b"", stderr=msg)

                with (mock.patch.object(published.subprocess, "Popen", side_effect=auth_fail) as m_popen,
                      mock.patch.object(published.time, "sleep") as m_sleep):
                    with self.assertRaisesRegex(RuntimeError, "exit 1: trivy image ref"):
                        published.run(["trivy", "image", "ref"], output_json=report)
                self.assertEqual(m_popen.call_count, 1, auth_stderr)
                m_sleep.assert_not_called()
                self.assertFalse(report.exists())

            for retryable_stderr in (
                b"DENIED: System is currently read-only\n",
                b"403 Forbidden\ndenied: System is currently read-only\n",
                b"unexpected EOF reading app/forbiddenapis-3.4.jar\n",
            ):
                responses = [
                    FakePopen(returncode=1, stdout=b"", stderr=retryable_stderr),
                    FakePopen(returncode=0, stdout=b"ok", stderr=b""),
                ]
                with (mock.patch.object(published.subprocess, "Popen", side_effect=responses) as m_popen,
                      mock.patch.object(published.time, "sleep") as m_sleep):
                    self.assertEqual(published.run(["crane", "digest", "ref"]), b"ok")
                self.assertEqual(m_popen.call_count, 2, retryable_stderr)
                self.assertEqual(m_sleep.call_args_list, [mock.call(5)], retryable_stderr)

    def test_run_retries_timeout_and_cleans_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "trivy-demo.json"
            calls = 0

            def timeout_once(cmd, **_kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    report.write_text('{"partial":', encoding="utf-8")
                    return FakePopen(
                        returncode=-9,
                        stderr=b"hanging\n",
                        timeout_exc=subprocess.TimeoutExpired(cmd, 10, stderr=b"hanging\n"),
                    )
                self.assertFalse(report.exists())
                report.write_text('{"Results": []}', encoding="utf-8")
                return FakePopen(returncode=0, stdout=b"", stderr=b"")

            with (mock.patch.object(published.subprocess, "Popen", side_effect=timeout_once),
                  mock.patch.object(published, "_kill_process_group") as m_killpg,
                  mock.patch.object(published.time, "sleep") as m_sleep):
                published.run(["trivy", "image", "ref"], timeout=10, output_json=report)
            self.assertEqual(calls, 2)
            self.assertEqual(m_killpg.call_count, 1)
            self.assertEqual(m_sleep.call_args_list, [mock.call(5)])

    def test_run_timeout_kills_entire_process_group_leaving_no_survivors(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "child.pid"
            # Pipeline with a backgrounded sleeper matching `crane export | tar`.
            cmd = [
                "bash", "-c",
                'sleep 60 & echo "$!" > "$1"; sleep 60 | cat',
                "bash", str(pid_file),
            ]
            with mock.patch.object(published.time, "sleep") as m_sleep:
                with self.assertRaisesRegex(RuntimeError, "timed out after 0.5s after 1 attempts"):
                    published.run(cmd, attempts=1, timeout=0.5)
            m_sleep.assert_not_called()
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            # Confirm the killed pipeline member is gone (allow brief kernel reap).
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                try:
                    os.kill(child_pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.05)
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid, 0)

    def test_cli_auth_failure_exits_without_traceback_and_osv_retry_does_not_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            calls_file = tmp_path / "crane.calls"
            sarif_out = tmp_path / "findings.sarif"

            fake_crane = bin_dir / "crane"
            fake_crane.write_text(
                '#!/bin/sh\n'
                'echo x >> "$CRANE_CALLS"\n'
                'echo "UNAUTHORIZED: authentication required" >&2\n'
                'exit 1\n',
                encoding="utf-8",
            )
            fake_crane.chmod(0o755)
            fake_sleep = bin_dir / "sleep"
            fake_sleep.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_sleep.chmod(0o755)

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "CRANE_CALLS": str(calls_file),
            }
            proc = subprocess.run(
                [str(OSV_RETRY_SCRIPT), str(SCAN_PUBLISHED_SCRIPT), "ghcr.io/org", "amd64", str(sarif_out)],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn("Traceback", proc.stdout + proc.stderr)
            self.assertIn("UNAUTHORIZED", proc.stdout + proc.stderr)
            self.assertEqual(len(calls_file.read_text(encoding="utf-8").splitlines()), 1)
            self.assertFalse(sarif_out.exists())

    def test_scan_retries_transient_errors_and_validates_outputs(self):
        digest = "sha256:" + "a" * 64
        config_bytes = json.dumps({"architecture": "amd64", "rootfs": {"diff_ids": ["sha256:1"]}}).encode("utf-8")
        counts = {"digest": 0, "config": 0, "trivy-image": 0, "export": 0, "trivy-rootfs": 0}
        seen_trivy_cmds = []

        def fake_popen(cmd, **_kwargs):
            if cmd[:2] == ["crane", "digest"]:
                counts["digest"] += 1
                if counts["digest"] == 1:
                    return FakePopen(returncode=0, stdout=b"sha256:short\n", stderr=b"")
                return FakePopen(returncode=0, stdout=f"{digest}\n".encode("utf-8"), stderr=b"")
            if cmd[:2] == ["crane", "config"]:
                counts["config"] += 1
                if counts["config"] == 1:
                    return FakePopen(returncode=0, stdout=b'{"architecture":', stderr=b"")
                return FakePopen(returncode=0, stdout=config_bytes, stderr=b"")
            if cmd[0] == "trivy" and "image" in cmd:
                counts["trivy-image"] += 1
                seen_trivy_cmds.append(cmd)
                out = Path(cmd[cmd.index("--output") + 1])
                if counts["trivy-image"] == 1:
                    out.write_text('{"partial":', encoding="utf-8")
                    return FakePopen(returncode=1, stdout=b"", stderr=b"unexpected EOF\n")
                out.write_text(json.dumps({"Results": []}), encoding="utf-8")
                return FakePopen(returncode=0, stdout=b"", stderr=b"")
            if cmd[0] == "bash":
                counts["export"] += 1
                if counts["export"] == 1:
                    return FakePopen(returncode=0, stdout=b"", stderr=b"")
                return FakePopen(returncode=0, stdout=b"PK\x03\x04jar", stderr=b"")
            if cmd[0] == "trivy" and "rootfs" in cmd:
                counts["trivy-rootfs"] += 1
                seen_trivy_cmds.append(cmd)
                out = Path(cmd[cmd.index("--output") + 1])
                out.write_text(json.dumps({"Results": []}), encoding="utf-8")
                return FakePopen(returncode=0, stdout=b"", stderr=b"")
            raise AssertionError(f"unexpected command: {cmd}")

        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(published.subprocess, "Popen", side_effect=fake_popen),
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
