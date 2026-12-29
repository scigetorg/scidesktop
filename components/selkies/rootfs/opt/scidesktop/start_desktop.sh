#!/bin/bash
# Bring up the desktop session: Xvfb, IceWM, PipeWire. IceWM gives a taskbar
# and maximised applications (settings in /etc/X11/icewm).
# Called by start_selkies.sh on first use, not at container boot.

. /opt/scidesktop/session.sh

# One session per container. Selkies and Applications both start it on
# demand; a second caller exits while this script holds the lock, after
# waiting briefly for an ending session's script to let go. The session's
# processes start without it (9>&-), so the lock goes with the script, which
# lives as long as the X server.
exec 9>"${XDG_RUNTIME_DIR}/desktop.lock"
flock -w 5 9 || { echo "[desktop] session already starting"; exit 0; }

# The first choice of display. Where users share /tmp (Apptainer on a shared
# node) it can be another user's.
preferred="${DISPLAY:-:20}"
preferred="${preferred#*:}"
preferred="${preferred%%.*}"
[[ "${preferred}" =~ ^[0-9]+$ ]] || preferred=20

# The session ends with its X server: stop what is left of it (audio, the DPI
# watcher) so the next caller starts a whole new one. Callers start this
# script in its own process group (setsid).
cookie_added=
end_session() {
    trap - EXIT
    [ -z "${cookie_added}" ] || xauth -q remove "${DISPLAY}" 2>/dev/null
    kill -- -$$ 2>/dev/null
}
trap end_session EXIT
trap 'exit 1' TERM INT HUP

# Whether display number $1 can be ours. Someone else's socket or lock file
# marks it in use, and so does a server that listens on either of its names: it
# can be another session of ours. What is left of ours is from a container
# restart, after which the lock's PID can be another process, which Xvfb would
# take for a running server.
display_free() {
    local file sock="/tmp/.X11-unix/X$1" lock="/tmp/.X$1-lock" pid=
    for file in "${sock}" "${lock}"; do
        [ ! -e "${file}" ] || [ -O "${file}" ] || return 1
    done
    ! grep -q "/tmp/\.X11-unix/X$1\$" /proc/net/unix || return 1
    { read -r pid <"${lock}"; } 2>/dev/null
    [ "$(cat "/proc/${pid:-none}/comm" 2>/dev/null)" = Xvfb ] || rm -f "${sock}" "${lock}"
}

# Adds the cookie on stdin to an authority file (xauth's options in $@), so it
# is never an argument: other users on a shared node can read those.
add_cookie() { xauth -q "$@" source -; }

# Starts Xvfb on display number $1 with a new cookie, which the server's own
# authority file holds alone, and waits up to 30 s, checked often: the desktop
# route waits on this. Clients present the cookie from the user's authority
# file (XAUTHORITY, default ~/.Xauthority), which applications in sciget
# containers reach through the home folder. The server admits no other client.
# Returns 1 when Xvfb exits (another server holds the display), 2 when no other
# display would do better.
# Oversized screen leaves room for client-driven resize. The abstract socket
# listens beside the socket file: clients try it first, and a name left free
# could be taken by another user's server.
xvfb_pid=
start_xvfb() {
    local entry server_auth="${XDG_RUNTIME_DIR}/Xvfb.auth" ready="${XDG_RUNTIME_DIR}/Xvfb.ready"
    export DISPLAY=":$1"
    entry="add ${DISPLAY} . $(mcookie)"
    rm -f "${server_auth}"
    (umask 077 && : >"${server_auth}") && add_cookie -f "${server_auth}" <<<"${entry}" || return 2
    if ! add_cookie <<<"${entry}"; then
        echo "[desktop] ERROR: cannot write the display's cookie to ${XAUTHORITY:-${HOME}/.Xauthority}" >&2
        return 2
    fi
    cookie_added=1
    : >"${ready}"
    /usr/bin/Xvfb "${DISPLAY}" -displayfd 8 -screen 0 "${SCIDESKTOP_XVFB_SCREEN:-8192x4096x24}" \
        +extension COMPOSITE +extension DAMAGE +extension GLX \
        +extension RANDR +extension RENDER +extension MIT-SHM \
        +extension XFIXES +extension XTEST \
        +iglx +render -nolisten tcp -noreset -s 0 -dpms \
        -auth "${server_auth}" 8>"${ready}" >"${XDG_RUNTIME_DIR}/Xvfb.log" 2>&1 9>&- &
    xvfb_pid=$!
    local status=2
    for _ in $(seq 1 600); do
        if [ -s "${ready}" ]; then
            echo "${DISPLAY} ${xvfb_pid}" >"${DISPLAY_FILE}"
            return 0
        fi
        kill -0 "${xvfb_pid}" 2>/dev/null || { status=1; break; }
        sleep 0.05
    done
    kill "${xvfb_pid}" 2>/dev/null
    wait "${xvfb_pid}" 2>/dev/null
    xvfb_pid=
    xauth -q remove "${DISPLAY}" 2>/dev/null
    cookie_added=
    return "${status}"
}

