# shellcheck shell=bash
# Sourced by start.sh AFTER 21-apptainer-bindpath.sh and 38-neurodesk-compat.sh
# so Jupyter kernels, terminals, desktop apps, and Apptainer containers inherit
# validated OMOP VRE paths, session-scoped Usagi work dirs, and database/WebAPI
# client configuration.
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh). Unsets all private
# `_omop_*` helpers and variables before returning.

_omop_uid="$(/usr/bin/id -u)"
_omop_home="${HOME:-}"
if [ "${_omop_uid}" -eq 0 ]; then
    _omop_pw="$(getent passwd "${NB_USER:-jovyan}" 2>/dev/null || true)"
    IFS=: read -r _ _ _ _ _ _omop_pw_home _ <<<"${_omop_pw}"
    [ -n "${_omop_pw_home}" ] && _omop_home="${_omop_pw_home}"
    unset _omop_pw _omop_pw_home
fi

_omop_py="/opt/conda/bin/python3"
[ -x "${_omop_py}" ] || _omop_py="$(command -v python3 2>/dev/null || true)"

_omop_as_user() {
    if [ "${_omop_uid}" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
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

# Pre-validate pure-string PostgreSQL client settings so malformed scalars
# fail closed before staging PGPASSFILE.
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

_omop_do_pg_files=0
if [ -z "${_omop_pg_err}" ]; then
    _omop_do_pg_files=1
fi

# Run all filesystem, read-only mount, OA_CONFIG_PATH, USAGI_WORK_DIR,
# DBT_PROFILES_DIR, PGPASSFILE/PGSERVICEFILE/PGSSLROOTCERT, and WEBAPI_URL
# checks in a single isolated python3 invocation as the notebook user.
#
# Trust boundaries enforced inside the validator (all fail-closed):
# - strict_ro=always (WHITERABBIT_EXTRA_JDBC_DIR, executable JARs): refuses
#   user-writable locations (/tmp, /var/tmp, /dev/shm, /opt/conda,
#   XDG_RUNTIME_DIR, HOME), refuses user-owned dirs, and requires ST_RDONLY or
#   a non-user-owned, non-writable tree with no group/other write bits or symlinks.
# - strict_ro=always_assets (OMOP_AGENT_ASSETS_DIR): same fail-closed guarantees,
#   allows in-directory Kubernetes ConfigMap symlinks, and skips recursive tree
#   walks when ST_RDONLY is set (OA_CONFIG_PATH is still individually checked).
# - strict_ro=policy (OMOP_VOCAB_DIR, USAGI_INDEX_DIR, OMOP_ETL_DATA_DIR): when
#   OMOP_REQUIRE_RO_MOUNTS != 0 (default 1), requires ST_RDONLY (blocks user
#   0555 chmod u+w bypass).
# - PGPASSFILE: validates libpq's 0600/0400 requirement and stages a private
#   0600 copy under XDG_RUNTIME_DIR (or /tmp/runtime-<uid>) for root-owned
#   Kubernetes Secret / fsGroup 0440 mounts; rejects world-accessible or
#   user-owned group-accessible files fail-closed.
#
# Output is buffered completely before any env/bind mutation; non-zero exit or
# missing OK completion marker fails closed across all validated settings.
_omop_pg_file_canons=()
if [ -n "${_omop_py}" ]; then
    _omop_batch_rc=0
    _omop_batch_out="$(_omop_as_user "${_omop_py}" -I - \
        "${_omop_home}" \
        "${XDG_RUNTIME_DIR:-}" \
        "${XDG_CACHE_HOME:-}" \
        "${OMOP_REQUIRE_RO_MOUNTS:-1}" \
        "${_omop_auto_bind}" \
        "${OMOP_VOCAB_DIR:-}" \
        "${USAGI_INDEX_DIR:-}" \
        "${OMOP_ETL_DATA_DIR:-}" \
        "${WHITERABBIT_EXTRA_JDBC_DIR:-}" \
        "${OMOP_AGENT_ASSETS_DIR:-}" \
        "${OA_CONFIG_PATH:-}" \
        "${USAGI_WORK_DIR:-}" \
        "${DBT_PROFILES_DIR:-}" \
        "${_omop_do_pg_files}" \
        "${PGPASSFILE:-}" \
        "${PGSERVICEFILE:-}" \
        "${PGSSLROOTCERT:-}" \
        "${WEBAPI_URL:-}" <<'PY' 2>/dev/null
import hashlib
import os
import posixpath
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

(
    omop_home,
    xdg_rt,
    xdg_cache,
    require_ro_mounts,
    auto_bind_s,
    vocab_raw,
    usagi_idx_raw,
    etl_raw,
    jdbc_raw,
    assets_raw,
    oa_raw,
    usagi_work_raw,
    dbt_raw,
    do_pg_files_s,
    pgpass_raw,
    pgservicefile_raw,
    pgsslrootcert_raw,
    webapi_raw,
) = sys.argv[1:19]

auto_bind = auto_bind_s == "1"
do_pg_files = do_pg_files_s == "1"
uid = os.getuid()
SAFE_PATH_RE = re.compile(r"/[A-Za-z0-9._/@+-]+")


def emit(tag, k="", v=""):
    k_s = str(k).replace("\t", " ").replace("\n", " ").replace("\r", " ")
    v_s = str(v).replace("\t", " ").replace("\n", " ").replace("\r", " ")
    sys.stdout.write(f"{tag}\t{k_s}\t{v_s}\n")


def is_safe_path(p):
    if not p or p == "/" or not p.startswith("/"):
        return False
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in p):
        return False
    if not SAFE_PATH_RE.fullmatch(p):
        return False
    padded = f"/{p}/"
    if "/../" in padded or "/./" in padded:
        return False
    return True


def under_dir(child, parent):
    if not parent:
        return False
    parent = parent.rstrip("/")
    if not parent:
        return False
    return child == parent or child.startswith(parent + "/")


def realpath_existing(p):
    try:
        if not os.path.exists(p):
            return ""
        return os.path.realpath(p)
    except OSError:
        return ""


canon_home = realpath_existing(omop_home) if (omop_home and os.path.isdir(omop_home)) else ""
canon_xdg_rt = realpath_existing(xdg_rt) if (xdg_rt and os.path.isdir(xdg_rt)) else ""


def inspect_ro_dir(canon, check_tree, allow_in_dir_symlinks):
    try:
        vfs = os.statvfs(canon)
        st_rdonly = 1 if (vfs.f_flag & getattr(os, "ST_RDONLY", 1)) else 0
        st = os.stat(canon)
    except OSError:
        return 0, 1, 1
    owned = 1 if st.st_uid == uid else 0
    bad_write = 1 if (os.access(canon, os.W_OK) or (st.st_mode & 0o022)) else 0
    if check_tree and not bad_write and not (st_rdonly and allow_in_dir_symlinks):
        prefix = canon.rstrip("/") + "/"
        for root, dirs, files in os.walk(canon, followlinks=False):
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
                    if real != canon and not real.startswith(prefix):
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
    return st_rdonly, owned, bad_write


def wire_ro_dir(var, raw, default_path, strict_ro):
    explicit = 1
    if not raw:
        explicit = 0
        if default_path and os.path.isdir(default_path):
            raw = default_path
        else:
            emit("CLEAR", var)
            return ""
    if not is_safe_path(raw):
        emit("WARN", f"ignoring invalid {var} path")
        emit("CLEAR", var)
        return ""
    canon = realpath_existing(raw)
    if (
        not canon
        or not is_safe_path(canon)
        or not os.path.isdir(canon)
        or not os.access(canon, os.R_OK | os.X_OK)
    ):
        if explicit:
            emit("WARN", f"{var} is not a readable directory; unsetting")
        emit("CLEAR", var)
        return ""
    check_tree = strict_ro in ("always", "always_assets")
    allow_symlinks = strict_ro == "always_assets"
    if check_tree:
        forbidden = ["/tmp", "/var/tmp", "/dev/shm", "/opt/conda"]
        if canon_xdg_rt:
            forbidden.append(canon_xdg_rt)
        if canon_home:
            forbidden.append(canon_home)
        if any(under_dir(canon, base) for base in forbidden):
            emit("WARN", f"refusing {var} inside user-writable location; unsetting")
            emit("CLEAR", var)
            return ""
    st_rdonly, owned, bad_write = inspect_ro_dir(canon, check_tree, allow_symlinks)
    if check_tree:
        if owned == 1:
            emit("WARN", f"refusing {var} ({canon}) owned by the session user; unsetting")
            emit("CLEAR", var)
            return ""
        if st_rdonly != 1 and bad_write == 1:
            emit("WARN", f"refusing writable or untrusted {var} ({canon}); mount read-only (unsetting)")
            emit("CLEAR", var)
            return ""
    elif require_ro_mounts != "0":
        if st_rdonly != 1:
            emit("WARN", f"{var} ({canon}) is not on a read-only mount (ST_RDONLY unset); mount it :ro or set OMOP_REQUIRE_RO_MOUNTS=0 for local dev (unsetting)")
            emit("CLEAR", var)
            return ""
    emit("EXPORT", var, canon)
    if auto_bind:
        emit("BIND_RO", canon)
    elif var == "OMOP_AGENT_ASSETS_DIR":
        emit("WARN", f"{var} ({canon}) was not auto-bound because APPTAINER_BIND/APPTAINER_BINDPATH is explicitly overridden")
    return canon


wire_ro_dir("OMOP_VOCAB_DIR", vocab_raw, "/omop/vocabularies", "policy")
wire_ro_dir("USAGI_INDEX_DIR", usagi_idx_raw, "/omop/usagi-index", "policy")
wire_ro_dir("OMOP_ETL_DATA_DIR", etl_raw, "/omop/etl-data", "policy")
wire_ro_dir("WHITERABBIT_EXTRA_JDBC_DIR", jdbc_raw, "/omop/jdbc-drivers", "always")
validated_assets = wire_ro_dir("OMOP_AGENT_ASSETS_DIR", assets_raw, "/omop/agent-assets", "always_assets")

# OA_CONFIG_PATH (.toml) inside validated OMOP_AGENT_ASSETS_DIR.
oa_explicit = 1
if not oa_raw:
    oa_explicit = 0
    candidate = f"{validated_assets}/omop-config.toml" if validated_assets else ""
    if candidate and os.path.isfile(candidate) and os.access(candidate, os.R_OK):
        oa_raw = candidate

if oa_raw:
    if not validated_assets:
        emit("WARN", "refusing OA_CONFIG_PATH without a validated read-only OMOP_AGENT_ASSETS_DIR; unsetting")
        emit("CLEAR", "OA_CONFIG_PATH")
    elif not is_safe_path(oa_raw):
        emit("WARN", "ignoring invalid OA_CONFIG_PATH; unsetting")
        emit("CLEAR", "OA_CONFIG_PATH")
    else:
        assets_real = os.path.realpath(validated_assets)
        norm = posixpath.normpath(oa_raw)
        prefix = assets_real.rstrip("/") + "/"
        ok_oa = False
        if norm.endswith(".toml") and norm.startswith(prefix) and is_safe_path(norm):
            try:
                real = os.path.realpath(norm)
                st = os.stat(real)
                if (
                    real.startswith(prefix)
                    and stat.S_ISREG(st.st_mode)
                    and os.access(real, os.R_OK)
                    and st.st_uid != uid
                    and not (st.st_mode & 0o022)
                    and not os.access(real, os.W_OK)
                ):
                    ok_oa = True
            except OSError:
                pass
        if ok_oa:
            emit("EXPORT", "OA_CONFIG_PATH", norm)
        else:
            if oa_explicit:
                emit("WARN", "OA_CONFIG_PATH must be a non-user-owned read-only .toml file inside OMOP_AGENT_ASSETS_DIR; unsetting")
            emit("CLEAR", "OA_CONFIG_PATH")
else:
    emit("CLEAR", "OA_CONFIG_PATH")

# Session-scoped writable USAGI_WORK_DIR.
if usagi_work_raw:
    if not is_safe_path(usagi_work_raw):
        emit("WARN", "ignoring invalid USAGI_WORK_DIR")
        emit("CLEAR", "USAGI_WORK_DIR")
    else:
        try:
            os.makedirs(usagi_work_raw, exist_ok=True)
        except OSError:
            pass
        uc = realpath_existing(usagi_work_raw)
        if uc and is_safe_path(uc) and os.path.isdir(uc) and os.access(uc, os.W_OK):
            emit("EXPORT", "USAGI_WORK_DIR", uc)
            if not canon_home or not under_dir(uc, canon_home):
                emit("BIND_RW", uc)
        else:
            emit("WARN", "USAGI_WORK_DIR is not writable; unsetting")
            emit("CLEAR", "USAGI_WORK_DIR")
else:
    usagi_work = ""
    cache_base = xdg_cache or (f"{omop_home}/.cache" if omop_home else "")
    if cache_base:
        sessions_dir = os.path.join(cache_base, "usagi-sessions")
        try:
            os.makedirs(sessions_dir, exist_ok=True)
            now = time.time()
            cutoff = now - 7 * 86400
            entries = []
            for ent in os.scandir(sessions_dir):
                if ent.name.startswith("session-") and ent.is_dir(follow_symlinks=False):
                    try:
                        mtime = ent.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        continue
                    if mtime < cutoff:
                        shutil.rmtree(ent.path, ignore_errors=True)
                    else:
                        entries.append((mtime, ent.path))
            entries.sort(key=lambda item: item[0], reverse=True)
            for _, old_path in entries[20:]:
                shutil.rmtree(old_path, ignore_errors=True)
            usagi_work = tempfile.mkdtemp(prefix="session-", dir=sessions_dir)
            os.chmod(usagi_work, 0o700)
        except OSError:
            usagi_work = ""
    if not usagi_work and xdg_rt and os.path.isdir(xdg_rt) and os.access(xdg_rt, os.W_OK):
        try:
            usagi_work = tempfile.mkdtemp(prefix="usagi-work-", dir=xdg_rt)
            os.chmod(usagi_work, 0o700)
        except OSError:
            usagi_work = ""
    if usagi_work:
        uc = realpath_existing(usagi_work)
        if uc and is_safe_path(uc):
            emit("EXPORT", "USAGI_WORK_DIR", uc)
            if not canon_home or not under_dir(uc, canon_home):
                emit("BIND_RW", uc)

# Optional DBT_PROFILES_DIR.
if dbt_raw:
    if is_safe_path(dbt_raw):
        dc = realpath_existing(dbt_raw)
        if dc and is_safe_path(dc) and os.path.isdir(dc) and os.access(dc, os.R_OK):
            emit("EXPORT", "DBT_PROFILES_DIR", dc)
            if not canon_home or not under_dir(dc, canon_home):
                emit("BIND_RO", dc)
        else:
            emit("WARN", "DBT_PROFILES_DIR is not a readable directory; unsetting")
            emit("CLEAR", "DBT_PROFILES_DIR")
    else:
        emit("WARN", "ignoring invalid DBT_PROFILES_DIR")
        emit("CLEAR", "DBT_PROFILES_DIR")

# PostgreSQL file-backed settings (PGPASSFILE, PGSERVICEFILE, PGSSLROOTCERT).
pg_err = ""
pg_files = []
if do_pg_files and pgpass_raw:
    MAX_PGPASS_BYTES = 1024 * 1024
    if not is_safe_path(pgpass_raw):
        pg_err = "PGPASSFILE is not a valid path"
    else:
        norm = posixpath.normpath(pgpass_raw)
        data = None
        src_fd = -1
        try:
            real = os.path.realpath(norm)
            open_flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
            src_fd = os.open(real, open_flags)
        except OSError:
            pg_err = "PGPASSFILE is not a readable file"
        if not pg_err:
            try:
                st = os.fstat(src_fd)
                if not stat.S_ISREG(st.st_mode):
                    pg_err = "PGPASSFILE is not a readable file"
                else:
                    mode = stat.S_IMODE(st.st_mode)
                    if mode & 0o007:
                        pg_err = "PGPASSFILE must not be world-accessible (use mode 0600 or 0400)"
                    elif st.st_uid == uid and (mode & 0o070):
                        pg_err = "PGPASSFILE must have mode 0600 or 0400 (libpq ignores group-accessible files)"
                    else:
                        needs_stage = (st.st_uid != uid) or bool(mode & 0o077)
                        if not needs_stage:
                            if is_safe_path(real):
                                pg_files.append(("PGPASSFILE", real))
                            else:
                                pg_err = "staged PGPASSFILE path is invalid"
                        elif st.st_size > MAX_PGPASS_BYTES:
                            pg_err = "PGPASSFILE exceeds maximum supported size"
                        else:
                            with os.fdopen(src_fd, "rb") as src:
                                src_fd = -1
                                data = src.read(MAX_PGPASS_BYTES + 1)
                            if len(data) > MAX_PGPASS_BYTES:
                                pg_err = "PGPASSFILE exceeds maximum supported size"
                                data = None
            except OSError:
                pg_err = "PGPASSFILE is not a readable file"
            finally:
                if src_fd >= 0:
                    os.close(src_fd)
        if not pg_err and data is not None:
            if xdg_rt:
                if not xdg_rt.startswith("/"):
                    pg_err = "XDG_RUNTIME_DIR is not an absolute path for PGPASSFILE staging"
                base = Path(xdg_rt)
                base_create = False
            else:
                base = Path(f"/tmp/runtime-{uid}")
                base_create = True
            if not pg_err:
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                if base_create:
                    try:
                        base.mkdir(mode=0o700, exist_ok=True)
                    except OSError:
                        pg_err = "failed to create private runtime directory for PGPASSFILE staging"
            if not pg_err:
                try:
                    bfd = os.open(str(base), flags)
                except OSError:
                    pg_err = "runtime directory is not accessible for PGPASSFILE staging"
                else:
                    try:
                        bst = os.fstat(bfd)
                        if not stat.S_ISDIR(bst.st_mode) or bst.st_uid != uid:
                            pg_err = "runtime directory is not owned by the session user for PGPASSFILE staging"
                        else:
                            if base_create:
                                os.fchmod(bfd, 0o700)
                                bst = os.fstat(bfd)
                            if stat.S_IMODE(bst.st_mode) & 0o077:
                                pg_err = "runtime directory must have mode 0700 for PGPASSFILE staging"
                    finally:
                        os.close(bfd)
            if not pg_err:
                stage_dir = base / "omop-pg"
                try:
                    stage_dir.mkdir(mode=0o700, exist_ok=True)
                    dfd = os.open(str(stage_dir), flags)
                    try:
                        dst = os.fstat(dfd)
                        if not stat.S_ISDIR(dst.st_mode) or dst.st_uid != uid:
                            pg_err = "omop-pg staging directory is not owned by the session user"
                        else:
                            os.fchmod(dfd, 0o700)
                    finally:
                        os.close(dfd)
                    if not pg_err:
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
                        if is_safe_path(staged_real):
                            pg_files.append(("PGPASSFILE", staged_real))
                        else:
                            pg_err = "staged PGPASSFILE path is invalid"
                except OSError:
                    pg_err = "failed to stage private 0600 PGPASSFILE copy"

if do_pg_files and not pg_err:
    for fvar, fval in (("PGSERVICEFILE", pgservicefile_raw), ("PGSSLROOTCERT", pgsslrootcert_raw)):
        if not fval:
            continue
        if not is_safe_path(fval):
            pg_err = f"{fvar} is not a valid path"
            break
        fc = realpath_existing(fval)
        if not fc or not is_safe_path(fc) or not os.path.isfile(fc) or not os.access(fc, os.R_OK):
            pg_err = f"{fvar} is not a readable file"
            break
        pg_files.append((fvar, fc))

if pg_err:
    emit("PG_ERR", pg_err)
elif do_pg_files:
    for fvar, fc in pg_files:
        emit("PG_FILE", fvar, fc)
        if not canon_home or not under_dir(fc, canon_home):
            if auto_bind:
                emit("BIND_RO", fc)
            elif fvar == "PGPASSFILE":
                emit("WARN", f"PGPASSFILE ({fc}) is outside HOME and was not auto-bound because APPTAINER_BIND/APPTAINER_BINDPATH is explicitly overridden")

# OHDSI WebAPI 3 base URL (validated as the session user).
if webapi_raw:
    ok_webapi = False
    if (
        webapi_raw == webapi_raw.strip()
        and len(webapi_raw) <= 2048
        and not any(ord(c) <= 0x20 or ord(c) == 0x7F for c in webapi_raw)
    ):
        try:
            p = urlparse(webapi_raw)
            _ = p.port
            if (
                p.scheme in {"http", "https"}
                and p.hostname
                and p.username is None
                and p.password is None
                and not p.fragment
                and not p.query
            ):
                ok_webapi = True
        except ValueError:
            pass
    if ok_webapi:
        emit("EXPORT", "WEBAPI_URL", webapi_raw)
    else:
        emit("WARN", "ignoring invalid WEBAPI_URL")
        emit("CLEAR", "WEBAPI_URL")

emit("OK")
PY
    )" || _omop_batch_rc=$?
    _omop_batch_ok=0
    _omop_records=()
    if [ "${_omop_batch_rc}" -eq 0 ]; then
        while IFS= read -r _omop_line; do
            [ -n "${_omop_line}" ] || continue
            if [ "${_omop_line}" = $'OK\t\t' ] || [ "${_omop_line}" = "OK" ]; then
                _omop_batch_ok=1
            else
                _omop_records+=("${_omop_line}")
            fi
        done <<<"${_omop_batch_out}"
    fi
    if [ "${_omop_batch_ok}" -eq 1 ]; then
        for _omop_line in "${_omop_records[@]}"; do
            IFS=$'\t' read -r _omop_tag _omop_k _omop_v <<<"${_omop_line}"
            case "${_omop_tag}" in
                WARN)
                    echo "[omop-runtime] WARNING: ${_omop_k}" >&2
                    ;;
                EXPORT)
                    case "${_omop_k}" in
                        OMOP_VOCAB_DIR|USAGI_INDEX_DIR|OMOP_ETL_DATA_DIR|WHITERABBIT_EXTRA_JDBC_DIR|OMOP_AGENT_ASSETS_DIR|OA_CONFIG_PATH|USAGI_WORK_DIR|DBT_PROFILES_DIR|WEBAPI_URL)
                            _omop_export_var "${_omop_k}" "${_omop_v}"
                            ;;
                    esac
                    ;;
                CLEAR)
                    case "${_omop_k}" in
                        OMOP_VOCAB_DIR|USAGI_INDEX_DIR|OMOP_ETL_DATA_DIR|WHITERABBIT_EXTRA_JDBC_DIR|OMOP_AGENT_ASSETS_DIR|OA_CONFIG_PATH|USAGI_WORK_DIR|DBT_PROFILES_DIR|WEBAPI_URL)
                            _omop_clear_var "${_omop_k}"
                            ;;
                    esac
                    ;;
                BIND_RO)
                    _omop_is_safe_path "${_omop_k}" && _omop_bind_append "${_omop_k}:${_omop_k}:ro"
                    ;;
                BIND_RW)
                    _omop_is_safe_path "${_omop_k}" && _omop_bind_append "${_omop_k}:${_omop_k}:rw"
                    ;;
                PG_FILE)
                    case "${_omop_k}" in
                        PGPASSFILE|PGSERVICEFILE|PGSSLROOTCERT)
                            _omop_pg_file_canons+=("${_omop_k}=${_omop_v}")
                            ;;
                    esac
                    ;;
                PG_ERR)
                    [ -z "${_omop_pg_err}" ] && _omop_pg_err="${_omop_k}"
                    ;;
            esac
        done
    else
        for _omop_fail_var in OMOP_VOCAB_DIR USAGI_INDEX_DIR OMOP_ETL_DATA_DIR WHITERABBIT_EXTRA_JDBC_DIR OMOP_AGENT_ASSETS_DIR OA_CONFIG_PATH USAGI_WORK_DIR DBT_PROFILES_DIR WEBAPI_URL; do
            _omop_clear_var "${_omop_fail_var}"
        done
        if [ -z "${_omop_pg_err}" ]; then
            for _omop_pg_fcheck in PGPASSFILE PGSERVICEFILE PGSSLROOTCERT; do
                if [ -n "${!_omop_pg_fcheck:-}" ]; then
                    _omop_pg_err="failed to validate ${_omop_pg_fcheck}"
                    break
                fi
            done
        fi
        unset _omop_fail_var _omop_pg_fcheck
    fi
    unset _omop_batch_rc _omop_batch_out _omop_batch_ok _omop_records _omop_line _omop_tag _omop_k _omop_v
