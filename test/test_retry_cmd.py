#!/usr/bin/env python3
"""Unit tests for .github/scripts/retry-cmd and its image.yml wiring."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github/scripts/retry-cmd"
IMAGE_WORKFLOW = ROOT / ".github/workflows/image.yml"


class TestRetryCmd(unittest.TestCase):
    def _run_attempts(self, retry_args, attempts, *, extra_env=None):
        """Run retry-cmd against a scripted command that executes attempts[n-1] on attempt n."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            sleep_log = tmp_path / "sleeps.log"
            runs_file = tmp_path / "runs"

            fake_sleep = bin_dir / "sleep"
            fake_sleep.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SLEEP_LOG"\n', encoding="utf-8")
            fake_sleep.chmod(0o755)

            for idx, body in enumerate(attempts, 1):
                (tmp_path / f"attempt-{idx}").write_text(body, encoding="utf-8")

            runner = tmp_path / "run-attempt.sh"
            runner.write_text(
                '#!/bin/sh\n'
                'echo x >> "$RUNS_FILE"\n'
                'n=$(wc -l < "$RUNS_FILE" | tr -d " ")\n'
                '. "$ATTEMPT_DIR/attempt-$n"\n',
                encoding="utf-8",
            )
            runner.chmod(0o755)

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "SLEEP_LOG": str(sleep_log),
                "RUNS_FILE": str(runs_file),
                "ATTEMPT_DIR": str(tmp_path),
                **(extra_env or {}),
            }
            resolved_args = [arg.replace("{TMP}", str(tmp_path)) for arg in retry_args]
            proc = subprocess.run(
                [str(SCRIPT), *resolved_args, "--", str(runner)],
                capture_output=True,
                text=True,
                env=env,
            )
            count = len(runs_file.read_text(encoding="utf-8").splitlines()) if runs_file.exists() else 0
            sleeps = sleep_log.read_text(encoding="utf-8").splitlines() if sleep_log.exists() else []
            out_path = tmp_path / "out.json"
            out_text = out_path.read_text(encoding="utf-8") if out_path.exists() else None
            return proc, count, sleeps, out_text

    def test_success_on_first_attempt_with_zero_sleeps(self):
        proc, count, sleeps, _ = self._run_attempts(
            [],
            ['printf "hello-stdout\\n"; printf "info-stderr\\n" >&2; exit 0\n'],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(count, 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(proc.stdout, "hello-stdout\n")
        self.assertEqual(proc.stderr, "info-stderr\n")

    def test_transient_eof_cleans_partial_output_and_retries_with_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_file = tmp_path / "sbom.spdx.json"
            out_file.write_text('{"stale": ', encoding="utf-8")
            seen_before = tmp_path / "seen-before.log"
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            sleep_log = tmp_path / "sleeps.log"
            runs_file = tmp_path / "runs"

            fake_sleep = bin_dir / "sleep"
            fake_sleep.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SLEEP_LOG"\n', encoding="utf-8")
            fake_sleep.chmod(0o755)

            cmd = tmp_path / "fake-trivy.sh"
            cmd.write_text(
                '#!/bin/sh\n'
                'if [ -e "$OUT_FILE" ]; then echo "present" >> "$SEEN_BEFORE"; else echo "absent" >> "$SEEN_BEFORE"; fi\n'
                'echo x >> "$RUNS_FILE"\n'
                'n=$(wc -l < "$RUNS_FILE" | tr -d " ")\n'
                'if [ "$n" -lt 3 ]; then\n'
                '    printf \'{"spdxVersion":\' > "$OUT_FILE"\n'
                '    echo "FATAL unexpected EOF while pulling layer" >&2\n'
                '    exit 1\n'
                'fi\n'
                'printf \'{"spdxVersion":"SPDX-2.3","packages":[]}\\n\' > "$OUT_FILE"\n'
                'exit 0\n',
                encoding="utf-8",
            )
            cmd.chmod(0o755)

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "SLEEP_LOG": str(sleep_log),
                "RUNS_FILE": str(runs_file),
                "OUT_FILE": str(out_file),
                "SEEN_BEFORE": str(seen_before),
            }
            proc = subprocess.run(
                [str(SCRIPT), "--output", str(out_file), "--validate-json", "--fail-fast-auth", "--", str(cmd)],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(runs_file.read_text(encoding="utf-8").splitlines()), 3)
            self.assertEqual(sleep_log.read_text(encoding="utf-8").splitlines(), ["5", "15"])
            self.assertEqual(seen_before.read_text(encoding="utf-8").splitlines(), ["absent", "absent", "absent"])
            self.assertEqual(json.loads(out_file.read_text(encoding="utf-8")), {"spdxVersion": "SPDX-2.3", "packages": []})
            self.assertIn("unexpected EOF", proc.stderr)
            self.assertIn("retrying in 5s", proc.stderr)
            self.assertIn("retrying in 15s", proc.stderr)

    def test_exhausting_attempts_returns_failing_exit_code_and_removes_partial_output(self):
        fail_body = 'printf \'{"partial":\' > "$ATTEMPT_DIR/out.json"\necho "unexpected EOF" >&2\nexit 42\n'
        proc, count, sleeps, out_text = self._run_attempts(
            ["--output", "{TMP}/out.json", "--validate-json"],
            [fail_body, fail_body, fail_body, fail_body],
        )
        self.assertEqual(proc.returncode, 42)
        self.assertEqual(count, 4)
        self.assertEqual(sleeps, ["5", "15", "30"])
        self.assertIsNone(out_text)
        self.assertIn("failed after 4 attempts (exit 42)", proc.stderr)

    def test_invalid_or_empty_json_on_zero_exit_retries_and_recovers(self):
        proc, count, sleeps, out_text = self._run_attempts(
            ["--output", "{TMP}/out.json", "--validate-json"],
            [
                'printf \'{"manifests":[\' > "$ATTEMPT_DIR/out.json"\nexit 0\n',
                ': > "$ATTEMPT_DIR/out.json"\nexit 0\n',
                'printf \'{"manifests":[]}\\n\' > "$ATTEMPT_DIR/out.json"\nexit 0\n',
            ],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(count, 3)
        self.assertEqual(sleeps, ["5", "15"])
        self.assertEqual(json.loads(out_text), {"manifests": []})
        self.assertIn("missing, empty, or invalid JSON", proc.stderr)

    def test_invalid_json_exhaustion_fails_cleanly_and_removes_corrupt_file(self):
        corrupt = 'printf "not-json\\n" > "$ATTEMPT_DIR/out.json"\nexit 0\n'
        proc, count, sleeps, out_text = self._run_attempts(
            ["--attempts", "3", "--delays", "2 4", "--output", "{TMP}/out.json", "--validate-json"],
            [corrupt, corrupt, corrupt],
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(count, 3)
        self.assertEqual(sleeps, ["2", "4"])
        self.assertIsNone(out_text)
        self.assertIn("failed after 3 attempts (exit 1)", proc.stderr)

    def test_stdout_capture_retries_truncated_json_without_polluting_output(self):
        proc, count, sleeps, out_text = self._run_attempts(
            ["--stdout", "{TMP}/out.json", "--validate-json", "--fail-fast-auth"],
            [
                'printf \'{"manifests":[\'\necho "unexpected EOF" >&2\nexit 1\n',
                'printf \'{"manifests":[{"digest":"sha256:abc"}]}\\n\'\nexit 0\n',
            ],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(count, 2)
        self.assertEqual(sleeps, ["5"])
        self.assertEqual(proc.stdout, "")
        self.assertEqual(json.loads(out_text), {"manifests": [{"digest": "sha256:abc"}]})

    def test_fail_fast_on_auth_error_but_retry_readonly_maintenance(self):
        proc, count, sleeps, _ = self._run_attempts(
            ["--fail-fast-auth"],
            [
                'echo "UNAUTHORIZED: authentication required" >&2\nexit 1\n',
                'echo "should not run"\nexit 0\n',
            ],
        )
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(count, 1)
        self.assertEqual(sleeps, [])
        self.assertIn("not retrying", proc.stderr)

        proc_ro, count_ro, sleeps_ro, _ = self._run_attempts(
            ["--fail-fast-auth"],
            [
                'echo "DENIED: System is currently read-only" >&2\nexit 1\n',
                'echo "ok"\nexit 0\n',
            ],
        )
        self.assertEqual(proc_ro.returncode, 0, proc_ro.stderr)
        self.assertEqual(count_ro, 2)
        self.assertEqual(sleeps_ro, ["5"])
        self.assertEqual(proc_ro.stdout, "ok\n")

    def test_timeout_triggers_retry_and_returns_124_on_exhaustion(self):
        hang = 'python3 -c "import time; time.sleep(5)"\n'
        proc, count, sleeps, _ = self._run_attempts(
            ["--attempts", "2", "--delays", "5", "--timeout", "1"],
            [hang, hang],
        )
        self.assertEqual(proc.returncode, 124)
        self.assertEqual(count, 2)
        self.assertEqual(sleeps, ["5"])
        self.assertIn("timed out after 1s", proc.stderr)

    def test_invalid_arguments_return_exit_2(self):
        bad_invocations = [
            [],
            ["--validate-json", "--", "true"],
            ["--output", "/tmp/a", "--stdout", "/tmp/b", "--", "true"],
            ["--attempts", "0", "--", "true"],
            ["--delays", "5 bad", "--", "true"],
            ["--timeout", "-1", "--", "true"],
            ["--unknown-flag", "--", "true"],
        ]
        for args in bad_invocations:
            proc = subprocess.run([str(SCRIPT), *args], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2, f"expected exit 2 for {args}, got {proc.returncode}: {proc.stderr}")


class TestImageWorkflowRetryWiring(unittest.TestCase):
    @staticmethod
    def _logical_lines(run_block):
        joined = re.sub(r"\\\n\s*", " ", run_block)
        return [line.strip() for line in joined.splitlines() if line.strip() and not line.strip().startswith("#")]

    def test_retry_cmd_script_is_executable(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertTrue(os.access(SCRIPT, os.X_OK), f"{SCRIPT} must be executable")

    def test_attest_job_retries_imagetools_inspect_and_trivy_sbom(self):
        doc = yaml.safe_load(IMAGE_WORKFLOW.read_text(encoding="utf-8"))
        attest_steps = doc["jobs"]["attest"]["steps"]

        digest_step = next(
            s for s in attest_steps if s.get("name") == "Resolve published multi-arch and per-architecture digests"
        )
        digest_lines = self._logical_lines(digest_step["run"])
        inspect_lines = [line for line in digest_lines if "imagetools inspect" in line]
        self.assertEqual(len(inspect_lines), 1, inspect_lines)
        inspect_cmd = inspect_lines[0]
        self.assertTrue(inspect_cmd.startswith(".github/scripts/retry-cmd "), inspect_cmd)
        self.assertIn("--stdout ", inspect_cmd)
        self.assertIn("--validate-json", inspect_cmd)
        self.assertIn("--fail-fast-auth", inspect_cmd)
        self.assertIn("-- docker buildx imagetools inspect --raw ", inspect_cmd)

        sbom_step = next(s for s in attest_steps if s.get("name") == "Generate per-architecture SPDX SBOMs")
        sbom_lines = self._logical_lines(sbom_step["run"])
        trivy_lines = [line for line in sbom_lines if "/tmp/trivy image" in line]
        self.assertEqual(len(trivy_lines), 1, trivy_lines)
        trivy_cmd = trivy_lines[0]
        self.assertTrue(trivy_cmd.startswith(".github/scripts/retry-cmd "), trivy_cmd)
        self.assertIn("--output ", trivy_cmd)
        self.assertIn("--validate-json", trivy_cmd)
        self.assertIn("--fail-fast-auth", trivy_cmd)
        self.assertIn("-- /tmp/trivy image --image-src remote", trivy_cmd)
        self.assertIn("--skip-version-check", trivy_cmd)
        self.assertIn("--format spdx-json", trivy_cmd)

        for step in attest_steps:
            run_block = step.get("run")
            if not isinstance(run_block, str):
                continue
            for line in self._logical_lines(run_block):
                if "imagetools inspect" in line or "/tmp/trivy image" in line:
                    self.assertTrue(
                        line.startswith(".github/scripts/retry-cmd "),
                        f"unretried registry call in {step.get('name')!r}: {line}",
                    )


if __name__ == "__main__":
    unittest.main()
