#!/usr/bin/env bash
# Stream a private IceWM desktop to the browser with voxl.
#
# Jupyter Server Proxy starts this script with a free loopback port and the
# per-launch token in VOXL_PASSWORD; it sends the same token as a Bearer header
# on every proxied request, so other users on a shared host cannot reach the
# stream without it.
#
# The desktop is a dedicated Xvfb started with -shmem, so voxl reads the
# framebuffer in place instead of copying it out through the X server. Our
# built Xvfb creates that segment with mode 0600, and scidesktop-shm-private
# verifies it is 0600 with a single attachment before streaming it.
set -euo pipefail

port="${1:?usage: voxl.sh PORT}"
if [ -z "${VOXL_PASSWORD:-}" ]; then
    echo "[ERROR] VOXL_PASSWORD is empty; start voxl through Jupyter Server Proxy." >&2
    exit 1
fi

# Desktop pixels per CSS pixel of the viewer's window. voxl's own default of 1.5
# assumes a session drawn at 144 DPI; IceWM draws at 96 DPI, so 1 shows
# applications at the browser's size. A viewer can override it with ?scale= in
# the page URL.
resize_scale="${SCIDESKTOP_VOXL_RESIZE_SCALE:-1}"
if ! [[ "${resize_scale}" =~ ^[0-9]*\.?[0-9]+$ && "${resize_scale}" =~ [1-9] ]]; then
    echo "[ERROR] SCIDESKTOP_VOXL_RESIZE_SCALE must be a positive number such as 1 or 2, not '${resize_scale}'." >&2
    exit 1
fi
# voxl lowers the resolution to fit the viewer; RandR cannot grow an Xvfb
# screen beyond the size it started with.
screen_size="${SCIDESKTOP_VOXL_SCREEN_SIZE:-3840x2160}"
if ! [[ "${screen_size}" =~ ^[1-9][0-9]*x[1-9][0-9]*$ ]]; then
    echo "[ERROR] SCIDESKTOP_VOXL_SCREEN_SIZE must be WIDTHxHEIGHT such as 3840x2160, not '${screen_size}'." >&2
    exit 1
fi

voxl_bin="${SCIDESKTOP_VOXL_BIN:-/opt/voxl/bin/voxl}"
# Built with voxl's XTEST scroll-axis patch, so scrolling is smooth.
xvfb_bin="${SCIDESKTOP_VOXL_XVFB_BIN:-/opt/voxl/libexec/Xvfb}"
shm_private_bin="${SCIDESKTOP_VOXL_SHM_PRIVATE_BIN:-/opt/voxl/bin/scidesktop-shm-private}"
xauth_bin="${SCIDESKTOP_VOXL_XAUTH_BIN:-/opt/voxl/bin/xauth}"
if [ ! -x "${xauth_bin}" ]; then
    xauth_bin="$(command -v xauth || true)"
fi
if [ -z "${xauth_bin}" ] || [ ! -x "${xauth_bin}" ]; then
    echo "[ERROR] xauth not found at /opt/voxl/bin/xauth or on PATH" >&2
    exit 1
fi

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}"
(umask 077 && mkdir -p "${XDG_RUNTIME_DIR}")
if [ -L "${XDG_RUNTIME_DIR}" ] || [ ! -d "${XDG_RUNTIME_DIR}" ] \
    || [ "$(stat -c %u "${XDG_RUNTIME_DIR}")" != "$(id -u)" ] \
    || [ ! -O "${XDG_RUNTIME_DIR}" ] || ! chmod 700 "${XDG_RUNTIME_DIR}"; then
    echo "[ERROR] ${XDG_RUNTIME_DIR} is not a directory owned by uid $(id -u)" >&2
    exit 1
fi
# Isolate per-launch state and Xauthority so overlapping voxl launches never
# overwrite each other's displayfd, logs, or X11 cookies.
state_dir="$(mktemp -d "${XDG_RUNTIME_DIR}/voxl.XXXXXX")"
chmod 0700 "${state_dir}"
xauthority="${state_dir}/Xauthority"
export XAUTHORITY="${xauthority}"

