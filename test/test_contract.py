#!/usr/bin/env python3
"""Unit tests for test/contract.py static detectors and rules."""

from pathlib import Path
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))
import contract  # noqa: E402


class TestContractDetectors(unittest.TestCase):
    def _write_df(self, tmpdir, body):
        path = Path(tmpdir) / "Dockerfile"
        path.write_text(body, encoding="utf-8")
        return path

    def test_shipped_pip_targets_literal_variable_and_short_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            df = self._write_df(tmp, """
FROM ubuntu:24.04 AS build
RUN lib=/out/opt/demo/lib \\
    && /opt/conda/bin/python -m pip install --target "${lib}" pkg-a \\
    && pip3 install -t "/out/opt/demo/extra" pkg-b
RUN lib=/out/opt/reassigned/first \\
    && lib="/out/opt/reassigned/second" \\
    && pip install --target=$lib pkg-c \\
    && pip install --target "${lib}/sub" pkg-d
# Comments and heredocs must not trigger false matches:
RUN cat <<'EOF' > /tmp/note
pip install --target "${missing_in_heredoc}" foo
EOF
# pip install --target "${missing_in_comment}" bar
RUN pip install --target /tmp/build-only pkg-e
FROM scratch AS component
COPY --from=build /out/ /
FROM os AS test
RUN pip install --target "${ignored_in_test}" pkg-test
""")
            shipped, unresolved = contract._shipped_pip_targets_checked(df)
            self.assertEqual(unresolved, [])
            self.assertEqual(
                shipped,
                [
                    "/opt/demo/extra",
                    "/opt/demo/lib",
                    "/opt/reassigned/second",
                    "/opt/reassigned/second/sub",
                ],
            )

    def test_shipped_pip_targets_fails_closed_on_unresolved_or_cross_run_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            df = self._write_df(tmp, """
FROM ubuntu:24.04 AS build
RUN lib=/out/opt/demo/lib
RUN pip install --target "${lib}" pkg-a
FROM scratch AS component
COPY --from=build /out/ /
""")
            shipped, unresolved = contract._shipped_pip_targets_checked(df)
            self.assertEqual(shipped, [])
            self.assertEqual(unresolved, ['"${lib}"'])

    def test_shipped_pip_targets_ignores_embedded_flag_and_invalidates_stale_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            df = self._write_df(tmp, """
FROM ubuntu:24.04 AS build
RUN pip install --constraint-t /tmp/c.txt --target /out/opt/demo/lib pkg-a
RUN lib=/out/opt/stale/lib \\
    && lib="$(mktemp -d)" \\
    && pip install --target "${lib}" pkg-b
FROM scratch AS component
COPY --from=build /out/ /
""")
            shipped, unresolved = contract._shipped_pip_targets_checked(df)
            self.assertEqual(shipped, ["/opt/demo/lib"])
            self.assertEqual(unresolved, ['"${lib}"'])

    def test_smoke_job_disabled_step_and_job_if_detection(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/_image-build.yml").read_text(encoding="utf-8"))
        smoke_job = doc["jobs"]["smoke"]
        self.assertTrue(contract._smoke_job_runs_script(smoke_job, "image-smoke.sh"))
        self.assertTrue(contract._smoke_job_runs_script(smoke_job, "browser-smoke.sh"))

        disabled_job = {**smoke_job, "if": "false"}
        self.assertFalse(contract._smoke_job_runs_script(disabled_job, "browser-smoke.sh"))
        disabled_expr = {**smoke_job, "if": "${{ false }}"}
        self.assertFalse(contract._smoke_job_runs_script(disabled_expr, "browser-smoke.sh"))

        for bad_if in (False, "false", "${{ false }}"):
            mutated_steps = [
                {**st, "if": bad_if} if "browser-smoke.sh" in str(st.get("run", "")) else st
                for st in smoke_job["steps"]
            ]
            self.assertFalse(
                contract._smoke_job_runs_script({**smoke_job, "steps": mutated_steps}, "browser-smoke.sh"),
                f"if={bad_if!r} should fail",
            )

    def test_shipped_venvs_resolves_variables_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            df = self._write_df(tmp, """
FROM ubuntu:24.04 AS build
RUN envdir=/opt/tool/venv && python3 -m venv --without-pip "${envdir}"
RUN python3 -m venv /opt/tool/literal
FROM scratch AS component
COPY --from=build /opt/tool /opt/tool
""")
            shipped, unresolved = contract._shipped_venvs_checked(df)
            self.assertEqual(unresolved, [])
            self.assertEqual(shipped, ["/opt/tool/literal", "/opt/tool/venv"])

            df_bad = self._write_df(tmp, """
FROM ubuntu:24.04 AS build
RUN python3 -m venv "${UNKNOWN_VENV}"
FROM scratch AS component
COPY --from=build /out/ /
""")
            _, unresolved_bad = contract._shipped_venvs_checked(df_bad)
            self.assertEqual(unresolved_bad, ['"${UNKNOWN_VENV}"'])

    def test_repo_variable_pip_targets_all_detected(self):
        expected = {
            "jupyterlab-neuroglancer": ["/opt/jupyterlab-neuroglancer/lib"],
            "jupyterlab-slurm": ["/opt/jupyterlab-slurm/lib"],
            "jupyterlab-tabular-viewer": ["/opt/jupyterlab-tabular-viewer/lib"],
        }
        for comp, want in expected.items():
            df = ROOT / "components" / comp / "Dockerfile"
            shipped, unresolved = contract._shipped_pip_targets_checked(df)
            self.assertEqual(unresolved, [], comp)
            self.assertEqual(shipped, want, comp)

    def test_js_installs_with_scripts_catches_first_command_and_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            unsafe_cases = [
                "FROM node AS b\nRUN npm ci\n",
                "FROM node AS b\nRUN --mount=type=cache,target=/root/.npm npm ci\n",
                "FROM node AS b\nRUN --network=none pnpm install\n",
                "FROM node AS b\nRUN YARN_ENABLE_SCRIPTS=1 jlpm install\n",
                "FROM node AS b\nRUN set -eu && npm ci\n",
                'FROM node AS b\nRUN ["npm", "ci"]\n',
            ]
            for body in unsafe_cases:
                df = self._write_df(tmp, body)
                self.assertTrue(contract.js_installs_with_scripts(df), f"missed unsafe install in:\n{body}")

            safe_cases = [
                "FROM node AS b\nRUN npm ci --ignore-scripts\n",
                "FROM node AS b\nRUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit\n",
                "FROM node AS b\nRUN pnpm install --frozen-lockfile --ignore-scripts\n",
                "FROM node AS b\nRUN YARN_ENABLE_SCRIPTS=0 jlpm install --immutable\n",
                'FROM node AS b\nRUN ["npm", "ci", "--ignore-scripts"]\n',
            ]
            for body in safe_cases:
                df = self._write_df(tmp, body)
                self.assertEqual(contract.js_installs_with_scripts(df), [], f"false positive in:\n{body}")

    def test_repo_dockerfiles_have_no_unsafe_js_installs(self):
        for df in sorted((ROOT / "components").glob("*/Dockerfile")):
            self.assertEqual(contract.js_installs_with_scripts(df), [], str(df))

    def test_copy_args_shell_and_json_forms(self):
        self.assertEqual(
            contract._copy_args("COPY --link --from=build /out/ /"),
            (["/out/"], "/"),
        )
        self.assertEqual(
            contract._copy_args('COPY --from=build ["/a", "/b", "/dest/"]'),
            (["/a", "/b"], "/dest/"),
        )

    def test_pip_audit_loop_validator(self):
        doc = yaml.safe_load((ROOT / ".github/workflows/_image-build.yml").read_text(encoding="utf-8"))
        scan_steps = doc["jobs"]["scan"]["steps"]
        audit_step = next(s for s in scan_steps if isinstance(s.get("env"), dict) and "PIP_AUDIT_SPECS" in s["env"])
        code = contract._strip_shell_comments_and_heredocs(audit_step["run"])
        self.assertTrue(contract._has_pip_audit_loop(code, "PIP_AUDIT_SPECS"))
        self.assertTrue(contract._has_pip_audit_loop(code, "PIP_AUDIT_TARGETS"))

        without_targets = code.split("for spec in ${PIP_AUDIT_TARGETS}; do", 1)[0]
        self.assertTrue(contract._has_pip_audit_loop(without_targets, "PIP_AUDIT_SPECS"))
        self.assertFalse(contract._has_pip_audit_loop(without_targets, "PIP_AUDIT_TARGETS"))

        without_nonempty = code.replace('&& [ -s "${audit_dir}/freeze-target.txt" ]', "")
        self.assertFalse(contract._has_pip_audit_loop(without_nonempty, "PIP_AUDIT_TARGETS"))

    def test_quay_publish_environment_helpers_and_image_workflow(self):
        self.assertEqual(contract._job_environment_name({"environment": "quay-publish"}), "quay-publish")
        self.assertEqual(
            contract._job_environment_name({"environment": {"name": "quay-publish", "url": "https://quay.io"}}),
            "quay-publish",
        )
        self.assertIsNone(contract._job_environment_name({}))
        self.assertIsNone(contract._job_environment_name({"environment": "  "}))
        self.assertIsNone(contract._job_environment_name({"environment": {"name": ""}}))

        self.assertTrue(
            contract._job_references_quay_secrets(
                {"steps": [{"with": {"username": "${{ secrets.QUAY_USERNAME }}"}}]}
            )
        )
        self.assertTrue(
            contract._job_references_quay_secrets(
                {"steps": [{"env": {"T": "${{ secrets['quay_robot_token'] }}"}}]}
            )
        )
        self.assertTrue(
            contract._job_references_quay_secrets(
                {"steps": [{"env": {"T": "${{ toJSON(secrets) }}"}}]}
            )
        )
        self.assertFalse(
            contract._job_references_quay_secrets(
                {"steps": [{"env": {"QUAY_ORG": "${{ vars.QUAY_ORG }}"}}]}
            )
        )

        self.assertEqual(contract._quay_secret_violations(ROOT / ".github/workflows"), [])
        with tempfile.TemporaryDirectory() as tmp:
            wf = Path(tmp) / "leak.yml"
            wf.write_text(
                "env:\n  BAD: ${{ secrets.quay_username }}\n"
                "jobs:\n  ok:\n    environment: quay-publish\n    steps:\n      - env:\n          T: ${{ secrets.QUAY_ROBOT_TOKEN }}\n"
                "  bad:\n    steps:\n      - env:\n          T: ${{ secrets['QUAY_ROBOT_TOKEN'] }}\n",
                encoding="utf-8",
            )
            violations = contract._quay_secret_violations(Path(tmp))
            self.assertEqual(len(violations), 2, violations)
            self.assertTrue(any("top-level env" in v for v in violations), violations)
            self.assertTrue(any("jobs.bad" in v for v in violations), violations)

        doc = yaml.safe_load((ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8"))
        mirror_job = doc["jobs"]["mirror-quay"]
        self.assertEqual(contract._job_environment_name(mirror_job), "quay-publish")
        self.assertTrue(contract._job_references_quay_secrets(mirror_job))
        for jname, job in doc["jobs"].items():
            if jname != "mirror-quay":
                self.assertFalse(contract._job_references_quay_secrets(job), jname)


if __name__ == "__main__":
    unittest.main()