if ! x_alive; then
    # A container restart kills the session without cleanup. Its audio sockets
    # would pass the PipeWire wait below before PipeWire listens.
    rm -rf "${DISPLAY_FILE}" "${XDG_RUNTIME_DIR}/desktop.env" \
        "${XDG_RUNTIME_DIR}"/pipewire-0* "${XDG_RUNTIME_DIR}/pulse"
    # The preferred display, else the first free one from :20 to :59 (voxl
    # takes :60 to :99).
    for num in "${preferred}" $(seq 20 59 | grep -vx "${preferred}"); do
        display_free "${num}" || continue
        start_xvfb "${num}"
        [ $? -eq 1 ] || break
    done
fi

if ! x_alive; then
    echo "[desktop] ERROR: X server did not start; see ${XDG_RUNTIME_DIR}/Xvfb.log" >&2
    exit 1
fi
echo "[desktop] Xvfb ready on ${DISPLAY}"

# Without a size, Xcursor scales the pointer to the screen height (1/48), so
# the oversized virtual screen gets a 96 px pointer. As a server resource it
# applies to every client, including applications in containers; Selkies
# scales it with the DPI (SELKIES_CURSOR_SIZE in start_selkies.sh).
# Xft.dpi starts at 96 too: Selkies reads the server's resources before the
# DPI an earlier session saved in ~/.Xresources, then sets the browser's.
# start_selkies.sh waits for these before starting Selkies.
printf '%s\n' 'Xcursor.size: 24' 'Xft.dpi: 96' | xrdb -merge

# One D-Bus session for the desktop and the audio stack. Without an address in
# its environment PipeWire auto-launches its own bus through the X server,
# which can stall it for seconds and leave WirePlumber unable to connect.
eval "$(/usr/bin/dbus-launch --sh-syntax --exit-with-x11 9>&-)"
export DBUS_SESSION_BUS_ADDRESS
# GTK applications take their DPI from XSETTINGS. Selkies rewrites
# ~/.xsettingsd with the browser's DPI and signals xsettingsd; start at 96 DPI
# like the X resources, so a DPI left by an earlier session does not apply.
xsettings="${HOME}/.xsettingsd"
{ grep -v '^Xft/DPI[[:space:]]' "${xsettings}" 2>/dev/null; printf 'Xft/DPI %d\n' $((96 * 1024)); } \
    >"${xsettings}.tmp" && mv -f "${xsettings}.tmp" "${xsettings}"
xsettingsd >"${XDG_RUNTIME_DIR}/xsettingsd.log" 2>&1 9>&- &

# Paint a subtle dark-slate root background before IceWM starts so fresh
# sessions do not open onto a pitch-black void. Runs before icewm-session so
# user ~/.icewm/startup wallpaper scripts still win, and yields to icewmbg when
# the user set DesktopBackgroundImage in their own IceWM config.
apply_desktop_background

# IceWM's pixel sizes follow the DPI Selkies sets from the browser: its
# configuration comes from a runtime folder that desktop_scale.py rewrites.
export ICEWM_PRIVCFG="${XDG_RUNTIME_DIR}/icewm"
/opt/selkies/bin/python /opt/scidesktop/desktop_scale.py setup
# Without icewmbg unless the user configured a custom wallpaper: painting the
# oversized screen's background delays Selkies' start by about 0.5 s.
icewm_session_args=(--nobg)
if icewm_user_has_bg_image; then
    icewm_session_args=()
fi
/usr/bin/icewm-session "${icewm_session_args[@]}" >"${XDG_RUNTIME_DIR}/icewm.log" 2>&1 9>&- &
/opt/selkies/bin/python /opt/scidesktop/desktop_scale.py watch >"${XDG_RUNTIME_DIR}/desktop-scale.log" 2>&1 9>&- &
echo "[desktop] IceWM session started"

# PulseAudio compatibility: selkies captures the monitor source.
export PIPEWIRE_RUNTIME_DIR="${XDG_RUNTIME_DIR}"
export PULSE_RUNTIME_PATH="${XDG_RUNTIME_DIR}/pulse"
export PULSE_SERVER="unix:${PULSE_RUNTIME_PATH}/native"
mkdir -p "${PULSE_RUNTIME_PATH}"

# The session's bus and audio server, for applications started from outside
# the session (desktop_app.py).
printf '%s\n' "DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS}" \
    "PULSE_SERVER=${PULSE_SERVER}" >"${XDG_RUNTIME_DIR}/desktop.env"

# Audio: PipeWire first; once its socket exists, the session manager and the
# PulseAudio server (which Selkies captures from) start together.
pipewire >"${XDG_RUNTIME_DIR}/pipewire.log" 2>&1 9>&- &
for _ in $(seq 1 100); do
    [ -S "${PIPEWIRE_RUNTIME_DIR}/pipewire-0" ] && break
    sleep 0.02
done
[ -S "${PIPEWIRE_RUNTIME_DIR}/pipewire-0" ] || echo "[desktop] WARNING: PipeWire socket not up after 2 s; see ${XDG_RUNTIME_DIR}/pipewire.log" >&2
wireplumber >"${XDG_RUNTIME_DIR}/wireplumber.log" 2>&1 9>&- &
pipewire-pulse >"${XDG_RUNTIME_DIR}/pipewire-pulse.log" 2>&1 9>&- &
echo "[desktop] PipeWire started"

# Hold the lock while the X server runs (one from an earlier session that
# outlived its script is watched instead).
if [ -n "${xvfb_pid}" ]; then
    wait "${xvfb_pid}"
else
    while x_alive; do sleep 5; done
fi
echo "[desktop] X server gone; ending the session"
