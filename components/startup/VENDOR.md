# Vendored from jupyter/docker-stacks

Source: https://github.com/jupyter/docker-stacks
Commit: 660dc22b671e02e765273c9f8931588b4a00f263 (2026-11-10)
Licence: BSD-3-Clause, see docker-stacks/LICENSE.md

Files in `docker-stacks/` are copied unchanged from:

- `images/docker-stacks-foundation/`: `_docker_stacks_log.sh`, `start.sh`,
  `run-hooks.sh`, `fix-permissions`
- `images/base-notebook/`: `start-notebook.py`, `start-notebook.sh`,
  `start-singleuser.py`, `start-singleuser.sh`, `docker_healthcheck.py`,
  `jupyter_server_config.py`

Not vendored: `10activate-conda-env.sh`. The image ships its own
`before-notebook.d` hook instead (each component's `rootfs/`).

Local changes, if any, are made in separate commits after the unchanged copy
so `git log -p components/startup/docker-stacks` shows each one:

- `_docker_stacks_log.sh`: format timestamps with Bash's built-in
  `printf '%(...)T'` instead of forking `date` on every log line.
- `start.sh`: replaced `sudo` privilege-drop and `GRANT_SUDO` with
  `setpriv --no-new-privs --inh-caps -all [--bounding-set -all]` so the OS
  layer does not ship SUID `sudo`; use `bash -p`, strip `BASH_FUNC_*` and
  scrub dynamic-linker/shell overrides while root (restoring them only after
  `setpriv` drops privileges), never let `_START_SH_EXECUTED=1` bypass the
  root privilege drop, read `/proc/self/status` and `getent passwd` in Bash to
  avoid extra forks, validate `NB_USER`/`NB_UID`/`NB_GID`/`NB_GROUP` (also in
  the foreign-UID `/etc/passwd` path), validate `JUPYTER_ENV_VARS_TO_UNSET` and
  `CHOWN_*_OPTS`/`CHOWN_EXTRA` without glob expansion, enforce `-h`/`-P` on
  recursive `chown`, and propagate `usermod` errors.
- `start-notebook.py`: resolve and exec a sibling `jupyter-<cmd>` binary
  directly when `RESTARTABLE != yes` and `jupyter` on `PATH` resolves to the
  packaged `/opt/conda/bin/jupyter` dispatcher (falling back to `jupyter <cmd>`
  for custom wrappers, virtualenvs, or missing siblings).
- `docker_healthcheck.py`: resolve `jupyter_runtime_dir()` in-process (after
  normalizing `$HOME`), probe numeric `jpserver-<pid>.json` records (live PIDs
  and newest first) with stdlib `urllib.request`, URL-quoted paths, and bounded
  timeouts so the API probe ignores MCP's auxiliary record and stale crashed
  records, preserve custom/foreign-UID `$HOME`, and refuse running as root when
  `NB_USER != root`.
- `jupyter_server_config.py`: write `GEN_CERT`'s `openssl.cnf` in
  `jupyter_data_dir()` (passed via `-config`) and apply a temporary `0o077`
  umask around `openssl req` so the private key is never briefly world-readable.

To update: copy the same files from a newer commit, update the commit above,
and run `docker buildx bake startup-test` and the smoke test.