display_num=""
framebuffer_ids=""
xvfb_pid=""
session_pid=""
voxl_pid=""
cleanup() {
    if [ -n "${voxl_pid}" ]; then
        kill "${voxl_pid}" 2>/dev/null || true
        wait "${voxl_pid}" 2>/dev/null || true
    fi
    if [ -n "${session_pid}" ]; then
        kill -- "-${session_pid}" 2>/dev/null || true
        (
            trap - EXIT TERM INT HUP
            sleep 5
            kill -KILL -- "-${session_pid}" 2>/dev/null || true
        ) &
        local session_watchdog_pid
        session_watchdog_pid=$!
        wait "${session_pid}" 2>/dev/null || true
        kill "${session_watchdog_pid}" 2>/dev/null || true
        wait "${session_watchdog_pid}" 2>/dev/null || true
    fi
    if [ -n "${xvfb_pid}" ]; then
        kill "${xvfb_pid}" 2>/dev/null || true
        wait "${xvfb_pid}" 2>/dev/null || true
    fi
    # Xvfb leaves its -shmem segment behind when it exits.
    local shmid
    for shmid in ${framebuffer_ids}; do
        ipcrm -m "${shmid}" 2>/dev/null || true
    done
    if [ -n "${display_num}" ]; then
        "${xauth_bin}" remove ":${display_num}" >/dev/null 2>&1 || true
    fi
    if [ -n "${state_dir:-}" ] && [ -d "${state_dir}" ]; then
        rm -rf "${state_dir}"
    fi
}
trap cleanup EXIT
trap 'exit 143' TERM INT HUP

start_xvfb() {
    local candidate="$1"
    local ready_file="${state_dir}/xvfb.displayfd"
    : >"${ready_file}" || return 1
    # Feed the cookie on stdin under umask 077 so it never appears in /proc/<pid>/cmdline.
    (umask 077 && printf 'add :%s . %s\n' "${candidate}" "$(mcookie)" | "${xauth_bin}" -q source -) || return 1
    env -u VOXL_PASSWORD "${xvfb_bin}" ":${candidate}" -displayfd 3 -shmem -screen 0 "${screen_size}x24" \
        +extension COMPOSITE +extension DAMAGE +extension GLX \
        +extension RANDR +extension RENDER +extension MIT-SHM \
        +extension XFIXES +extension XTEST \
        +iglx +render -nolisten tcp -noreset -s 0 -dpms \
        -auth "${xauthority}" 3>"${ready_file}" >"${state_dir}/xvfb.log" 2>&1 &
    xvfb_pid=$!
    display_num="${candidate}"
    local _
    for _ in $(seq 1 100); do
        if [ "$(tr -d '[:space:]' <"${ready_file}")" = "${candidate}" ]; then
            return 0
        fi
        if ! kill -0 "${xvfb_pid}" 2>/dev/null; then
            wait "${xvfb_pid}" 2>/dev/null || true
            xvfb_pid=""
            "${xauth_bin}" remove ":${candidate}" >/dev/null 2>&1 || true
            display_num=""
            return 1
        fi
        sleep 0.1
    done
    echo "[ERROR] Xvfb on :${candidate} did not answer within 10 seconds." >&2
    cat "${state_dir}/xvfb.log" >&2 || true
    exit 1
}

# Selkies defaults to :20; voxl keeps to :60..:99 so both desktops can run side by side.
for candidate in $(seq 60 99); do
    if [ -e "/tmp/.X11-unix/X${candidate}" ] || [ -e "/tmp/.X${candidate}-lock" ]; then
        continue
    fi
    if [ -r /proc/net/unix ] && grep -q "/tmp/\\.X11-unix/X${candidate}\$" /proc/net/unix 2>/dev/null; then
        continue
    fi
    if start_xvfb "${candidate}"; then
        break
    fi
done
if [ -z "${display_num}" ]; then
    echo "[ERROR] Could not start an X display for voxl (tried :60 to :99)." >&2
    cat "${state_dir}/xvfb.log" >&2 || true
    exit 1
fi

framebuffer_ids="$(awk -v pid="${xvfb_pid}" -v uid="$(id -u)" \
    'NR > 1 && $5 == pid && $8 == uid { print $2 }' /proc/sysvipc/shm)"
if ! "${shm_private_bin}" "${xvfb_pid}"; then
    echo "[ERROR] Could not make the Xvfb framebuffer on :${display_num} private; not streaming it." >&2
    exit 1
fi

export DISPLAY=":${display_num}"
xset s off -dpms >/dev/null 2>&1 || true
printf '%s\n' 'Xcursor.size: 24' 'Xft.dpi: 96' | xrdb -merge >/dev/null 2>&1 || true

