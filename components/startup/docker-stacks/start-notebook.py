#!/usr/bin/env python
# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.
import os
import shlex
import shutil
import sys


def _resolve_jupyter_subcommand(subcommand: str) -> str | None:
    """Resolve `jupyter-<subcommand>` directly only for the packaged Jupyter dispatcher.

    If a user or operator places a custom `jupyter` wrapper ahead on PATH,
    return None so `jupyter <subcommand>` executes that wrapper unchanged.
    """
    if (
        not subcommand
        or subcommand.startswith("-")
        or subcommand in (".", "..")
        or os.sep in subcommand
        or (os.altsep and os.altsep in subcommand)
    ):
        return None
    jupyter_bin = shutil.which("jupyter")
    if not jupyter_bin:
        return None
    real_jupyter = os.path.realpath(jupyter_bin)
    packaged_path = "/opt/conda/bin/jupyter"
    if not os.path.exists(packaged_path) or real_jupyter != os.path.realpath(packaged_path):
        return None
    target = f"jupyter-{subcommand}"
    real_dir = os.path.dirname(real_jupyter)
    link_dir = os.path.dirname(os.path.abspath(jupyter_bin))
    for directory in (real_dir, link_dir):
        candidate = os.path.join(directory, target)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


# If we are in a JupyterHub, we pass on to `start-singleuser.py` instead so it does the right thing
if "JUPYTERHUB_API_TOKEN" in os.environ:
    print(
        "WARNING: using start-singleuser.py instead of start-notebook.py to start a server associated with JupyterHub.",
        flush=True,
    )
    command = ["/usr/local/bin/start-singleuser.py"] + sys.argv[1:]
    os.execvp(command[0], command)


# Entrypoint is start.sh
restartable = os.environ.get("RESTARTABLE") == "yes"
command = ["run-one-constantly"] if restartable else []

# We always launch a jupyter subcommand from this script
command.append("jupyter")

# Launch the configured subcommand.
# Note that this should be a single string, so we don't split it.
# We default to `lab`.
jupyter_command = os.environ.get("DOCKER_STACKS_JUPYTER_CMD", "lab")
command.append(jupyter_command)

# Append any optional NOTEBOOK_ARGS we were passed in.
# This is supposed to be multiple args passed on to the notebook command,
# so we split it correctly with shlex
extra_args: list[str] = []
if "NOTEBOOK_ARGS" in os.environ:
    extra_args += shlex.split(os.environ["NOTEBOOK_ARGS"])

# Pass through any other args we were passed on the command line
extra_args += sys.argv[1:]
command += extra_args

# Execute the command!
print("Executing: " + " ".join(command), flush=True)
if not restartable:
    direct = _resolve_jupyter_subcommand(jupyter_command)
    if direct is not None:
        os.execvp(direct, [direct, *extra_args])
os.execvp(command[0], command)
