#!/usr/bin/env python3
"""Checkout unit tests for components/jupyterlab-slurm/patch_jupyterlab_slurm.py.

components/jupyterlab-slurm/test_handlers.py verifies the patched wheel behind
real JupyterHub 5.5.5 and Jupyter Server 2.x inside `jupyterlab-slurm-test`,
and components/jupyterlab-slurm/tests/test_jupyterlab_slurm.py checks an
assembled image end to end.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
PATCHER_PATH = ROOT / "components" / "jupyterlab-slurm" / "patch_jupyterlab_slurm.py"

spec = importlib.util.spec_from_file_location("patch_jupyterlab_slurm", PATCHER_PATH)
assert spec is not None and spec.loader is not None
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

UPSTREAM_COMMON = """_INFRA_FAILURE_SIGNATURES = (
    "unable to contact slurm controller",
    "communication connection failure",
    "zero bytes were transmitted or received",
    "connection refused",
    "no route to host",
    "error response from daemon",
    "command not found",
)


def is_infra_failure(rc, err) -> bool:
    if rc in (127, -1):
        return True
    text = (err or "").lower()
    return any(sig in text for sig in _INFRA_FAILURE_SIGNATURES)
"""

UPSTREAM_HANDLERS = """import asyncio
import json
import os
import shutil

MAX_CONCURRENT_SLURM_PROCESSES = 8
_slurm_process_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SLURM_PROCESSES)


def http_status_for_failure(exit_code: int, error_message: str = None) -> int:
    return 503 if exit_code == 127 else 500


class UserFetchHandler:
    def get(self):
        try:
            # Prefer the authenticated Jupyter identity (works correctly under
            # multi-user deployments, e.g. JupyterHub, where the OS process
            # `USER` env var may be shared, unset, or belong to a service
            # account rather than the actual signed-in user). Fall back to the
            # process `USER` only for single-user/local deployments where no
            # Jupyter identity is configured.
            username = None
            current_user = getattr(self, "current_user", None)
            if current_user is not None:
                username = getattr(current_user, "username", None) or getattr(current_user, "name", None)
                if username is None and isinstance(current_user, str):
                    username = current_user
            if not username:
                username = os.environ.get('USER')
            return username
        except Exception:
            return None


class SlurmCommandHandler:
    async def _run_command(self, commands):
        try:
            exe = commands[0]
            commands[0] = exe
        except Exception as e:
            # Best effort; try to run with original exe
            self._serverlog.warning('Command resolution failed for %s: %s', exe, e)

        # Execute with timeout. Bound the number of concurrently running Slurm
        return {"stdout": "", "stderr": "", "returncode": 0}

    async def run_command(self):
        returncode = 1
        cmd_stdout = ""
        cmd_stderr = ""
        job_ids = "1"
        http_status = 200
        try:
            if returncode != 0:
                response_message = "Failure: {} {} {}".format(self._slurm_command, job_ids, cmd_stdout)
                error_message = cmd_stderr
                if returncode == 127:
                    http_status = 503
        finally:
            pass
        return http_status, response_message, error_message


class ScontrolHandler:
    async def patch(self, action):
        success = False
        errors = []
        exit_codes = [1]
        requested = ["1"]
        changed = []
        try:
            if action == "hold":
                resp = {
                    "success": success,
                    "responseMessage": f"{('Success' if success else 'Partial/Failure')} {self._slurm_command} {action}",
                    "errorMessage": None if success else "\\n".join(errors) if errors else "",
                    "exitCode": 0 if success else (exit_codes[0] if exit_codes else -1),
                    "data": {"requestedIds": requested, "changedIds": changed}
                }
                await self.finish(json.dumps(resp))
                return
        except Exception:
            pass


class SbatchHandler:
    async def post(self, inputPath, outputPath):
        try:
            out = await self.run_command(inputPath, outputPath)
            await self.finish(json.dumps(out))
            return
        except Exception:
            pass


class SqueueHandler:
    async def get(self):
        try:
            out = await self.run_command()
            data_dict = out
            if not data_dict.get("success", False):
                self.set_status(500 if out.get("exitCode") not in (127,) else 503)
        except Exception:
            pass


