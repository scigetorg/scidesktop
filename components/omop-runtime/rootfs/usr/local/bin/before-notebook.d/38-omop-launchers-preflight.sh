# shellcheck shell=bash
# Sourced by start.sh BEFORE 39-omop-runtime.sh:
# Inspects raw OMOP_ETL_DATA_DIR and OMOP_WORKSHOP_SOURCE_DIR before
# 39-omop-runtime.sh canonicalizes OMOP_ETL_DATA_DIR, rejecting any path with
# a symlinked ancestor or leaf (such as /proc/self/root/...).
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_pf_*` helpers and variables before returning (leaving only the
# internal handoff flag(s) cleared by 40-omop-launchers.sh).

_omop_pf_as_user() {
    if [ "$(/usr/bin/id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        /opt/scidesktop/run-as-user "$@"
    else
        "$@"
    fi
}

_omop_pf_check_var() {
    local var="$1" flag="$2"
    local raw="${!var:-}"
    [ -n "${raw}" ] || return 0

    local cleaned="${raw%/}"
    [ -n "${cleaned}" ] || cleaned="/"

    local bad=0
    if [ "${cleaned}" = "/" ] || [[ "${cleaned}" != /* ]] || [[ "${cleaned}" =~ [[:cntrl:]] ]]; then
        bad=1
    else
        case "/${cleaned}/" in
            */../*|*/./*) bad=1 ;;
        esac
    fi

    if [ "${bad}" -eq 0 ]; then
        local resolved=""
        resolved="$(_omop_pf_as_user realpath -m -- "${cleaned}" 2>/dev/null || true)"
        if [ -z "${resolved}" ] || [ "${resolved}" != "${cleaned}" ] \
            || _omop_pf_as_user test -L "${cleaned}" 2>/dev/null; then
            bad=1
        fi
    fi

    if [ "${bad}" -eq 1 ]; then
        echo "[omop-launchers] WARNING: refusing symlinked or unsafe ${var}; unsetting" >&2
        unset "${var}" "APPTAINERENV_${var}" "SINGULARITYENV_${var}"
        export "${flag}=1"
    fi
}

unset _OMOP_ETL_REJECTED _OMOP_WORKSHOP_REJECTED
_omop_pf_check_var OMOP_ETL_DATA_DIR _OMOP_ETL_REJECTED
_omop_pf_check_var OMOP_WORKSHOP_SOURCE_DIR _OMOP_WORKSHOP_REJECTED

unset -f _omop_pf_as_user _omop_pf_check_var
