# The running desktop session, for start_desktop.sh and start_selkies.sh to
# source. desktop_app.py does the same in Python.

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/runtime-$(id -u)}"
mkdir -p "${XDG_RUNTIME_DIR}"
# IceWM runs commands from its configuration there, applications take their
# environment from it, and the logs are appended to: refuse a folder, or a link
# to one, that someone else made in a shared /tmp.
if [ -L "${XDG_RUNTIME_DIR}" ] || [ ! -d "${XDG_RUNTIME_DIR}" ] \
    || [ "$(stat -c %u "${XDG_RUNTIME_DIR}")" != "$(id -u)" ] || [ ! -O "${XDG_RUNTIME_DIR}" ] \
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

# Subtle dark-slate default root background (harmonizes with IceWM Arc-Dark's
# #2f343f taskbar and SciDesktop's dark UI palette instead of pitch-black).
SCIDESKTOP_DESKTOP_BG_DEFAULT="#182230"

# Matches desktop_scale.py's user_dir(): $XDG_CONFIG_HOME/icewm when present,
# otherwise ~/.icewm.
_icewm_user_dir() {
    local xdg="${XDG_CONFIG_HOME:-${HOME}/.config}/icewm"
    if [ -d "${xdg}" ]; then
        printf '%s\n' "${xdg}"
    else
        printf '%s\n' "${HOME}/.icewm"
    fi
}

# Prints the last non-comment assignment for IceWM setting $1 in the user's own
# preferences / prefoverride files (prefoverride wins over preferences).
# Returns 0 if the user set the key, 1 otherwise.
_icewm_user_setting() {
    local key="$1" dir file line val found=1
    dir="$(_icewm_user_dir)"
    val=""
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
                case "${val}" in
                    \"*\") val="${val#\"}"; val="${val%\"}" ;;
                    \'*\') val="${val#\'}"; val="${val%\'}" ;;
                esac
                found=0
            fi
        done <"${file}"
    done
    [ "${found}" -eq 0 ] || return 1
    printf '%s\n' "${val}"
}

# Returns 0 when the user configured a non-empty DesktopBackgroundImage in
# their own IceWM config.
icewm_user_has_bg_image() {
    local img=""
    img="$(_icewm_user_setting DesktopBackgroundImage 2>/dev/null || true)"
    [ -n "${img}" ]
}

# Paints the X11 root window with a subtle dark-slate background unless the
# user configured their own DesktopBackgroundImage (in which case icewmbg owns
# the wallpaper). Honors a user's DesktopBackgroundColor or
# SCIDESKTOP_DESKTOP_BG_COLOR override, and runs before icewm-session so any
# ~/.icewm/startup wallpaper script also wins.
apply_desktop_background() {
    if icewm_user_has_bg_image; then
        return 0
    fi
    command -v xsetroot >/dev/null 2>&1 || return 0
    local color=""
    if color="$(_icewm_user_setting DesktopBackgroundColor 2>/dev/null)"; then
        :
    else
        color="${SCIDESKTOP_DESKTOP_BG_COLOR:-${SCIDESKTOP_DESKTOP_BG_DEFAULT}}"
    fi
    if [ -z "${color}" ] || [[ "${color}" == -* ]] || [[ "${color}" =~ [[:space:]] ]]; then
        color="${SCIDESKTOP_DESKTOP_BG_DEFAULT}"
    fi
    xsetroot -solid "${color}" >/dev/null 2>&1 || true
}
