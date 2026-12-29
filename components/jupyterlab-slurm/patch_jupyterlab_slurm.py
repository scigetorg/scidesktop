#!/usr/bin/env python3
"""Patch NERSC/jupyterlab-slurm 4.1.0 for scidesktop single-user sessions.

1. Process identity (`scidesktop-slurm-process-identity`):
   JupyterHub logins and token-generated Jupyter identities need not be Unix
   accounts. Slurm executes as the server's effective UID, so UserFetchHandler
   resolves that OS account instead (with numeric UID fallback when /etc/passwd
   has no entry under foreign-UID HPC starts).

2. Disabled and unavailable Slurm handling (`scidesktop-slurm-unavailable-check`):
   When local Slurm is disabled (SCIDESKTOP_SLURM=no), could not start (e.g. a
   foreign-UID Kubernetes pod without write access to /run/slurm), or SLURM_CONF
   points to a missing/unreadable file, Slurm 25.11 either blocks for 60 s in
   s_p_parse_file retries or fails DNS SRV discovery, and upstream handlers map
   those outages to HTTP 500/404/200 instead of HTTP 503. Short-circuit local
   /opt/slurm/bin/* calls before spawning a hanging subprocess and classify
   Slurm configuration/controller outages as HTTP 503 across all command
   handlers without altering Jupyter Server authentication or XSRF checks.

Reassess and drop each hunk once upstream jupyterlab-slurm incorporates it.
"""

from pathlib import Path
import sys

COMMON_EDITS = [
    (
        """_INFRA_FAILURE_SIGNATURES = (
    "unable to contact slurm controller",
    "communication connection failure",
    "zero bytes were transmitted or received",
    "connection refused",
    "no route to host",
    "error response from daemon",
    "command not found",
)
""",
        """_INFRA_FAILURE_SIGNATURES = (
    "unable to contact slurm controller",
    "communication connection failure",
    "zero bytes were transmitted or received",
    "connection refused",
    "no route to host",
    "error response from daemon",
    "command not found",
    "unable to process configuration file",
    "could not establish a configuration source",
    "slurm is disabled in this session",
    "slurm is not running in this session",
    "slurm is unavailable:",
)
""",
    ),
]

