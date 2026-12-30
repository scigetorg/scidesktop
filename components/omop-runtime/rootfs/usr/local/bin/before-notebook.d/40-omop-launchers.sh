# shellcheck shell=bash
# Sourced by start.sh after 39-omop-runtime.sh:
# - Registers /etc/scidesktop/omop-apps.d in SCIDESKTOP_APP_DIRS so the
#   OMOP Workshop, HADES R Terminal, and OMOP Start Here .desktop entries appear
#   in JupyterLab's Applications browser.
# - Dynamically discovers a read-only staged START_HERE.md / workshop README
#   into OMOP_START_HERE_FILE when present (rejecting any symlinked ancestor or
#   file, never touching $HOME as root, and never modifying
#   SCIDESKTOP_DISABLE_DOWNLOADS).
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_l_*` variables before returning.

_omop_l_apps_dir="${OMOP_APPS_DIR:-/etc/scidesktop/omop-apps.d}"
if [ -d "${_omop_l_apps_dir}" ]; then
    _omop_l_dirs="${SCIDESKTOP_APP_DIRS:-/opt/sciget/applications}"
    case ":${_omop_l_dirs}:" in
        *":${_omop_l_apps_dir}:"*) ;;
        *) _omop_l_dirs="${_omop_l_dirs}:${_omop_l_apps_dir}" ;;
    esac
    export SCIDESKTOP_APP_DIRS="${_omop_l_dirs}"
fi

_omop_l_as_user() {
    if [ "$(/usr/bin/id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        /opt/scidesktop/run-as-user "$@"
    else
        "$@"
    fi
}

if [ -z "${OMOP_START_HERE_FILE:-}" ] \
    && [ "${_OMOP_ETL_REJECTED:-0}" != "1" ] \
    && [ "${_OMOP_WORKSHOP_REJECTED:-0}" != "1" ]; then
    _omop_l_etl="${OMOP_ETL_DATA_DIR:-/data/omop/etl-source}"
    _omop_l_ws="${OMOP_WORKSHOP_SOURCE_DIR:-${_omop_l_etl%/}/workshop-cdm55}"
    for _omop_l_cand in \
        "${_omop_l_ws%/}/START_HERE.md" \
        "${_omop_l_ws%/}/README.md" \
        "${_omop_l_etl%/}/START_HERE.md"; do
        case "${_omop_l_cand}" in
            /*) ;;
            *) continue ;;
        esac
        case "/${_omop_l_cand}/" in
            */../*|*/./*) continue ;;
        esac
        _omop_l_real="$(_omop_l_as_user realpath -e -- "${_omop_l_cand}" 2>/dev/null || true)"
        if [ -n "${_omop_l_real}" ] && [ "${_omop_l_real}" = "${_omop_l_cand}" ] \
            && _omop_l_as_user test ! -L "${_omop_l_cand}" -a -f "${_omop_l_cand}" -a -r "${_omop_l_cand}" 2>/dev/null; then
            export OMOP_START_HERE_FILE="${_omop_l_cand}"
            break
        fi
    done
    unset _omop_l_etl _omop_l_ws _omop_l_cand _omop_l_real
fi

unset _omop_l_apps_dir _omop_l_dirs _OMOP_ETL_REJECTED _OMOP_WORKSHOP_REJECTED
unset -f _omop_l_as_user
