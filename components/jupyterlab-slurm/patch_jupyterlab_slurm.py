#!/usr/bin/env python3
"""Patch NERSC/jupyterlab-slurm 4.1.0 for scidesktop single-user sessions.

Upstream issue tracker: https://github.com/NERSC/jupyterlab-slurm/issues
(No open upstream issue or PR currently tracks either hunk; checked against
NERSC/jupyterlab-slurm v4.1.0.)

1. Process identity (`scidesktop-slurm-process-identity`):
   JupyterHub logins and token-generated Jupyter identities need not be Unix
   accounts. Slurm executes as the server's effective UID, so UserFetchHandler
   resolves that OS account instead (with numeric UID fallback when /etc/passwd
   has no entry under foreign-UID HPC starts). Drop this hunk once upstream
   supports resolving the Slurm subprocess OS identity in single-user Hub
   deployments.

2. Disabled and unavailable Slurm handling (`scidesktop-slurm-unavailable-check`):
   - Explicit missing, unreadable, or empty `SLURM_CONF` (including
     `SLURM_CONF=""`) causes Slurm 25.11 to block for 60 s per command in
     `s_p_parse_file` retries. Short-circuit local `/opt/slurm/bin/*` calls
     before spawning when `SLURM_CONF` is set and unreadable (or when a
     regular `/etc/slurm/slurm.conf` is unreadable), while never blocking
     configless clusters (`SLURM_CONF_SERVER` or DNS SRV on the stock dangling
     `/etc/slurm/slurm.conf` symlink) or custom wrappers outside
     `/opt/slurm/bin/`.
   - Translate Slurm's raw `"Could not establish a configuration source"` DNS
     SRV error into a concise session-aware message and classify config/timeout/
     controller outages via `is_infra_failure` (without masking internal
     unhandled exceptions with `exitCode == -1` as 503).
   - Map outages to HTTP 503 in `SqueueHandler`, `SbatchHandler`, and
     `JobDetailsHandler` (preserving a `scontrol` outage across the `sacct`
     fallback when `AccountingStorageType=accounting_storage/none`), while
     keeping HTTP 200 with `success: false` and `errorMessage` on `scancel` and
     `scontrol` actions so the Queue tab's toast shows the message.
   Drop this hunk once upstream handles these outage cases natively.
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
    "command timed out",
    "unable to process configuration file",
    "could not establish a configuration source",
    "slurm is disabled in this session",
    "slurm is not running in this session",
    "slurm is unavailable:",
)
""",
    ),
    (
        """    if rc in (127, -1):
        return True
""",
        """    if rc == 127:
        return True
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


def _session_slurm_message(env, default_conf, session_conf):
    if os.path.islink(default_conf) and not os.path.isfile(default_conf):
        try:
            target = os.readlink(default_conf)
        except OSError:
            target = ""
        if os.path.normpath(target) == os.path.normpath(session_conf):
            if (env.get("SCIDESKTOP_SLURM") or "yes") != "yes":
                return "Slurm is disabled in this session."
            return "Slurm is not running in this session."
    return None


def _is_local_slurm_binary(exe, env, bin_prefix):
    if not exe:
        return False
    resolved = exe if os.path.isabs(exe) else shutil.which(exe, path=env.get("PATH"))
    if not resolved:
        return False
    try:
        real_exe = os.path.realpath(resolved)
        real_prefix = os.path.realpath(bin_prefix).rstrip(os.sep) + os.sep
    except OSError:
        return False
    return real_exe.startswith(real_prefix)


def _slurm_unavailable_reason(
    exe,
    environ=None,
    default_conf=None,
    session_conf=None,
    bin_prefix=None,
):
    \"\"\"Short-circuit local /opt/slurm/bin/* calls that would hang 60 s in
    Slurm's s_p_parse_file retry loop on an explicit unreadable/empty
    SLURM_CONF (or an unreadable regular /etc/slurm/slurm.conf), while leaving
    configless clusters (SLURM_CONF_SERVER or DNS SRV) and custom site
    wrappers free to execute.\"\"\"
    env = os.environ if environ is None else environ
    default_conf = _SCIDESKTOP_DEFAULT_SLURM_CONF if default_conf is None else default_conf
    session_conf = _SCIDESKTOP_SESSION_SLURM_CONF if session_conf is None else session_conf
    bin_prefix = _SCIDESKTOP_SLURM_BIN_PREFIX if bin_prefix is None else bin_prefix
    if not _is_local_slurm_binary(exe, env, bin_prefix):
        return None

    if "SLURM_CONF" in env:
        slurm_conf = (env.get("SLURM_CONF") or "").strip()
        if slurm_conf and os.path.isfile(slurm_conf) and os.access(slurm_conf, os.R_OK):
            return None
        if slurm_conf and os.path.normpath(slurm_conf) == os.path.normpath(default_conf):
            session_msg = _session_slurm_message(env, default_conf, session_conf)
            if session_msg:
                return session_msg
        return "Slurm is unavailable: the configured SLURM_CONF file is missing or unreadable."

    if os.path.isfile(default_conf) and not os.access(default_conf, os.R_OK):
        return "Slurm is unavailable: /etc/slurm/slurm.conf is not readable."

    return None


def _friendly_slurm_error(
    err,
    exe=None,
    environ=None,
    default_conf=None,
    session_conf=None,
    bin_prefix=None,
):
    \"\"\"Replace Slurm's raw configless DNS SRV failure with a concise
    session-aware message for local /opt/slurm/bin/* commands.\"\"\"
    if not err or "could not establish a configuration source" not in err.lower():
        return err
    env = os.environ if environ is None else environ
    default_conf = _SCIDESKTOP_DEFAULT_SLURM_CONF if default_conf is None else default_conf
    session_conf = _SCIDESKTOP_SESSION_SLURM_CONF if session_conf is None else session_conf
    bin_prefix = _SCIDESKTOP_SLURM_BIN_PREFIX if bin_prefix is None else bin_prefix
    if exe is not None and not _is_local_slurm_binary(exe, env, bin_prefix):
        return err
    if (env.get("SLURM_CONF_SERVER") or "").strip():
        return "Slurm is unavailable: could not fetch configuration from SLURM_CONF_SERVER."
    session_msg = _session_slurm_message(env, default_conf, session_conf)
    if session_msg:
        return session_msg
    return "Slurm is unavailable: no Slurm configuration was found."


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
        """        return {
            "stdout": stdout.decode(errors='replace').strip(),
            "stderr": stderr.decode(errors='replace').strip(),
            "returncode": proc.returncode
        }
""",
        """        stderr_text = stderr.decode(errors='replace').strip()
        if proc.returncode != 0:
            stderr_text = _friendly_slurm_error(stderr_text, exe=commands[0])
        return {
            "stdout": stdout.decode(errors='replace').strip(),
            "stderr": stderr_text,
            "returncode": proc.returncode
        }
""",
    ),
    (
        """            out = await self.run_command(inputPath, outputPath)
            await self.finish(json.dumps(out))
            return
""",
        """            out = await self.run_command(inputPath, outputPath)
            if not out.get("success", False):
                if is_infra_failure(out.get("exitCode"), out.get("errorMessage")):
                    self.set_status(503)
                elif out.get("exitCode") == -1:
                    self.set_status(500)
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
        """                # the frontend's Job History view.
                if is_infra_failure(out.get("exitCode"), out.get("errorMessage")):
                    self.set_status(503)
            await self.finish(json.dumps(out))
""",
        """                # the frontend's Job History view.
                if is_infra_failure(out.get("exitCode"), out.get("errorMessage")):
                    self.set_status(503)
                elif out.get("exitCode") == -1:
                    self.set_status(500)
            await self.finish(json.dumps(out))
""",
    ),
    (
        """    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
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
""",
        """    async def _run_with_hooks(self, command_name: str, argv: list, env: dict, context: dict):
        start = time.time()
        async def _exec(cmdv, envv):
            unavail = _slurm_unavailable_reason(cmdv[0] if cmdv else None, environ=envv)
            if unavail:
                return 1, "", unavail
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
            err_text = err_b.decode(errors='replace')
            if proc.returncode != 0:
                err_text = _friendly_slurm_error(err_text, exe=cmdv[0] if cmdv else None, environ=envv)
            return proc.returncode, out_b.decode(errors='replace'), err_text
""",
    ),
    (
        """            else:
                # Fallback to sacct for completed jobs
                source = 'sacct'
""",
        """            else:
                scontrol_infra = (rc, err) if self._is_infra_failure(rc, err) else None
                # Fallback to sacct for completed jobs
                source = 'sacct'
""",
    ),
    (
        """                else:
                    if self._is_infra_failure(rc, err):
                        # A genuinely missing job and an unreachable
""",
        """                else:
                    if not self._is_infra_failure(rc, err) and scontrol_infra is not None:
                        rc, err = scontrol_infra
                    if self._is_infra_failure(rc, err):
                        # A genuinely missing job and an unreachable
""",
    ),
]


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
