# The running desktop session, for start_desktop.sh and start_selkies.sh to
# source. desktop_app.py does the same in Python.

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}"
mkdir -p "${XDG_RUNTIME_DIR}"
# IceWM runs commands from its configuration there, applications take their
# environment from it, and the logs are appended to: refuse a folder, or a link
# to one, that someone else made in a shared /tmp.
if [ "$(stat -c %u "${XDG_RUNTIME_DIR}")" != "$(id -u)" ] || [ ! -O "${XDG_RUNTIME_DIR}" ] \
    || ! chmod 700 "${XDG_RUNTIME_DIR}"; then
    echo "[desktop] ERROR: ${XDG_RUNTIME_DIR} is not ours" >&2
    exit 1
fi

# The display the session runs on and the PID of its Xvfb, which
# start_desktop.sh records.
DISPLAY_FILE="${XDG_RUNTIME_DIR}/display"

# Sets DISPLAY to the session's, if the Xvfb recorded for it still runs and
# answers. That process holds the display's sockets, so it is the one that
# answers. A server on DISPLAY without a record can be another user's, and a
# record can outlive its server (a container restart, a killed job).
x_alive() {
    local display pid exe arg
    { read -r display pid <"${DISPLAY_FILE}"; } 2>/dev/null || return 1
    [[ "${display} ${pid}" =~ ^:[0-9]+\ [0-9]+$ ]] && [ -O "/proc/${pid}" ] || return 1
    { IFS= read -r -d '' exe && IFS= read -r -d '' arg; } 2>/dev/null <"/proc/${pid}/cmdline" || return 1
    [ "${exe}" = /usr/bin/Xvfb ] && [ "${arg}" = "${display}" ] || return 1
    export DISPLAY="${display}"
    xrdb -query >/dev/null 2>&1
}