# Paint a subtle dark-slate root background unless the user configured their
# own IceWM DesktopBackgroundImage; honor a user's DesktopBackgroundColor or
# SCIDESKTOP_DESKTOP_BG_COLOR override.
_voxl_icewm_setting() {
    local key="$1" dir file line val="" found=1
    dir="${XDG_CONFIG_HOME:-${HOME}/.config}/icewm"
    [ -d "${dir}" ] || dir="${HOME}/.icewm"
    for file in "${dir}/preferences" "${dir}/prefoverride"; do
        [ -r "${file}" ] || continue
        while IFS= read -r line || [ -n "${line}" ]; do
            line="${line#"${line%%[![:space:]]*}"}"
            case "${line}" in
                ''|'#'*) continue ;;
            esac
            if [[ "${line}" =~ ^${key}[[:space:]]*=[[:space:]]*(.*)$ ]]; then
                val="${BASH_REMATCH[1]}"
                val="${val%"${val##*[![:space:]]}"}"
                if [[ "${val}" =~ ^\"([^\"]*)\"([[:space:]]*(#.*)?)?$ ]]; then
                    val="${BASH_REMATCH[1]}"
                elif [[ "${val}" =~ ^\'([^\']*)\'([[:space:]]*(#.*)?)?$ ]]; then
                    val="${BASH_REMATCH[1]}"
                else
                    val="${val%%[[:space:]]#*}"
                    val="${val%"${val##*[![:space:]]}"}"
                    if [[ "${val}" =~ ^#([[:space:]]|$) ]]; then
                        val=""
                    fi
                fi
                found=0
            fi
        done <"${file}"
    done
    [ "${found}" -eq 0 ] || return 1
    printf '%s\n' "${val}"
}
apply_desktop_background() {
    local default_color="#182230" color=""
    if [ -n "${voxl_user_bg_image}" ] || ! command -v xsetroot >/dev/null 2>&1; then
        return 0
    fi
    if ! color="$(_voxl_icewm_setting DesktopBackgroundColor 2>/dev/null)"; then
        color="${SCIDESKTOP_DESKTOP_BG_COLOR:-${default_color}}"
    fi
    if [ -z "${color}" ] || [[ "${color}" == -* ]] || [[ "${color}" =~ [[:space:]] ]]; then
        color="${default_color}"
    fi
    if ! xsetroot -solid "${color}" >/dev/null 2>&1; then
        [ "${color}" = "${default_color}" ] || xsetroot -solid "${default_color}" >/dev/null 2>&1 || true
    fi
}
voxl_user_bg_image="$(_voxl_icewm_setting DesktopBackgroundImage 2>/dev/null || true)"
apply_desktop_background

# Dedicated xsettingsd config so voxl stays at 96 DPI instead of reading a
# missing or stale HiDPI ~/.xsettingsd left by Selkies.
xsettings_cfg="${state_dir}/xsettingsd"
printf 'Xft/DPI %d\n' $((96 * 1024)) >"${xsettings_cfg}"

start_session_cmd="${SCIDESKTOP_VOXL_SESSION_CMD:-}"
if [ -n "${start_session_cmd}" ]; then
    setsid env -u VOXL_PASSWORD "${start_session_cmd}" >"${state_dir}/session.log" 2>&1 &
    session_pid=$!
else
    voxl_icewm_nobg="--nobg"
    [ -z "${voxl_user_bg_image}" ] || voxl_icewm_nobg=""
    setsid env -u VOXL_PASSWORD bash -c '
        eval "$(/usr/bin/dbus-launch --sh-syntax --exit-with-x11)"
        export DBUS_SESSION_BUS_ADDRESS
        xsettingsd -c "$1" >/dev/null 2>&1 &
        if [ -n "$2" ]; then
            exec /usr/bin/icewm-session "$2"
        fi
        exec /usr/bin/icewm-session
    ' _ "${xsettings_cfg}" "${voxl_icewm_nobg}" >"${state_dir}/session.log" 2>&1 &
    session_pid=$!
fi

# The Host header is the browser's Jupyter host, which voxl cannot know in
# advance. The Bearer token, not the host name, is what admits a request.
"${voxl_bin}" \
    --addr 127.0.0.1 \
    --port "${port}" \
    --title "SciDesktop (voxl)" \
    --allowed-hosts '*' \
    --enable-resize \
    --resize-scale "${resize_scale}" \
    --audio-enabled=false \
    --file-transfers none &
voxl_pid=$!
wait "${voxl_pid}"
