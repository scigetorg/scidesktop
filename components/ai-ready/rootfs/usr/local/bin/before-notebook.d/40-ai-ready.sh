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

# The proxy and services share a short socket path on a local filesystem.
AI_READY_RUNTIME=$(/opt/scidesktop/run-as-user /usr/bin/mktemp -d /tmp/ai-ready-XXXXXXXX) || exit 1
export AI_READY_RUNTIME
# Read only allowlisted NUL-delimited KEY=VALUE records from the unprivileged
# helper instead of passing its stdout to eval while this hook runs as root.
_ai_ready_env_count=0
while IFS= read -r -d '' _ai_ready_entry; do
    _ai_ready_k="${_ai_ready_entry%%=*}"
    _ai_ready_v="${_ai_ready_entry#*=}"
    if [[ "${_ai_ready_v}" == *$'\n'* || "${_ai_ready_v}" == *$'\r'* ]]; then
        echo "[ai-ready] ERROR: refusing multiline value for ${_ai_ready_k}" >&2
        exit 1
    fi
    case "${_ai_ready_k}" in
        MLFLOW_TRACKING_URI|_MLFLOW_SERVER_ARTIFACT_ROOT|PGPASSFILE|MLFLOW_EXTERNAL_URL)
            export "${_ai_ready_k}=${_ai_ready_v}"
            _ai_ready_env_count=$((_ai_ready_env_count + 1))
            ;;
        *)
            echo "[ai-ready] ERROR: unexpected env key '${_ai_ready_k}'" >&2
            exit 1
            ;;
    esac
done < <("${_ai_ready[@]}" env-null)
if [ "${_ai_ready_env_count}" -ne 4 ]; then
    echo "[ai-ready] ERROR: failed to read AI Ready environment" >&2
    exit 1
fi
unset _ai_ready_entry _ai_ready_k _ai_ready_v _ai_ready_env_count

"${_ai_ready[@]}" run </dev/null &
# The notebook server waits for this process when it exits
# (/etc/scidesktop/jupyter_server_config.d/ai-ready.py).
export AI_READY_SUPERVISOR_PID=$!
echo "[ai-ready] services starting in the background (PID ${AI_READY_SUPERVISOR_PID})"
unset _ai_ready