HANDLER_EDITS = [
    (
        """            # Prefer the authenticated Jupyter identity (works correctly under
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
""",
        """            # scidesktop-slurm-process-identity
            # The authenticated Hub name need not exist in Slurm's OS namespace.
            # Resolve the account that actually executes our Slurm subprocesses.
            import pwd
            try:
                username = pwd.getpwuid(os.geteuid()).pw_name
            except KeyError:
                username = str(os.geteuid())
""",
    ),
    (
        """_slurm_process_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SLURM_PROCESSES)


def http_status_for_failure(exit_code: int, error_message: str = None) -> int:
""",
        """_slurm_process_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SLURM_PROCESSES)

# scidesktop-slurm-unavailable-check
_SCIDESKTOP_DEFAULT_SLURM_CONF = "/etc/slurm/slurm.conf"
_SCIDESKTOP_SESSION_SLURM_CONF = "/run/slurm/conf/slurm.conf"
_SCIDESKTOP_SLURM_BIN_PREFIX = "/opt/slurm/bin/"


def _slurm_unavailable_reason(
    exe,
    environ=None,
    default_conf=None,
    session_conf=None,
    bin_prefix=None,
):
    \"\"\"Return a clear message when scidesktop's Slurm CLI has no usable
    configuration, or None when the command should execute normally.\"\"\"
    if not exe:
        return None
    env = os.environ if environ is None else environ
    default_conf = _SCIDESKTOP_DEFAULT_SLURM_CONF if default_conf is None else default_conf
    session_conf = _SCIDESKTOP_SESSION_SLURM_CONF if session_conf is None else session_conf
    bin_prefix = _SCIDESKTOP_SLURM_BIN_PREFIX if bin_prefix is None else bin_prefix
    resolved = exe if os.path.isabs(exe) else shutil.which(exe, path=env.get("PATH"))
    if not resolved:
        return None
    try:
        real_exe = os.path.realpath(resolved)
        real_prefix = os.path.realpath(bin_prefix).rstrip(os.sep) + os.sep
    except OSError:
        return None
    if not real_exe.startswith(real_prefix):
        return None

    slurm_conf = (env.get("SLURM_CONF") or "").strip()
    if slurm_conf and os.path.normpath(slurm_conf) != os.path.normpath(default_conf):
        if os.path.isfile(slurm_conf) and os.access(slurm_conf, os.R_OK):
            return None
        return "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable."

    if os.path.isfile(default_conf):
        if os.access(default_conf, os.R_OK):
            return None
        return "Slurm is unavailable: /etc/slurm/slurm.conf is not readable."

    if os.path.islink(default_conf):
        try:
            target = os.readlink(default_conf)
        except OSError:
            target = ""
        if os.path.normpath(target) == os.path.normpath(session_conf):
            if (env.get("SCIDESKTOP_SLURM") or "yes") != "yes":
                return "Slurm is disabled in this session."
            return "Slurm is not running in this session."
        return "Slurm is unavailable: /etc/slurm/slurm.conf is missing or unreadable."

    return None


def http_status_for_failure(exit_code: int, error_message: str = None) -> int:
""",
    ),
    (
        """        except Exception as e:
            # Best effort; try to run with original exe
            self._serverlog.warning('Command resolution failed for %s: %s', exe, e)

        # Execute with timeout. Bound the number of concurrently running Slurm
""",
        """        except Exception as e:
            # Best effort; try to run with original exe
            self._serverlog.warning('Command resolution failed for %s: %s', exe, e)

        unavail = _slurm_unavailable_reason(commands[0])
        if unavail:
            return {"stdout": "", "stderr": unavail, "returncode": 1}

        # Execute with timeout. Bound the number of concurrently running Slurm
""",
    ),
    (
        """            if returncode != 0:
                response_message = "Failure: {} {} {}".format(self._slurm_command, job_ids, cmd_stdout)
                error_message = cmd_stderr
                if returncode == 127:
                    http_status = 503
""",
        """            if returncode != 0:
                response_message = "Failure: {} {} {}".format(self._slurm_command, job_ids, cmd_stdout)
                error_message = cmd_stderr
                if is_infra_failure(returncode, cmd_stderr):
                    http_status = 503
""",
    ),
    (
        """                resp = {
                    "success": success,
                    "responseMessage": f"{('Success' if success else 'Partial/Failure')} {self._slurm_command} {action}",
                    "errorMessage": None if success else "\\n".join(errors) if errors else "",
                    "exitCode": 0 if success else (exit_codes[0] if exit_codes else -1),
                    "data": {"requestedIds": requested, "changedIds": changed}
                }
                await self.finish(json.dumps(resp))
                return
""",
        """                resp = {
                    "success": success,
                    "responseMessage": f"{('Success' if success else 'Partial/Failure')} {self._slurm_command} {action}",
                    "errorMessage": None if success else "\\n".join(errors) if errors else "",
                    "exitCode": 0 if success else (exit_codes[0] if exit_codes else -1),
                    "data": {"requestedIds": requested, "changedIds": changed}
                }
                if not success and not changed and exit_codes and is_infra_failure(exit_codes[0], resp["errorMessage"]):
                    self.set_status(503)
                await self.finish(json.dumps(resp))
                return
""",
    ),
    (
        """            out = await self.run_command(inputPath, outputPath)
            await self.finish(json.dumps(out))
            return
""",
        """            out = await self.run_command(inputPath, outputPath)
            if not out.get("success", False) and is_infra_failure(out.get("exitCode"), out.get("errorMessage")):
                self.set_status(503)
            await self.finish(json.dumps(out))
            return
""",
    ),
    (
        """            if not data_dict.get("success", False):
                self.set_status(500 if out.get("exitCode") not in (127,) else 503)
""",
        """            if not data_dict.get("success", False):
                self.set_status(503 if is_infra_failure(out.get("exitCode"), out.get("errorMessage")) else 500)
""",
    ),
    (
        """    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
        start = time.time()
        async def _exec(cmdv, envv):
            proc = await asyncio.create_subprocess_exec(*cmdv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=envv or None)
""",
        """    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
        start = time.time()
        async def _exec(cmdv, envv):
            unavail = _slurm_unavailable_reason(cmdv[0] if cmdv else None, environ=envv)
            if unavail:
                return 1, "", unavail
            proc = await asyncio.create_subprocess_exec(*cmdv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=envv or None)
""",
    ),
]

# Legacy single-hunk constants kept for readability in callers/tests.
BEFORE, AFTER = HANDLER_EDITS[0]


def _apply_edits(path: Path, edits: list[tuple[str, str]]) -> tuple[str, bool]:
    source = path.read_text(encoding="utf-8")
    if all(source.count(after) == 1 and before not in source for before, after in edits):
        return source, False
    if any(after in source for _, after in edits):
        raise ValueError(f"{path.name}: partially patched Slurm file; reassess patch anchors")
    patched = source
    for before, after in edits:
        if patched.count(before) != 1:
            raise ValueError(f"{path.name}: Slurm patch anchor changed; reassess {before.splitlines()[0]!r}")
        patched = patched.replace(before, after, 1)
    compile(patched, str(path), "exec")
    return patched, True


def patch_handler(path: Path) -> bool:
    """Patch jupyterlab_slurm's handlers.py and sibling _common.py atomically.

    Accepts either the path to handlers.py or its parent jupyterlab_slurm
    package directory.
    """
    pkg_dir = path if path.is_dir() else path.parent
    handlers_path = pkg_dir / "handlers.py"
    common_path = pkg_dir / "_common.py"

    # Compute and validate both files before writing either one.
    patched_common, common_changed = _apply_edits(common_path, COMMON_EDITS)
    patched_handlers, handlers_changed = _apply_edits(handlers_path, HANDLER_EDITS)

    if not common_changed and not handlers_changed:
        return False
    if common_changed:
        common_path.write_text(patched_common, encoding="utf-8")
    if handlers_changed:
        handlers_path.write_text(patched_handlers, encoding="utf-8")
    return True


if __name__ == "__main__":
    patch_handler(Path(sys.argv[1]))
