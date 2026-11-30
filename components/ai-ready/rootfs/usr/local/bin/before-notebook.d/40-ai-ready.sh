#!/bin/bash
# Starts the AI Ready services (PostgreSQL, MLflow, Airflow) beside the
# notebook server and tells notebooks where MLflow is. start.sh sources this
# file, so the exports reach Jupyter, its kernels and its terminals.
#
# The services run under a supervisor (ai_ready_services.py) that stays in
# this shell's process group: when the container stops, tini signals the
# group and the supervisor shuts the services down in order.

# Isolated mode (-I): no user site directory or PYTHON* variables, so no
# notebook user code runs while this hook is root.
_ai_ready=(/opt/scidesktop/run-as-user /opt/ai-ready/env/bin/python -I /opt/ai-ready/lib/ai_ready_services.py)

# The supervisor owns these values; nothing is repeated here.
eval "$("${_ai_ready[@]}" env)"

"${_ai_ready[@]}" run </dev/null &
# The notebook server waits for this process when it exits
# (/etc/scidesktop/jupyter_server_config.d/ai-ready.py).
export AI_READY_SUPERVISOR_PID=$!
echo "[ai-ready] services starting in the background (PID ${AI_READY_SUPERVISOR_PID})"
unset _ai_ready
