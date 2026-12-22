#!/usr/bin/env python3
"""Unit tests for .github/scripts/osv-retry."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / ".github/scripts/osv-retry"
CRASH = "echo 'Traceback (most recent call last):' >&2; exit 1"
FINDING = "echo 'Found 1 known vulnerability in 1 package' >&2; exit 1"
CLEAN = "echo 'No known vulnerabilities found'"


class OsvRetry(unittest.TestCase):
    def run_attempts(self, *attempts):
        """(exit code, attempts made) when the nth run of the command does attempts[n]."""
        with tempfile.TemporaryDirectory() as tmp:
            for n, body in enumerate(attempts, 1):
                Path(tmp, f"attempt-{n}").write_text(body)
            Path(tmp, "sleep").write_text("#!/bin/sh\n")
            Path(tmp, "sleep").chmod(0o755)
            command = 'echo x >> "$0/runs"; . "$0/attempt-$(wc -l < "$0/runs" | tr -d " ")"'
            result = subprocess.run([SCRIPT, "sh", "-c", command, tmp], capture_output=True, text=True,
                                    env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})
            return result.returncode, len(Path(tmp, "runs").read_text().split())

    def test_clean_runs_once(self):
        self.assertEqual(self.run_attempts(CLEAN), (0, 1))

    def test_finding_fails_without_a_retry(self):
        self.assertEqual(self.run_attempts(FINDING, CLEAN), (1, 1))

    def test_failed_request_is_retried(self):
        self.assertEqual(self.run_attempts(CRASH, CLEAN), (0, 2))
        self.assertEqual(self.run_attempts("echo \"ERROR: Could not connect to OSV's feed\"; exit 1", CLEAN), (0, 2))

    def test_finding_after_a_failed_request_fails(self):
        self.assertEqual(self.run_attempts(CRASH, FINDING, CLEAN), (1, 2))

    def test_outage_fails(self):
        self.assertEqual(self.run_attempts(CRASH, CRASH, CRASH, CLEAN), (1, 3))


if __name__ == "__main__":
    unittest.main()
