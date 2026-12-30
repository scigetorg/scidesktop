# shellcheck shell=bash
# Sourced by start.sh BEFORE 39-omop-runtime.sh:
# Inspects raw OMOP_ETL_DATA_DIR (or the default /omop/etl-data mount when
# unset) and OMOP_WORKSHOP_SOURCE_DIR before 39-omop-runtime.sh canonicalizes
# OMOP_ETL_DATA_DIR, rejecting any path with a symlinked ancestor or leaf
# (such as /proc/self/root/...).
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_pf_*` helpers and variables before returning (leaving only the
# internal handoff vars cleared by 40-omop-launchers.sh, and the persistent
# OMOP_WORKSHOP_SOURCE_REJECTED=1 flag when OMOP_WORKSHOP_SOURCE_DIR failed).

_omop_pf_as_user() {
    if [ "$(/usr/bin/id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        /opt/scidesktop/run-as-user "$@"
    else
        "$@"
    fi
}

_omop_pf_path_is_bad() {
    local raw="$1"
    if [[ "${raw}" =~ ^[[:space:]] ]] || [[ "${raw}" =~ [[:space:]]$ ]] || [[ "${raw}" =~ [[:cntrl:]] ]]; then
        return 0
    fi
    local cleaned="${raw%/}"
    [ -n "${cleaned}" ] || cleaned="/"

    if [ "${cleaned}" = "/" ] || [[ "${cleaned}" != /* ]]; then
        return 0
    fi
    case "/${cleaned}/" in
        */../*|*/./*) return 0 ;;
    esac

    local resolved=""
    resolved="$(_omop_pf_as_user realpath -m -- "${cleaned}" 2>/dev/null || true)"
    if [ -z "${resolved}" ] || [ "${resolved}" != "${cleaned}" ] \
        || _omop_pf_as_user test -L "${cleaned}" 2>/dev/null; then
        return 0
    fi
    return 1
}

unset _OMOP_ETL_REJECTED _OMOP_ETL_REJECTED_CANON _OMOP_PF_PRE_BINDPATH _OMOP_PF_PRE_BINDPATH_SET

# Snapshot APPTAINER_BINDPATH before 39-omop-runtime.sh so 40-omop-launchers.sh
# can scrub any ETL bind re-added by hook 39 without disturbing prior binds.
if [ -n "${APPTAINER_BINDPATH+x}" ]; then
    export _OMOP_PF_PRE_BINDPATH_SET=1
    export _OMOP_PF_PRE_BINDPATH="${APPTAINER_BINDPATH}"
else
    export _OMOP_PF_PRE_BINDPATH_SET=0
    export _OMOP_PF_PRE_BINDPATH=""
fi

# 1. Validate explicit OMOP_ETL_DATA_DIR, or the default ETL mount if unset.
if [ -n "${OMOP_ETL_DATA_DIR:-}" ]; then
    if _omop_pf_path_is_bad "${OMOP_ETL_DATA_DIR}"; then
        echo "[omop-launchers] WARNING: refusing symlinked or unsafe OMOP_ETL_DATA_DIR; unsetting" >&2
        _omop_pf_canon="$(_omop_pf_as_user realpath -e -- "${OMOP_ETL_DATA_DIR%/}" 2>/dev/null || true)"
        unset OMOP_ETL_DATA_DIR APPTAINERENV_OMOP_ETL_DATA_DIR SINGULARITYENV_OMOP_ETL_DATA_DIR
        export _OMOP_ETL_REJECTED=1
        export _OMOP_ETL_REJECTED_CANON="${_omop_pf_canon}"
        unset _omop_pf_canon
    fi
else
    _omop_pf_def_etl="/omop/etl-data"
    if _omop_pf_as_user test -e "${_omop_pf_def_etl}" -o -L "${_omop_pf_def_etl}" 2>/dev/null; then
        if _omop_pf_path_is_bad "${_omop_pf_def_etl}"; then
            echo "[omop-launchers] WARNING: refusing symlinked default ETL mount (${_omop_pf_def_etl})" >&2
            _omop_pf_canon="$(_omop_pf_as_user realpath -e -- "${_omop_pf_def_etl%/}" 2>/dev/null || true)"
            export _OMOP_ETL_REJECTED=1
            export _OMOP_ETL_REJECTED_CANON="${_omop_pf_canon}"
            unset _omop_pf_canon
        fi
    fi
    unset _omop_pf_def_etl
fi

# 2. Validate explicit OMOP_WORKSHOP_SOURCE_DIR; export persistent rejection
#    flag so omop-workshop-open and omop-start-here never silently fall back to
#    OMOP_ETL_DATA_DIR/workshop-cdm55.
if [ -n "${OMOP_WORKSHOP_SOURCE_DIR:-}" ]; then
    if _omop_pf_path_is_bad "${OMOP_WORKSHOP_SOURCE_DIR}"; then
        echo "[omop-launchers] WARNING: refusing symlinked or unsafe OMOP_WORKSHOP_SOURCE_DIR; unsetting" >&2
        unset OMOP_WORKSHOP_SOURCE_DIR APPTAINERENV_OMOP_WORKSHOP_SOURCE_DIR SINGULARITYENV_OMOP_WORKSHOP_SOURCE_DIR
        export OMOP_WORKSHOP_SOURCE_REJECTED=1
    else
        unset OMOP_WORKSHOP_SOURCE_REJECTED
    fi
fi

unset -f _omop_pf_as_user _omop_pf_path_is_bad