else
    for _omop_fail_var in OMOP_VOCAB_DIR USAGI_INDEX_DIR OMOP_ETL_DATA_DIR WHITERABBIT_EXTRA_JDBC_DIR OMOP_AGENT_ASSETS_DIR OA_CONFIG_PATH USAGI_WORK_DIR DBT_PROFILES_DIR WEBAPI_URL; do
        _omop_clear_var "${_omop_fail_var}"
    done
    if [ -z "${_omop_pg_err}" ]; then
        for _omop_pg_fcheck in PGPASSFILE PGSERVICEFILE PGSSLROOTCERT; do
            if [ -n "${!_omop_pg_fcheck:-}" ]; then
                _omop_pg_err="${_omop_pg_fcheck} validation requires python3"
                break
            fi
        done
    fi
    unset _omop_fail_var _omop_pg_fcheck
fi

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
    done
    unset _omop_pg_entry _omop_pg_fvar _omop_pg_fc
    for _omop_pg_var in PGHOST PGPORT PGDATABASE PGUSER PGSSLMODE PGSERVICE PGOPTIONS; do
        _omop_pg_val="${!_omop_pg_var:-}"
        if [ -n "${_omop_pg_val}" ]; then
            _omop_export_var "${_omop_pg_var}" "${_omop_pg_val}"
        fi
    done
fi

unset _omop_uid _omop_home _omop_py _omop_auto_bind _omop_do_pg_files \
    _omop_pg_vars _omop_pg_err _omop_pg_var _omop_pg_val _omop_pg_file_canons
unset -f _omop_as_user _omop_is_safe_path _omop_has_ctrl _omop_bind_append \
    _omop_clear_var _omop_export_var
