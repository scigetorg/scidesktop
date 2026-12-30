# shellcheck shell=bash
# Sourced by start.sh after 39-omop-runtime.sh:
# - Registers /etc/scidesktop/omop-apps.d in SCIDESKTOP_APP_DIRS so the
#   OMOP Workshop, HADES R Terminal, and OMOP Start Here .desktop entries appear
#   in JupyterLab's Applications browser.
# - If 38-omop-launchers-preflight.sh rejected OMOP_ETL_DATA_DIR (or a symlinked
#   default ETL mount), scrubs any rediscovered OMOP_ETL_DATA_DIR,
#   APPTAINERENV_OMOP_ETL_DATA_DIR, and newly appended APPTAINER_BINDPATH entry.
# - Dynamically discovers a read-only staged START_HERE.md / workshop README
#   into OMOP_START_HERE_FILE when present (rejecting any symlinked ancestor or
#   file, never touching $HOME as root, and never modifying
#   SCIDESKTOP_DISABLE_DOWNLOADS).
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_l_*` helpers/variables and internal preflight handoff vars before
# returning (preserving persistent OMOP_WORKSHOP_SOURCE_REJECTED=1 if set).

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

_omop_l_scrub_bindpath() {
    local target="$1"
    [ -n "${target}" ] || return 0
    [ -n "${APPTAINER_BINDPATH:-}" ] || return 0
    local pre=",${_OMOP_PF_PRE_BINDPATH:-},"
    local -a _parts=() _kept=()
    local _item=""
    IFS=',' read -r -a _parts <<<"${APPTAINER_BINDPATH}"
    for _item in "${_parts[@]}"; do
        [ -n "${_item}" ] || continue
        if [ "${_item}" = "${target}" ] \
            || [ "${_item}" = "${target}:${target}" ] \
            || [ "${_item}" = "${target}:${target}:ro" ] \
            || [ "${_item}" = "${target}:${target}:rw" ]; then
            case "${pre}" in
                *",${_item},"*) _kept+=("${_item}") ;;
                *) continue ;;
            esac
        else
            _kept+=("${_item}")
        fi
    done
    if [ "${#_kept[@]}" -eq 0 ]; then
        if [ "${_OMOP_PF_PRE_BINDPATH_SET:-0}" -eq 1 ]; then
            export APPTAINER_BINDPATH=""
        else
            unset APPTAINER_BINDPATH
        fi
    else
        local _joined=""
        IFS=','
        _joined="${_kept[*]}"
        unset IFS
        export APPTAINER_BINDPATH="${_joined}"
    fi
}

if [ "${_OMOP_ETL_REJECTED:-0}" = "1" ]; then
    _omop_l_readded="${OMOP_ETL_DATA_DIR:-}"
    unset OMOP_ETL_DATA_DIR APPTAINERENV_OMOP_ETL_DATA_DIR SINGULARITYENV_OMOP_ETL_DATA_DIR
    _omop_l_scrub_bindpath "${_omop_l_readded}"
    _omop_l_scrub_bindpath "${_OMOP_ETL_REJECTED_CANON:-}"
    unset _omop_l_readded
fi

if [ -z "${OMOP_START_HERE_FILE:-}" ] \
    && [ "${_OMOP_ETL_REJECTED:-0}" != "1" ] \
    && [ "${OMOP_WORKSHOP_SOURCE_REJECTED:-0}" != "1" ]; then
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

unset _omop_l_apps_dir _omop_l_dirs \
    _OMOP_ETL_REJECTED _OMOP_ETL_REJECTED_CANON _OMOP_PF_PRE_BINDPATH _OMOP_PF_PRE_BINDPATH_SET
unset -f _omop_l_as_user _omop_l_scrub_bindpath