class JobDetailsHandler:
    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
        start = time.time()
        async def _exec(cmdv, envv):
            proc = await asyncio.create_subprocess_exec(*cmdv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=envv or None)
            return proc
        return _exec, start
"""


def seed_upstream_package(root: Path) -> Path:
    pkg = root / "jupyterlab_slurm"
    pkg.mkdir(parents=True)
    (pkg / "_common.py").write_text(UPSTREAM_COMMON, encoding="utf-8")
    (pkg / "handlers.py").write_text(UPSTREAM_HANDLERS, encoding="utf-8")
    return pkg


def load_module(name: str, path: Path):
    mod_spec = importlib.util.spec_from_file_location(name, path)
    assert mod_spec is not None and mod_spec.loader is not None
    mod = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(mod)
    return mod


class PatchJupyterlabSlurmTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = seed_upstream_package(Path(tmp))
            self.assertTrue(patcher.patch_handler(pkg / "handlers.py"))
            self.assertFalse(patcher.patch_handler(pkg / "handlers.py"))
            self.assertFalse(patcher.patch_handler(pkg))

            handlers_src = (pkg / "handlers.py").read_text(encoding="utf-8")
            common_src = (pkg / "_common.py").read_text(encoding="utf-8")
            self.assertIn("scidesktop-slurm-process-identity", handlers_src)
            self.assertIn("scidesktop-slurm-unavailable-check", handlers_src)
            self.assertEqual(handlers_src.count("def _slurm_unavailable_reason("), 1)
            self.assertIn("could not establish a configuration source", common_src)
            self.assertIn("unable to process configuration file", common_src)

    def test_patch_fails_atomically_on_anchor_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = seed_upstream_package(Path(tmp))
            (pkg / "handlers.py").write_text("# drifted upstream\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "handlers.py"):
                patcher.patch_handler(pkg / "handlers.py")
            # _common.py must remain untouched when handlers.py fails validation.
            self.assertEqual((pkg / "_common.py").read_text(encoding="utf-8"), UPSTREAM_COMMON)

    def test_patch_rejects_partially_patched_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = seed_upstream_package(Path(tmp))
            before, after = patcher.HANDLER_EDITS[0]
            partial = UPSTREAM_HANDLERS.replace(before, after, 1)
            (pkg / "handlers.py").write_text(partial, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "partially patched"):
                patcher.patch_handler(pkg / "handlers.py")
            self.assertEqual((pkg / "_common.py").read_text(encoding="utf-8"), UPSTREAM_COMMON)

    def test_is_infra_failure_classifies_config_and_session_outages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = seed_upstream_package(Path(tmp))
            patcher.patch_handler(pkg)
            common = load_module("jlslurm_common_test", pkg / "_common.py")

            for err in (
                "squeue: fatal: Unable to process configuration file",
                "squeue: fatal: Could not establish a configuration source",
                "slurm_load_jobs error: Unable to contact slurm controller (connect failure)",
                "Slurm is disabled in this session.",
                "Slurm is not running in this session.",
                "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable.",
            ):
                with self.subTest(infra=err):
                    self.assertTrue(common.is_infra_failure(1, err))

            for err in (
                "Slurm accounting storage is disabled",
                "slurm_load_jobs error: Invalid job id specified",
                "sacct: error: Invalid user id: nobody",
            ):
                with self.subTest(non_infra=err):
                    self.assertFalse(common.is_infra_failure(1, err))

    def test_slurm_unavailable_reason_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = seed_upstream_package(root)
            patcher.patch_handler(pkg)
            handlers = load_module("jlslurm_handlers_test", pkg / "handlers.py")

            slurm_bin = root / "opt-slurm" / "bin"
            slurm_bin.mkdir(parents=True)
            squeue_bin = slurm_bin / "squeue"
            squeue_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            squeue_bin.chmod(0o755)

            usr_bin = root / "usr-local-bin"
            usr_bin.mkdir()
            squeue_link = usr_bin / "squeue"
            squeue_link.symlink_to(squeue_bin)

            wrapper = root / "site-wrapper-squeue"
            wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
            wrapper.chmod(0o755)

            etc_slurm = root / "etc-slurm"
            etc_slurm.mkdir()
            session_conf = root / "run-slurm" / "conf" / "slurm.conf"
            default_conf = etc_slurm / "slurm.conf"
            default_conf.symlink_to(session_conf)

            def check(exe, env):
                return handlers._slurm_unavailable_reason(
                    exe,
                    environ=env,
                    default_conf=str(default_conf),
                    session_conf=str(session_conf),
                    bin_prefix=str(slurm_bin),
                )

            # Custom site wrapper outside /opt/slurm/bin/ is never blocked.
            self.assertIsNone(check(str(wrapper), {"SCIDESKTOP_SLURM": "no"}))

            # Dangling session symlink with SCIDESKTOP_SLURM=no/false -> disabled.
            for val in ("no", "false", "0"):
                self.assertEqual(
                    check(str(squeue_link), {"SCIDESKTOP_SLURM": val}),
                    "Slurm is disabled in this session.",
                )

            # Bare command resolved through PATH works identically to absolute path.
            self.assertEqual(
                check("squeue", {"PATH": str(usr_bin), "SCIDESKTOP_SLURM": "no"}),
                "Slurm is disabled in this session.",
            )

            # Dangling session symlink with SCIDESKTOP_SLURM unset, yes, or empty -> not running.
            for env in ({}, {"SCIDESKTOP_SLURM": "yes"}, {"SCIDESKTOP_SLURM": ""}):
                self.assertEqual(
                    check(str(squeue_link), env),
                    "Slurm is not running in this session.",
                )

            # Explicit SLURM_CONF pointing to default_conf still uses session messaging.
            self.assertEqual(
                check(str(squeue_link), {"SCIDESKTOP_SLURM": "no", "SLURM_CONF": str(default_conf)}),
                "Slurm is disabled in this session.",
            )

            # Missing external SLURM_CONF fails fast without leaking the path.
            missing_msg = check(str(squeue_link), {"SLURM_CONF": "/nonexistent/secret-hpc/slurm.conf"})
            self.assertEqual(
                missing_msg,
                "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable.",
            )
            self.assertNotIn("secret-hpc", missing_msg)

            # Directory passed as SLURM_CONF is rejected.
            self.assertIsNotNone(check(str(squeue_link), {"SLURM_CONF": str(etc_slurm)}))

            # Valid external SLURM_CONF works even if SCIDESKTOP_SLURM=no.
            ext_conf = root / "external-slurm.conf"
            ext_conf.write_text("ClusterName=hpc\n", encoding="utf-8")
            self.assertIsNone(check(str(squeue_link), {"SCIDESKTOP_SLURM": "no", "SLURM_CONF": str(ext_conf)}))

            # Once slurm-session writes session_conf, local Slurm is available.
            session_conf.parent.mkdir(parents=True)
            session_conf.write_text("ClusterName=scidesktop\n", encoding="utf-8")
            self.assertIsNone(check(str(squeue_link), {"SCIDESKTOP_SLURM": "yes"}))
            session_conf.unlink()

            # Dangling symlink pointing to an external target reports default config unreadable.
            default_conf.unlink()
            default_conf.symlink_to(root / "other-missing.conf")
            self.assertEqual(
                check(str(squeue_link), {}),
                "Slurm is unavailable: /etc/slurm/slurm.conf is missing or unreadable.",
            )

            # Unreadable regular default_conf reports not readable.
            default_conf.unlink()
            default_conf.write_text("ClusterName=site\n", encoding="utf-8")
            default_conf.chmod(0o000)
            try:
                if os.geteuid() != 0:
                    self.assertEqual(
                        check(str(squeue_link), {}),
                        "Slurm is unavailable: /etc/slurm/slurm.conf is not readable.",
                    )
            finally:
                default_conf.chmod(0o644)

            # Removed /etc/slurm/slurm.conf (configless DNS SRV deployment) is not blocked.
            default_conf.unlink()
            self.assertIsNone(check(str(squeue_link), {}))


if __name__ == "__main__":
    unittest.main()
