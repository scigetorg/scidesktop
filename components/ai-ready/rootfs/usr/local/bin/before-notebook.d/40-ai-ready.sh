#!/bin/bash
# Starts the AI Ready services (PostgreSQL, MLflow, Airflow) beside the
# notebook server and tells notebooks where MLflow is. start.sh sources this
# file, so the exports reach Jupyter, its kernels and its terminals.
#
# The services run under a supervisor (ai_ready_services.py) that stays in
# this shell's process group: when the container stops, tini signals the
# group and the supervisor shuts the services down in order.

# Isolated mode (-I): the notebook user's site directory and PYTHON*
# variables are ignored, so no user code runs in the supervisor, as root
# when NB_UID is 0.
_ai_ready=(/opt/scidesktop/run-as-user /opt/ai-ready/env/bin/python -I /opt/ai-ready/lib/ai_ready_services.py)

# The supervisor owns these values; nothing is repeated here. It prints
# NAME=value lines as the notebook user, and only the listed names are
# exported: this shell may be root, so the output is never run as code.
while IFS= read -r _ai_ready_line; do
    _ai_ready_name="${_ai_ready_line%%=*}"
    case "${_ai_ready_name}" in
        MLFLOW_TRACKING_URI|MLFLOW_EXTERNAL_URL) export "${_ai_ready_name}=${_ai_ready_line#*=}" ;;
    esac
done < <("${_ai_ready[@]}" env)

"${_ai_ready[@]}" run </dev/null &
# The notebook server waits for this process when it exits
# (/etc/scidesktop/jupyter_server_config.d/ai-ready.py).
export AI_READY_SUPERVISOR_PID=$!
echo "[ai-ready] services starting in the background (PID ${AI_READY_SUPERVISOR_PID})"
unset _ai_ready _ai_ready_line _ai_ready_name
