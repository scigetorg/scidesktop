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

- `start.sh`: replaced `sudo` privilege-drop and `GRANT_SUDO` with
  `setpriv --no-new-privs --inh-caps -all [--bounding-set -all]` so the OS
  layer does not ship SUID `sudo`; use `bash -p` and scrub `LD_PRELOAD`/
  `LD_LIBRARY_PATH` while root, never let `_START_SH_EXECUTED=1` bypass the
  root privilege drop, validate `NB_USER`/`NB_UID`/`NB_GID`/`NB_GROUP`, and
  validate `CHOWN_*_OPTS`/`CHOWN_EXTRA` without glob expansion.
- `docker_healthcheck.py`: select Jupyter Server's `jpserver-<pid>.json`
  runtime record so the API probe ignores the MCP extension's auxiliary record,
  refuse running as root when `NB_USER != root`, and pass `PYTHONNOUSERSITE=1`
  to the `jupyter --runtime-dir` probe.
- `jupyter_server_config.py`: apply a temporary `0o077` umask around `GEN_CERT`
  `openssl req` so the private key is never briefly world-readable.

To update: copy the same files from a newer commit, update the commit above,
and run `docker buildx bake startup-test` and the smoke test.
