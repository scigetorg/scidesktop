# shellcheck shell=bash
# Sourced by start.sh AFTER 21-apptainer-bindpath.sh and 38-neurodesk-compat.sh
# so Jupyter kernels, terminals, desktop apps, and Apptainer containers inherit
# validated OMOP VRE paths, session-scoped Usagi work dirs, and database/WebAPI
# client configuration.
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_*` helpers and variables before returning.

_omop_home="${HOME:-}"
if [ "$(id -u)" -eq 0 ]; then
    _omop_pw_home="$(getent passwd "${NB_USER:-jovyan}" 2>/dev/null | cut -d: -f6 || true)"
    [ -n "${_omop_pw_home}" ] && _omop_home="${_omop_pw_home}"
    unset _omop_pw_home
fi

_omop_py="/opt/conda/bin/python3"
[ -x "${_omop_py}" ] || _omop_py="$(command -v python3 2>/dev/null || true)"

_omop_as_user() {
    if [ "$(id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        /opt/scidesktop/run-as-user "$@"
    else
        "$@"
    fi
}

_omop_is_safe_path() {
    local p="$1"
    [ -n "${p}" ] || return 1
    [ "${p}" != "/" ] || return 1
    case "${p}" in
        /*) ;;
        *) return 1 ;;
    esac
    # Reject bind syntax delimiters (comma/colon), whitespace, control chars, quotes.
    [[ "${p}" =~ ^/[A-Za-z0-9._/@+-]+$ ]] || return 1
    case "/${p}/" in
        */../* | */./*) return 1 ;;
    esac
    return 0
}

_omop_has_ctrl() {
    local v="$1"
    [[ "${v}" =~ [[:cntrl:]] ]]
}

# Match 38-neurodesk-compat.sh: only append to APPTAINER_BINDPATH when no
# explicit bind override (including empty APPTAINER_BINDPATH="") was supplied.
_omop_auto_bind=0
if [ -z "${APPTAINER_BIND+x}" ] && [ -z "${SINGULARITY_BIND+x}" ] && [ -z "${SINGULARITY_BINDPATH+x}" ]; then
    if [ "${_SCIDESKTOP_BINDPATH_AUTO:-0}" = 1 ] || [ -z "${APPTAINER_BINDPATH+x}" ]; then
        _omop_auto_bind=1
    fi
fi

# Append or upgrade a bind entry in APPTAINER_BINDPATH. Never silently drops a
# `:ro` request if the same path was previously bound without `:ro` or `:rw`.
_omop_bind_append() {
    local spec="$1"
    local src="${spec%%:*}"
    local mode="${spec##*:}"
    [ "${_omop_auto_bind}" -eq 1 ] || return 0
    if [ -z "${APPTAINER_BINDPATH:-}" ]; then
        export APPTAINER_BINDPATH="${spec}"
        return 0
    fi
    local -a _parts=() _out=()
    local _item="" _found=0
    IFS=',' read -r -a _parts <<<"${APPTAINER_BINDPATH}"
    for _item in "${_parts[@]}"; do
        [ -n "${_item}" ] || continue
        if [ "${_item}" = "${spec}" ]; then
            _found=1
            _out+=("${_item}")
        elif [ "${mode}" = "ro" ] && { [ "${_item}" = "${src}" ] || [ "${_item}" = "${src}:${src}" ] || [ "${_item}" = "${src}:${src}:rw" ]; }; then
            _found=1
            _out+=("${spec}")
        elif [ "${mode}" = "rw" ] && [ "${_item}" = "${src}:${src}:ro" ]; then
            # Never downgrade an existing read-only bind to read-write.
            _found=1
            _out+=("${_item}")
        elif [ "${_item}" = "${src}" ] || [ "${_item}" = "${src}:${src}" ]; then
            _found=1
            _out+=("${spec}")
        else
            _out+=("${_item}")
        fi
    done
    if [ "${_found}" -eq 0 ]; then
        _out+=("${spec}")
    fi
    local _joined=""
    IFS=','
    _joined="${_out[*]}"
    unset IFS
    export APPTAINER_BINDPATH="${_joined}"
}

_omop_under_dir() {
    local child="$1" parent="$2"
    [ -n "${parent}" ] || return 1
    parent="${parent%/}"
    [ -n "${parent}" ] || return 1
    [ "${child}" = "${parent}" ] && return 0
    case "${child}" in
        "${parent}/"*) return 0 ;;
        *) return 1 ;;
    esac
}

_omop_clear_var() {
    local var="$1"
    unset "${var}" "APPTAINERENV_${var}" "SINGULARITYENV_${var}"
}

_omop_export_var() {
    local var="$1" val="$2"
    export "${var}=${val}"
    export "APPTAINERENV_${var}=${val}"
    unset "SINGULARITYENV_${var}"
}

# Inspect a canonical directory as the session user for true mount read-only
# status (ST_RDONLY), ownership, and tree-wide writability.
# Prints: "<st_rdonly:0|1> <owned_by_user:0|1> <tree_writable_or_go_write:0|1>"
_omop_inspect_ro_dir() {
    local canon="$1" check_tree="$2" allow_in_dir_symlinks="${3:-0}"
    [ -n "${_omop_py}" ] || { printf '0 1 1\n'; return 0; }
    _omop_as_user "${_omop_py}" -I -c '
import os, stat, sys
p = sys.argv[1]
check_tree = sys.argv[2] == "1"
allow_in_dir_symlinks = sys.argv[3] == "1"
uid = os.getuid()
try:
    vfs = os.statvfs(p)
    st_rdonly = 1 if (vfs.f_flag & getattr(os, "ST_RDONLY", 1)) else 0
    st = os.stat(p)
except OSError:
    print("0 1 1")
    sys.exit(0)
owned = 1 if st.st_uid == uid else 0
bad_write = 1 if (os.access(p, os.W_OK) or (st.st_mode & 0o022)) else 0
# Skip walking large asset trees (e.g. embedding caches) when already on a
# kernel-enforced read-only mount (ST_RDONLY); JDBC trees still walk.
if check_tree and not bad_write and not (st_rdonly and allow_in_dir_symlinks):
    prefix = p.rstrip("/") + "/"
    for root, dirs, files in os.walk(p, followlinks=False):
        for name in dirs + files:
            ep = os.path.join(root, name)
            try:
                est = os.lstat(ep)
            except OSError:
                bad_write = 1
                break
            if stat.S_ISLNK(est.st_mode):
                if not allow_in_dir_symlinks:
                    bad_write = 1
                    break
                try:
                    real = os.path.realpath(ep)
                    rst = os.stat(real)
                except OSError:
                    bad_write = 1
                    break
                if real != p and not real.startswith(prefix):
                    bad_write = 1
                    break
                if rst.st_uid == uid or (rst.st_mode & 0o022) or os.access(real, os.W_OK):
                    bad_write = 1
                    break
                continue
            if est.st_uid == uid or (est.st_mode & 0o022) or os.access(ep, os.W_OK):
                bad_write = 1
                break
        if bad_write:
            break
print(f"{st_rdonly} {owned} {bad_write}")
' "${canon}" "${check_tree}" "${allow_in_dir_symlinks}" 2>/dev/null || printf '0 1 1\n'
}

_omop_canon_home=""
if [ -n "${_omop_home}" ] && _omop_as_user test -d "${_omop_home}" 2>/dev/null; then
    _omop_canon_home="$(_omop_as_user realpath -e -- "${_omop_home}" 2>/dev/null || true)"
fi

_omop_canon_xdg_rt=""
if [ -n "${XDG_RUNTIME_DIR:-}" ] && _omop_as_user test -d "${XDG_RUNTIME_DIR}" 2>/dev/null; then
    _omop_canon_xdg_rt="$(_omop_as_user realpath -e -- "${XDG_RUNTIME_DIR}" 2>/dev/null || true)"
fi

# Validate a shared read-only OMOP directory (auto-detecting default_path when
# unset).
# - strict_ro=always (WHITERABBIT_EXTRA_JDBC_DIR, trusted executable JARs):
#   refuses paths under user-writable locations (/tmp, /var/tmp, /dev/shm,
#   /opt/conda, $XDG_RUNTIME_DIR, $HOME), refuses directories owned by the
#   session user, and requires either a true read-only mount (ST_RDONLY) or
#   a non-user-owned, non-writable tree with no group/other write bits or
#   symlinks.
# - strict_ro=always_assets (OMOP_AGENT_ASSETS_DIR): same fail-closed location,
#   ownership, and read-only guarantees as `always`, allows in-directory
#   Kubernetes ConfigMap symlinks (rejecting escaping symlinks on writable
#   mounts), and skips recursive tree walking when ST_RDONLY is already set
#   (OA_CONFIG_PATH itself is always individually checked for containment).
# - strict_ro=policy (OMOP_VOCAB_DIR, USAGI_INDEX_DIR, OMOP_ETL_DATA_DIR):
#   when OMOP_REQUIRE_RO_MOUNTS != 0 (default 1), requires a true read-only
#   mount (ST_RDONLY) so user-owned 0555 directories (chmod u+w bypass) are
#   rejected fail-closed. Set OMOP_REQUIRE_RO_MOUNTS=0 only for local dev.
_omop_wire_ro_dir() {
    local var="$1" default_path="$2" strict_ro="$3"
    local raw="${!var:-}"
    local explicit=1
    if [ -z "${raw}" ]; then
        explicit=0
        if [ -n "${default_path}" ] && _omop_as_user test -d "${default_path}" 2>/dev/null; then
            raw="${default_path}"
        else
            _omop_clear_var "${var}"
            return 0
        fi
    fi

    if ! _omop_is_safe_path "${raw}"; then
        echo "[omop-runtime] WARNING: ignoring invalid ${var} path" >&2
        _omop_clear_var "${var}"
        return 0
    fi

    local canon=""
    canon="$(_omop_as_user realpath -e -- "${raw}" 2>/dev/null || true)"
    if [ -z "${canon}" ] || ! _omop_is_safe_path "${canon}" \
        || ! _omop_as_user test -d "${canon}" -a -r "${canon}" -a -x "${canon}" 2>/dev/null; then
        [ "${explicit}" -eq 1 ] && echo "[omop-runtime] WARNING: ${var} is not a readable directory; unsetting" >&2
        _omop_clear_var "${var}"
        return 0
    fi

    local check_tree=0 allow_in_dir_symlinks=0
    if [ "${strict_ro}" = "always" ] || [ "${strict_ro}" = "always_assets" ]; then
        check_tree=1
        [ "${strict_ro}" = "always_assets" ] && allow_in_dir_symlinks=1
        if _omop_under_dir "${canon}" /tmp \
            || _omop_under_dir "${canon}" /var/tmp \
            || _omop_under_dir "${canon}" /dev/shm \
            || _omop_under_dir "${canon}" /opt/conda \
            || { [ -n "${_omop_canon_xdg_rt}" ] && _omop_under_dir "${canon}" "${_omop_canon_xdg_rt}"; } \
            || { [ -n "${_omop_canon_home}" ] && _omop_under_dir "${canon}" "${_omop_canon_home}"; }; then
            echo "[omop-runtime] WARNING: refusing ${var} inside user-writable location; unsetting" >&2
            _omop_clear_var "${var}"
            return 0
        fi
    fi

    local st_rdonly=0 owned=1 bad_write=1
    read -r st_rdonly owned bad_write <<<"$(_omop_inspect_ro_dir "${canon}" "${check_tree}" "${allow_in_dir_symlinks}")"

    if [ "${strict_ro}" = "always" ] || [ "${strict_ro}" = "always_assets" ]; then
        if [ "${owned}" -eq 1 ]; then
            echo "[omop-runtime] WARNING: refusing ${var} (${canon}) owned by the session user; unsetting" >&2
            _omop_clear_var "${var}"
            return 0
        fi
        if [ "${st_rdonly}" -ne 1 ] && [ "${bad_write}" -eq 1 ]; then
            echo "[omop-runtime] WARNING: refusing writable or untrusted ${var} (${canon}); mount read-only (unsetting)" >&2
            _omop_clear_var "${var}"
            return 0
        fi
    elif [ "${OMOP_REQUIRE_RO_MOUNTS:-1}" != "0" ]; then
        if [ "${st_rdonly}" -ne 1 ]; then
            echo "[omop-runtime] WARNING: ${var} (${canon}) is not on a read-only mount (ST_RDONLY unset); mount it :ro or set OMOP_REQUIRE_RO_MOUNTS=0 for local dev (unsetting)" >&2
            _omop_clear_var "${var}"
            return 0
        fi
    fi

    _omop_export_var "${var}" "${canon}"
    if [ "${_omop_auto_bind}" -eq 1 ]; then
        _omop_bind_append "${canon}:${canon}:ro"
    elif [ "${var}" = "OMOP_AGENT_ASSETS_DIR" ]; then
        echo "[omop-runtime] WARNING: ${var} (${canon}) was not auto-bound because APPTAINER_BIND/APPTAINER_BINDPATH is explicitly overridden" >&2
    fi
}

_omop_wire_ro_dir OMOP_VOCAB_DIR /omop/vocabularies policy
_omop_wire_ro_dir USAGI_INDEX_DIR /omop/usagi-index policy
_omop_wire_ro_dir OMOP_ETL_DATA_DIR /omop/etl-data policy
_omop_wire_ro_dir WHITERABBIT_EXTRA_JDBC_DIR /omop/jdbc-drivers always
_omop_wire_ro_dir OMOP_AGENT_ASSETS_DIR /omop/agent-assets always_assets

# Groundworkers read-only OA_CONFIG_PATH (.toml): must live inside validated
# OMOP_AGENT_ASSETS_DIR (auto-discovered at ${OMOP_AGENT_ASSETS_DIR}/omop-config.toml
# when unset). Allows Kubernetes ConfigMap symlinks whose resolved target stays
# inside OMOP_AGENT_ASSETS_DIR, and exports the logical path so ConfigMap
# rotation does not leave a stale timestamped path.
_omop_oa_raw="${OA_CONFIG_PATH:-}"
_omop_oa_explicit=1
if [ -z "${_omop_oa_raw}" ]; then
    _omop_oa_explicit=0
    if [ -n "${OMOP_AGENT_ASSETS_DIR:-}" ] \
        && _omop_as_user test -f "${OMOP_AGENT_ASSETS_DIR}/omop-config.toml" -a -r "${OMOP_AGENT_ASSETS_DIR}/omop-config.toml" 2>/dev/null; then
        _omop_oa_raw="${OMOP_AGENT_ASSETS_DIR}/omop-config.toml"
    fi
fi
if [ -n "${_omop_oa_raw}" ]; then
    if [ -z "${OMOP_AGENT_ASSETS_DIR:-}" ]; then
        echo "[omop-runtime] WARNING: refusing OA_CONFIG_PATH without a validated read-only OMOP_AGENT_ASSETS_DIR; unsetting" >&2
        _omop_clear_var OA_CONFIG_PATH
    elif ! _omop_is_safe_path "${_omop_oa_raw}"; then
        echo "[omop-runtime] WARNING: ignoring invalid OA_CONFIG_PATH; unsetting" >&2
        _omop_clear_var OA_CONFIG_PATH
    elif [ -n "${_omop_py}" ]; then
        _omop_oa_checked="$(_omop_as_user "${_omop_py}" -I -c '
import os, posixpath, stat, sys
raw = sys.argv[1]
assets = os.path.realpath(sys.argv[2])
uid = os.getuid()
norm = posixpath.normpath(raw)
prefix = assets.rstrip("/") + "/"
if not norm.endswith(".toml") or not norm.startswith(prefix):
    sys.exit(1)
try:
    real = os.path.realpath(norm)
    st = os.stat(real)
except OSError:
    sys.exit(1)
if not real.startswith(prefix):
    sys.exit(1)
if not stat.S_ISREG(st.st_mode) or not os.access(real, os.R_OK):
    sys.exit(1)
if st.st_uid == uid or (st.st_mode & 0o022) or os.access(real, os.W_OK):
    sys.exit(1)
print(norm)
' "${_omop_oa_raw}" "${OMOP_AGENT_ASSETS_DIR}" 2>/dev/null || true)"
        if [ -n "${_omop_oa_checked}" ] && _omop_is_safe_path "${_omop_oa_checked}"; then
            _omop_export_var OA_CONFIG_PATH "${_omop_oa_checked}"
        else
            [ "${_omop_oa_explicit}" -eq 1 ] && echo "[omop-runtime] WARNING: OA_CONFIG_PATH must be a non-user-owned read-only .toml file inside OMOP_AGENT_ASSETS_DIR; unsetting" >&2
            _omop_clear_var OA_CONFIG_PATH
        fi
        unset _omop_oa_checked
    else
        _omop_clear_var OA_CONFIG_PATH
    fi
else
    _omop_clear_var OA_CONFIG_PATH
fi
unset _omop_oa_raw _omop_oa_explicit

# Session-scoped writable USAGI_WORK_DIR so read-only USAGI_INDEX_DIR can be
# symlinked into a private writable directory per session without colliding
# across concurrent sessions. Prefer under XDG_CACHE_HOME (inside bound $HOME)
# so Apptainer sees it automatically; fall back to XDG_RUNTIME_DIR and bind it.
# Prune old session directories (>7 days or beyond 20 most recent) so restarts
# do not accumulate stale directories indefinitely.
if [ -n "${USAGI_WORK_DIR:-}" ]; then
    if ! _omop_is_safe_path "${USAGI_WORK_DIR}"; then
        echo "[omop-runtime] WARNING: ignoring invalid USAGI_WORK_DIR" >&2
        _omop_clear_var USAGI_WORK_DIR
    else
        _omop_as_user mkdir -p "${USAGI_WORK_DIR}" 2>/dev/null || true
        _omop_usagi_canon="$(_omop_as_user realpath -e -- "${USAGI_WORK_DIR}" 2>/dev/null || true)"
        if [ -n "${_omop_usagi_canon}" ] && _omop_is_safe_path "${_omop_usagi_canon}" \
            && _omop_as_user test -d "${_omop_usagi_canon}" -a -w "${_omop_usagi_canon}" 2>/dev/null; then
            _omop_export_var USAGI_WORK_DIR "${_omop_usagi_canon}"
            if [ -z "${_omop_canon_home}" ] || ! _omop_under_dir "${_omop_usagi_canon}" "${_omop_canon_home}"; then
                _omop_bind_append "${_omop_usagi_canon}:${_omop_usagi_canon}:rw"
            fi
        else
            echo "[omop-runtime] WARNING: USAGI_WORK_DIR is not writable; unsetting" >&2
            _omop_clear_var USAGI_WORK_DIR
        fi
        unset _omop_usagi_canon
    fi
else
    _omop_usagi_work=""
    _omop_cache_base="${XDG_CACHE_HOME:-${_omop_home:+${_omop_home}/.cache}}"
    if [ -n "${_omop_cache_base}" ] && _omop_as_user mkdir -p "${_omop_cache_base}/usagi-sessions" 2>/dev/null; then
        _omop_as_user bash -c '
            d="$1"
            find "$d" -mindepth 1 -maxdepth 1 -type d -name "session-*" -mtime +7 -exec rm -rf {} + 2>/dev/null || true
            mapfile -t olds < <(ls -1dt "$d"/session-* 2>/dev/null | tail -n +21 || true)
            for p in "${olds[@]}"; do [ -n "$p" ] && rm -rf "$p" 2>/dev/null || true; done
        ' _ "${_omop_cache_base}/usagi-sessions" 2>/dev/null || true
        _omop_usagi_work="$(_omop_as_user bash -c 'umask 077 && mktemp -d "$1/session-XXXXXX"' _ "${_omop_cache_base}/usagi-sessions" 2>/dev/null || true)"
    fi
    if [ -z "${_omop_usagi_work}" ] && [ -n "${XDG_RUNTIME_DIR:-}" ] \
        && _omop_as_user test -d "${XDG_RUNTIME_DIR}" -a -w "${XDG_RUNTIME_DIR}" 2>/dev/null; then
        _omop_usagi_work="$(_omop_as_user bash -c 'umask 077 && mktemp -d "$1/usagi-work-XXXXXX"' _ "${XDG_RUNTIME_DIR}" 2>/dev/null || true)"
    fi
    if [ -n "${_omop_usagi_work}" ]; then
        _omop_usagi_canon="$(_omop_as_user realpath -e -- "${_omop_usagi_work}" 2>/dev/null || true)"
        if [ -n "${_omop_usagi_canon}" ] && _omop_is_safe_path "${_omop_usagi_canon}"; then
            _omop_export_var USAGI_WORK_DIR "${_omop_usagi_canon}"
            if [ -z "${_omop_canon_home}" ] || ! _omop_under_dir "${_omop_usagi_canon}" "${_omop_canon_home}"; then
                _omop_bind_append "${_omop_usagi_canon}:${_omop_usagi_canon}:rw"
            fi
        fi
        unset _omop_usagi_canon
    fi
    unset _omop_usagi_work _omop_cache_base
fi

# Optional DBT_PROFILES_DIR: validate when set and bind if outside $HOME.
if [ -n "${DBT_PROFILES_DIR:-}" ]; then
    if _omop_is_safe_path "${DBT_PROFILES_DIR}"; then
        _omop_dbt_canon="$(_omop_as_user realpath -e -- "${DBT_PROFILES_DIR}" 2>/dev/null || true)"
        if [ -n "${_omop_dbt_canon}" ] && _omop_is_safe_path "${_omop_dbt_canon}" \
            && _omop_as_user test -d "${_omop_dbt_canon}" -a -r "${_omop_dbt_canon}" 2>/dev/null; then
            _omop_export_var DBT_PROFILES_DIR "${_omop_dbt_canon}"
            if [ -z "${_omop_canon_home}" ] || ! _omop_under_dir "${_omop_dbt_canon}" "${_omop_canon_home}"; then
                _omop_bind_append "${_omop_dbt_canon}:${_omop_dbt_canon}:ro"
            fi
        else
            echo "[omop-runtime] WARNING: DBT_PROFILES_DIR is not a readable directory; unsetting" >&2
            _omop_clear_var DBT_PROFILES_DIR
        fi
        unset _omop_dbt_canon
    else
        echo "[omop-runtime] WARNING: ignoring invalid DBT_PROFILES_DIR" >&2
        _omop_clear_var DBT_PROFILES_DIR
    fi
fi

# Validate optional JVM heap overrides for WhiteRabbit, Usagi, and Synthea.
for _omop_heap_var in WHITERABBIT_HEAP USAGI_HEAP SYNTHEA_HEAP; do
    _omop_heap_val="${!_omop_heap_var:-}"
    if [ -n "${_omop_heap_val}" ]; then
        if [[ "${_omop_heap_val}" =~ ^[1-9][0-9]*[kKmMgG]$ ]]; then
            _omop_export_var "${_omop_heap_var}" "${_omop_heap_val}"
        else
            echo "[omop-runtime] WARNING: ignoring invalid ${_omop_heap_var}" >&2
            _omop_clear_var "${_omop_heap_var}"
        fi
    fi
done
unset _omop_heap_var _omop_heap_val

# OMOP CDM version recommendation (v5.5 by default, configurable by operator).
if [ -n "${OMOP_CDM_VERSION:-}" ]; then
    if [[ "${OMOP_CDM_VERSION}" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]]; then
        _omop_export_var OMOP_CDM_VERSION "${OMOP_CDM_VERSION}"
    else
        echo "[omop-runtime] WARNING: invalid OMOP_CDM_VERSION; defaulting to 5.5" >&2
        _omop_export_var OMOP_CDM_VERSION "5.5"
    fi
else
    _omop_export_var OMOP_CDM_VERSION "5.5"
fi

# Disable jupysql / ploomber-core outbound telemetry by default in the VRE.
export PLOOMBER_STATS_ENABLED="${PLOOMBER_STATS_ENABLED:-false}"
export APPTAINERENV_PLOOMBER_STATS_ENABLED="${APPTAINERENV_PLOOMBER_STATS_ENABLED:-${PLOOMBER_STATS_ENABLED}}"

# PostgreSQL client settings: validated as a unit so a malformed variable never
# silently falls back to partial libpq defaults. Supports full libpq syntax
# (comma-separated hosts/ports, Unix socket directories). Never propagates
# PGPASSWORD via APPTAINERENV_*; prefer ~/.pgpass (0600) or PGPASSFILE.
unset APPTAINERENV_PGPASSWORD SINGULARITYENV_PGPASSWORD
if [ -n "${PGPASSWORD:-}" ]; then
    echo "[omop-runtime] WARNING: PGPASSWORD is set in the session environment; prefer ~/.pgpass (0600) or PGPASSFILE (PGPASSWORD is not propagated to APPTAINERENV_*)" >&2
fi

_omop_pg_vars=(PGHOST PGPORT PGDATABASE PGUSER PGSSLMODE PGPASSFILE PGSERVICE PGSERVICEFILE PGSSLROOTCERT PGOPTIONS)
_omop_pg_err=""
for _omop_pg_var in "${_omop_pg_vars[@]}"; do
    _omop_pg_val="${!_omop_pg_var:-}"
    [ -n "${_omop_pg_val}" ] || continue
    if _omop_has_ctrl "${_omop_pg_val}"; then
        _omop_pg_err="${_omop_pg_var} contains control characters"
        break
    fi
done
if [ -z "${_omop_pg_err}" ] && [ -n "${PGPORT:-}" ]; then
    if [[ ! "${PGPORT}" =~ ^[1-9][0-9]{0,4}(,[1-9][0-9]{0,4})*$ ]]; then
        _omop_pg_err="PGPORT must be a port or comma-separated port list (1-65535)"
    else
        IFS=',' read -r -a _omop_pg_ports <<<"${PGPORT}"
        for _omop_p in "${_omop_pg_ports[@]}"; do
            if [ "${_omop_p}" -lt 1 ] || [ "${_omop_p}" -gt 65535 ]; then
                _omop_pg_err="PGPORT out of range (1-65535)"
                break
            fi
        done
        unset _omop_pg_ports _omop_p
    fi
fi
if [ -z "${_omop_pg_err}" ] && [ -n "${PGSSLMODE:-}" ]; then
    case "${PGSSLMODE}" in
        disable | allow | prefer | require | verify-ca | verify-full) ;;
        *) _omop_pg_err="PGSSLMODE is not a recognized libpq sslmode" ;;
    esac
fi

_omop_pg_file_canons=()
if [ -z "${_omop_pg_err}" ] && [ -n "${PGPASSFILE:-}" ]; then
    if ! _omop_is_safe_path "${PGPASSFILE}"; then
        _omop_pg_err="PGPASSFILE is not a valid path"
    elif [ -z "${_omop_py}" ]; then
        _omop_pg_err="PGPASSFILE validation requires python3"
    else
        # Validate libpq's 0600/0400 requirement and handle Kubernetes Secret
        # mounts (root-owned / fsGroup 0440) by staging a private 0600
        # content-hashed copy under XDG_RUNTIME_DIR (or /tmp/runtime-<uid> when
        # XDG_RUNTIME_DIR is unset). World-accessible or user-owned
        # group-accessible PGPASSFILEs are rejected fail-closed.
        _omop_pgpass_res="$(_omop_as_user "${_omop_py}" -I -c '
import hashlib, os, posixpath, stat, sys, tempfile
from pathlib import Path

MAX_PGPASS_BYTES = 1024 * 1024
raw = sys.argv[1]
xdg_rt = sys.argv[2]
uid = os.getuid()
norm = posixpath.normpath(raw)
try:
    real = os.path.realpath(norm)
    open_flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    src_fd = os.open(real, open_flags)
except OSError:
    print("ERR:PGPASSFILE is not a readable file")
    sys.exit(0)
try:
    st = os.fstat(src_fd)
    if not stat.S_ISREG(st.st_mode):
        print("ERR:PGPASSFILE is not a readable file")
        sys.exit(0)
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o007:
        print("ERR:PGPASSFILE must not be world-accessible (use mode 0600 or 0400)")
        sys.exit(0)
    if st.st_uid == uid and (mode & 0o070):
        print("ERR:PGPASSFILE must have mode 0600 or 0400 (libpq ignores group-accessible files)")
        sys.exit(0)

    # Stage only when ownership or mode would cause libpq to ignore the file
    # (e.g. root-owned Kubernetes Secret under fsGroup). User-owned 0600/0400
    # files — including those reached through a symlinked HOME/data dir — keep
    # their resolved path directly.
    needs_stage = (st.st_uid != uid) or bool(mode & 0o077)
    if not needs_stage:
        print(f"OK:{real}")
        sys.exit(0)

    if st.st_size > MAX_PGPASS_BYTES:
        print("ERR:PGPASSFILE exceeds maximum supported size")
        sys.exit(0)

    with os.fdopen(src_fd, "rb") as src:
        src_fd = -1
        data = src.read(MAX_PGPASS_BYTES + 1)
finally:
    if src_fd >= 0:
        os.close(src_fd)

if len(data) > MAX_PGPASS_BYTES:
    print("ERR:PGPASSFILE exceeds maximum supported size")
    sys.exit(0)

if xdg_rt:
    if not xdg_rt.startswith("/"):
        print("ERR:XDG_RUNTIME_DIR is not an absolute path for PGPASSFILE staging")
        sys.exit(0)
    base = Path(xdg_rt)
    base_create = False
else:
    base = Path(f"/tmp/runtime-{uid}")
    base_create = True

flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
if base_create:
    try:
        base.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        print("ERR:failed to create private runtime directory for PGPASSFILE staging")
        sys.exit(0)
try:
    bfd = os.open(str(base), flags)
except OSError:
    print("ERR:runtime directory is not accessible for PGPASSFILE staging")
    sys.exit(0)
try:
    bst = os.fstat(bfd)
    if not stat.S_ISDIR(bst.st_mode) or bst.st_uid != uid:
        print("ERR:runtime directory is not owned by the session user for PGPASSFILE staging")
        sys.exit(0)
    if base_create:
        os.fchmod(bfd, 0o700)
        bst = os.fstat(bfd)
    if stat.S_IMODE(bst.st_mode) & 0o077:
        print("ERR:runtime directory must have mode 0700 for PGPASSFILE staging")
        sys.exit(0)
finally:
    os.close(bfd)

stage_dir = base / "omop-pg"
try:
    stage_dir.mkdir(mode=0o700, exist_ok=True)
    dfd = os.open(str(stage_dir), flags)
    try:
        dst = os.fstat(dfd)
        if not stat.S_ISDIR(dst.st_mode) or dst.st_uid != uid:
            print("ERR:omop-pg staging directory is not owned by the session user")
            sys.exit(0)
        os.fchmod(dfd, 0o700)
    finally:
        os.close(dfd)
    digest = hashlib.sha256(data).hexdigest()[:16]
    target = stage_dir / f"pgpass-{digest}"
    fd, tmp_name = tempfile.mkstemp(prefix=".pgpass.", dir=str(stage_dir))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    staged_real = os.path.realpath(target)
except OSError:
    print("ERR:failed to stage private 0600 PGPASSFILE copy")
    sys.exit(0)
print(f"OK:{staged_real}")
' "${PGPASSFILE}" "${XDG_RUNTIME_DIR:-}" 2>/dev/null || printf 'ERR:failed to validate PGPASSFILE\n')"
        case "${_omop_pgpass_res}" in
            OK:*)
                _omop_pgpass_path="${_omop_pgpass_res#OK:}"
                if _omop_is_safe_path "${_omop_pgpass_path}"; then
                    _omop_pg_file_canons+=("PGPASSFILE=${_omop_pgpass_path}")
                else
                    _omop_pg_err="staged PGPASSFILE path is invalid"
                fi
                unset _omop_pgpass_path
                ;;
            ERR:*)
                _omop_pg_err="${_omop_pgpass_res#ERR:}"
                ;;
            *)
                _omop_pg_err="failed to validate PGPASSFILE"
                ;;
        esac
        unset _omop_pgpass_res
    fi
fi

for _omop_pg_fvar in PGSERVICEFILE PGSSLROOTCERT; do
    [ -z "${_omop_pg_err}" ] || break
    _omop_pg_fval="${!_omop_pg_fvar:-}"
    [ -n "${_omop_pg_fval}" ] || continue
    if ! _omop_is_safe_path "${_omop_pg_fval}"; then
        _omop_pg_err="${_omop_pg_fvar} is not a valid path"
    else
        _omop_pg_fc="$(_omop_as_user realpath -e -- "${_omop_pg_fval}" 2>/dev/null || true)"
        if [ -z "${_omop_pg_fc}" ] || ! _omop_is_safe_path "${_omop_pg_fc}" \
            || ! _omop_as_user test -f "${_omop_pg_fc}" -a -r "${_omop_pg_fc}" 2>/dev/null; then
            _omop_pg_err="${_omop_pg_fvar} is not a readable file"
        else
            _omop_pg_file_canons+=("${_omop_pg_fvar}=${_omop_pg_fc}")
        fi
        unset _omop_pg_fc
    fi
done
unset _omop_pg_fvar _omop_pg_fval

if [ -n "${_omop_pg_err}" ]; then
    echo "[omop-runtime] WARNING: disabling managed PostgreSQL config (${_omop_pg_err})" >&2
    for _omop_pg_var in "${_omop_pg_vars[@]}"; do
        _omop_clear_var "${_omop_pg_var}"
    done
    export OMOP_PG_CONFIG_ERROR="${_omop_pg_err}"
else
    unset OMOP_PG_CONFIG_ERROR
    for _omop_pg_entry in "${_omop_pg_file_canons[@]}"; do
        _omop_pg_fvar="${_omop_pg_entry%%=*}"
        _omop_pg_fc="${_omop_pg_entry#*=}"
        _omop_export_var "${_omop_pg_fvar}" "${_omop_pg_fc}"
        if [ -z "${_omop_canon_home}" ] || ! _omop_under_dir "${_omop_pg_fc}" "${_omop_canon_home}"; then
            if [ "${_omop_auto_bind}" -eq 1 ]; then
                _omop_bind_append "${_omop_pg_fc}:${_omop_pg_fc}:ro"
            elif [ "${_omop_pg_fvar}" = "PGPASSFILE" ]; then
                echo "[omop-runtime] WARNING: PGPASSFILE (${_omop_pg_fc}) is outside HOME and was not auto-bound because APPTAINER_BIND/APPTAINER_BINDPATH is explicitly overridden" >&2
            fi
        fi
    done
    unset _omop_pg_entry _omop_pg_fvar _omop_pg_fc
    for _omop_pg_var in PGHOST PGPORT PGDATABASE PGUSER PGSSLMODE PGSERVICE PGOPTIONS; do
        _omop_pg_val="${!_omop_pg_var:-}"
        if [ -n "${_omop_pg_val}" ]; then
            _omop_export_var "${_omop_pg_var}" "${_omop_pg_val}"
        fi
    done
fi
unset _omop_pg_vars _omop_pg_err _omop_pg_var _omop_pg_val _omop_pg_file_canons

# OHDSI WebAPI 3 base URL: strict http(s) without leading/trailing whitespace,
# control chars, embedded credentials, query strings, or fragments.
if [ -n "${WEBAPI_URL:-}" ]; then
    _omop_webapi_ok=0
    if [ -n "${_omop_py}" ]; then
        _omop_as_user "${_omop_py}" -I -c '
import sys
from urllib.parse import urlparse
u = sys.argv[1]
if not u or u != u.strip() or len(u) > 2048 or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
    sys.exit(1)
try:
    p = urlparse(u)
    _ = p.port
except ValueError:
    sys.exit(1)
if p.scheme not in {"http", "https"} or not p.hostname:
    sys.exit(1)
if p.username is not None or p.password is not None or p.fragment or p.query:
    sys.exit(1)
' "${WEBAPI_URL}" 2>/dev/null && _omop_webapi_ok=1
    fi
    if [ "${_omop_webapi_ok}" -eq 1 ]; then
        _omop_export_var WEBAPI_URL "${WEBAPI_URL}"
    else
        echo "[omop-runtime] WARNING: ignoring invalid WEBAPI_URL" >&2
        _omop_clear_var WEBAPI_URL
    fi
    unset _omop_webapi_ok
fi

unset _omop_home _omop_py _omop_canon_home _omop_canon_xdg_rt _omop_auto_bind
unset -f _omop_as_user _omop_is_safe_path _omop_has_ctrl _omop_bind_append _omop_under_dir \
    _omop_clear_var _omop_export_var _omop_inspect_ro_dir _omop_wire_ro_dir
