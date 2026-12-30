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
import time

SLURM_COMMAND_TIMEOUT_SECONDS = 60.0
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
        stdout = b""
        stderr = b""
        proc = type("P", (), {"returncode": 0})()
        return {
            "stdout": stdout.decode(errors='replace').strip(),
            "stderr": stderr.decode(errors='replace').strip(),
            "returncode": proc.returncode
        }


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


class SacctHandler:
    async def get(self):
        try:
            out = await self.run_command(user=None)
            if not out.get("success", False):
                # the frontend's Job History view.
                if is_infra_failure(out.get("exitCode"), out.get("errorMessage")):
                    self.set_status(503)
            await self.finish(json.dumps(out))
        except Exception:
            pass


class JobDetailsHandler:
    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
        start = time.time()
        async def _exec(cmdv, envv):
            proc = await asyncio.create_subprocess_exec(*cmdv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=envv or None)
            try:
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=SLURM_COMMAND_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                return -1, "", "command timed out after {}s".format(SLURM_COMMAND_TIMEOUT_SECONDS)
            except asyncio.CancelledError:
                proc.kill()
                await proc.communicate()
                raise
            return proc.returncode, out_b.decode(errors='replace'), err_b.decode(errors='replace')
        return _exec, start

    async def get(self, rc=1, out="", err=""):
        try:
            if rc == 0 and out:
                return
            else:
                # Fallback to sacct for completed jobs
                source = 'sacct'
                if rc == 0 and out.strip():
                    return source
                else:
                    if self._is_infra_failure(rc, err):
                        # A genuinely missing job and an unreachable
                        self.set_status(503)
                    else:
                        self.set_status(404)
        except Exception:
            pass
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
            self.assertEqual(handlers_src.count("def _friendly_slurm_error("), 1)
            self.assertIn("could not establish a configuration source", common_src)
            self.assertIn("unable to process configuration file", common_src)
            self.assertIn("command timed out", common_src)
            self.assertNotIn("if rc in (127, -1):", common_src)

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

    def test_is_infra_failure_distinguishes_outages_from_internal_bugs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = seed_upstream_package(Path(tmp))
            patcher.patch_handler(pkg)
            common = load_module("jlslurm_common_test", pkg / "_common.py")

            for rc, err in (
                (127, ""),
                (-1, "command timed out after 60.0s"),
                (1, "squeue: fatal: Unable to process configuration file"),
                (1, "squeue: fatal: Could not establish a configuration source"),
                (1, "slurm_load_jobs error: Unable to contact slurm controller (connect failure)"),
                (1, "Slurm is disabled in this session."),
                (1, "Slurm is not running in this session."),
                (1, "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable."),
            ):
                with self.subTest(infra=(rc, err)):
                    self.assertTrue(common.is_infra_failure(rc, err))

            for rc, err in (
                (-1, "Unhandled Exception: division by zero"),
                (-1, "Missing key before running command: 'job_ids'"),
                (1, "Slurm accounting storage is disabled"),
                (1, "slurm_load_jobs error: Invalid job id specified"),
                (1, "sacct: error: Invalid user id: nobody"),
            ):
                with self.subTest(non_infra=(rc, err)):
                    self.assertFalse(common.is_infra_failure(rc, err))

    def test_unavailable_precheck_and_friendly_configless_translation(self) -> None:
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

            def precheck(exe, env):
                return handlers._slurm_unavailable_reason(
                    exe,
                    environ=env,
                    default_conf=str(default_conf),
                    session_conf=str(session_conf),
                    bin_prefix=str(slurm_bin),
                )

            def translate(err, exe, env):
                return handlers._friendly_slurm_error(
                    err,
                    exe=exe,
                    environ=env,
                    default_conf=str(default_conf),
                    session_conf=str(session_conf),
                    bin_prefix=str(slurm_bin),
                )

            dns_srv_err = (
                "squeue: error: resolve_ctls_from_dns_srv: res_nsearch error: Unknown host\n"
                "squeue: fatal: Could not establish a configuration source"
            )

            # Custom site wrapper outside /opt/slurm/bin/ is never blocked or rewritten.
            self.assertIsNone(precheck(str(wrapper), {"SLURM_CONF": ""}))
            self.assertEqual(translate(dns_srv_err, str(wrapper), {"SCIDESKTOP_SLURM": "no"}), dns_srv_err)

            # Stock dangling symlink with SLURM_CONF unset MUST NOT short-circuit,
            # so configless clusters (SLURM_CONF_SERVER and DNS SRV) work on the stock image.
            for env in (
                {},
                {"SCIDESKTOP_SLURM": "no"},
                {"SCIDESKTOP_SLURM": "no", "SLURM_CONF_SERVER": "ctl.hpc.edu:6817"},
                {"SCIDESKTOP_SLURM": "yes"},
            ):
                self.assertIsNone(precheck(str(squeue_link), env), env)

            # When DNS SRV configless discovery fails on the stock dangling symlink,
            # translate the raw error into a clear session-aware message.
            for val in ("no", "false", "0"):
                self.assertEqual(
                    translate(dns_srv_err, str(squeue_link), {"SCIDESKTOP_SLURM": val}),
                    "Slurm is disabled in this session.",
                )
            for env in ({}, {"SCIDESKTOP_SLURM": "yes"}, {"SCIDESKTOP_SLURM": ""}):
                self.assertEqual(
                    translate(dns_srv_err, str(squeue_link), env),
                    "Slurm is not running in this session.",
                )
            self.assertEqual(
                translate(dns_srv_err, str(squeue_link), {"SLURM_CONF_SERVER": "ctl.hpc.edu:6817"}),
                "Slurm is unavailable: could not fetch configuration from SLURM_CONF_SERVER.",
            )
            # Non-config errors pass through untouched.
            self.assertEqual(
                translate("Slurm accounting storage is disabled", str(squeue_link), {"SCIDESKTOP_SLURM": "no"}),
                "Slurm accounting storage is disabled",
            )

            # Explicit empty SLURM_CONF="" and missing SLURM_CONF short-circuit before 60 s retries.
            for bad_val in ("", "   ", "/nonexistent/secret-hpc/slurm.conf", str(etc_slurm)):
                msg = precheck(str(squeue_link), {"SLURM_CONF": bad_val})
                self.assertEqual(
                    msg,
                    "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable.",
                )
                self.assertNotIn("secret-hpc", msg)

            # Explicit SLURM_CONF pointing to the stock dangling symlink short-circuits cleanly too.
            self.assertEqual(
                precheck(str(squeue_link), {"SCIDESKTOP_SLURM": "no", "SLURM_CONF": str(default_conf)}),
                "Slurm is disabled in this session.",
            )
            self.assertEqual(
                precheck("squeue", {"PATH": str(usr_bin), "SCIDESKTOP_SLURM": "yes", "SLURM_CONF": str(default_conf)}),
                "Slurm is not running in this session.",
            )

            # Valid explicit SLURM_CONF passes even when SCIDESKTOP_SLURM=no.
            ext_conf = root / "external-slurm.conf"
            ext_conf.write_text("ClusterName=hpc\n", encoding="utf-8")
            self.assertIsNone(precheck(str(squeue_link), {"SCIDESKTOP_SLURM": "no", "SLURM_CONF": str(ext_conf)}))

            # Once slurm-session writes session_conf, local Slurm is available.
            session_conf.parent.mkdir(parents=True)
            session_conf.write_text("ClusterName=scidesktop\n", encoding="utf-8")
            self.assertIsNone(precheck(str(squeue_link), {"SCIDESKTOP_SLURM": "yes"}))
            session_conf.unlink()

            # Unreadable regular default_conf short-circuits with a clear message.
            default_conf.unlink()
            default_conf.write_text("ClusterName=site\n", encoding="utf-8")
            default_conf.chmod(0o000)
            try:
                if os.geteuid() != 0:
                    self.assertEqual(
                        precheck(str(squeue_link), {}),
                        "Slurm is unavailable: /etc/slurm/slurm.conf is not readable.",
                    )
            finally:
                default_conf.chmod(0o644)

            # Removed /etc/slurm/slurm.conf (configless site) translates failed DNS SRV generically.
            default_conf.unlink()
            self.assertIsNone(precheck(str(squeue_link), {}))
            self.assertEqual(
                translate(dns_srv_err, str(squeue_link), {}),
                "Slurm is unavailable: no Slurm configuration was found.",
            )


if __name__ == "__main__":
    unittest.main()
