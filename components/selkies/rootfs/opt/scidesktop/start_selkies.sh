#!/bin/bash
# Selkies launcher, spawned by jupyter-server-proxy on the first /desktop hit.
# Serves the web UI, signalling, video, audio and input on one port, bound to
# loopback behind the Jupyter proxy.
#
# Usage: start_selkies.sh <port> <subfolder>
#   port      allocated by jupyter-server-proxy ({port})
#   subfolder URL prefix we are proxied under; needs both slashes

set -euo pipefail

PORT="${1:?port argument required}"
SUBFOLDER="${2:-}"

. /opt/scidesktop/session.sh
export PULSE_RUNTIME_PATH="${XDG_RUNTIME_DIR}/pulse"
export PULSE_SERVER="unix:${PULSE_RUNTIME_PATH}/native"
# start_desktop.sh's log, beside the session's own: in a /tmp shared with
# other users, a log file of theirs cannot be opened.
DESKTOP_LOG="${XDG_RUNTIME_DIR}/scidesktop-desktop.log"
# The session has set its starting resources (start_desktop.sh), which
# Selkies reads at start.
session_ready() { xrdb -query 2>/dev/null | grep -q '^Xft\.dpi:'; }

# Start the session if it is not running and wait for it. Selkies starts
# while the rest of the session (IceWM, audio) comes up.
start_session() {
    local desktop_pid=
    if ! x_alive; then
        echo "[selkies] starting desktop session"
        setsid env -u SELKIES_BASIC_AUTH_PASSWORD /opt/scidesktop/start_desktop.sh </dev/null >>"${DESKTOP_LOG}" 2>&1 &
        desktop_pid=$!
    fi
    # Up to 60 s, checked often: jupyter-server-proxy re-checks readiness at
    # doubling intervals (~1.3 s, then ~2.6 s), so starting Selkies sooner
    # can save a whole interval.
    for _ in $(seq 1 1200); do
        x_alive && session_ready && break
        # It exits 0 when another caller is starting the session.
        if [ -n "${desktop_pid}" ] && ! kill -0 "${desktop_pid}" 2>/dev/null; then
            wait "${desktop_pid}" || break
            desktop_pid=
        fi
        sleep 0.05
    done
    if ! x_alive; then
        echo "[selkies] ERROR: the desktop did not start; see ${XDG_RUNTIME_DIR}/Xvfb.log and ${DESKTOP_LOG}" >&2
        return 1
    fi
}

# The pointer size at 96 DPI; Selkies scales it with the DPI it sets from the
# browser (start_desktop.sh sets the same size before any browser connects).
export SELKIES_CURSOR_SIZE="${SELKIES_CURSOR_SIZE:-24}"

# WebSocket streaming only. WebRTC sends its media over a separate UDP (or
# TURN) path to the browser, which the Jupyter proxy does not carry, and the
# sidebar's mode switch restarts the stream in the new mode for every
# connected client.
export SELKIES_MODE="${SELKIES_MODE:-websockets}"
export SELKIES_ENABLE_DUAL_MODE="${SELKIES_ENABLE_DUAL_MODE:-false}"
# Turbo off: frames are encoded as the screen changes rather than at the full
# frame rate, so a still desktop costs little CPU. The sidebar can turn it on.
export SELKIES_VIDEO_STREAMING_MODE="${SELKIES_VIDEO_STREAMING_MODE:-false}"

# jupyter-server-proxy starts this once and never again, even after it exits,
# so it stays up and keeps the desktop serving: Selkies outlives a dead X
# server, and a session whose X server dies (or a Selkies that exits) is
# replaced with a new one on the same port.
selkies_pid=
trap '[ -z "${selkies_pid}" ] || kill "${selkies_pid}" 2>/dev/null; exit 0' TERM INT HUP
start_session || exit 1
while true; do
    echo "[selkies] starting on 127.0.0.1:${PORT} under '${SUBFOLDER:-/}' for ${DISPLAY}"
    # Selkies refuses to start without a password; the Jupyter config
    # generates one per container and the proxy sends the matching header.
    selkies_args=(
        --addr=127.0.0.1
        --port="${PORT}"
        --basic-auth-user="${SELKIES_BASIC_AUTH_USER:-${NB_USER:-jovyan}}"
    )
    if [ -n "${SUBFOLDER}" ]; then
        selkies_args+=(--subfolder="${SUBFOLDER}")
    fi
    selkies "${selkies_args[@]}" &
    selkies_pid=$!
    selkies_display="${DISPLAY}"
    while kill -0 "${selkies_pid}" 2>/dev/null && x_alive && [ "${DISPLAY}" = "${selkies_display}" ]; do
        sleep 2
    done
    if kill -0 "${selkies_pid}" 2>/dev/null; then
        echo "[selkies] X server gone; restarting the desktop"
        kill "${selkies_pid}" 2>/dev/null || true
    else
        echo "[selkies] Selkies exited; restarting it" >&2
    fi
    wait "${selkies_pid}" || true
    selkies_pid=
    sleep 1
    until start_session; do sleep 5; done
done
