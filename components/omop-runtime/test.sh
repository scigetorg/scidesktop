#!/bin/bash
# Component test for omop-runtime: runs on the OS layer as the notebook user.
set -euo pipefail

HOME="$(mktemp -d)"
XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 0700 "${XDG_RUNTIME_DIR}"
export HOME XDG_RUNTIME_DIR
WORK="$(mktemp -d)"
trap 'chmod -R u+w "${WORK}" 2>/dev/null || true; rm -rf "${HOME}" "${XDG_RUNTIME_DIR}" "${WORK}"' EXIT

HOOK=/usr/local/bin/before-notebook.d/39-omop-runtime.sh

# 1. Verify launcher-links drop-in registers all 5 OHDSI services when configured
#    and stays completely empty when unset, rejecting credential-bearing URLs.
/opt/conda/bin/python3 - <<'PY'
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

assert collect_links(environ={}) == []
bad = collect_links(environ={
    "SCIDESKTOP_ATLAS_URL": "https://user:secret@atlas.example.org",
    "SCIDESKTOP_ARES_URL": "javascript:alert(1)",
})
assert bad == [], bad

env = {
    "SCIDESKTOP_ATLAS_URL": "https://atlas.example.org/atlas",
    "SCIDESKTOP_ARES_URL": "https://ares.example.org",
    "SCIDESKTOP_DATA2EVIDENCE_URL": "https://d2e.example.org",
    "SCIDESKTOP_HECATE_URL": "https://hecate.example.org",
    "SCIDESKTOP_SHINY_URL": "https://shiny.example.org",
}
links = collect_links(environ=env)
assert [l["id"] for l in links] == ["atlas", "ares", "data2evidence", "hecate", "ohdsi-shiny"], links
expected_icons = {
    "atlas": "compass",
    "ares": "metrics",
    "data2evidence": "pipeline",
    "hecate": "search",
    "ohdsi-shiny": "dashboard",
}
assert {l["id"]: l["icon"] for l in links} == expected_icons, links
assert len({l["icon"] for l in links}) == len(links), links
assert all(l["category"] == "Scidesktop" and l["icon"] != "external" for l in links), links
PY

# 2. User-owned 0555 directories (not on an ST_RDONLY mount) MUST be rejected
#    under default OMOP_REQUIRE_RO_MOUNTS=1 (blocks chmod u+w bypass!).
mkdir -p "${WORK}/vocab" "${WORK}/usagi-idx" "${WORK}/etl" "${WORK}/jdbc"
chmod 0555 "${WORK}/vocab" "${WORK}/usagi-idx" "${WORK}/etl" "${WORK}/jdbc"
bash -c "
    _SCIDESKTOP_BINDPATH_AUTO=1
    OMOP_VOCAB_DIR='${WORK}/vocab'
    APPTAINERENV_OMOP_VOCAB_DIR='${WORK}/vocab'
    . '${HOOK}'
    [ -z \"\${OMOP_VOCAB_DIR:-}\" ]
    [ -z \"\${APPTAINERENV_OMOP_VOCAB_DIR:-}\" ]
"

# 3. With explicit dev opt-out OMOP_REQUIRE_RO_MOUNTS=0, data mounts bind :ro
#    into Apptainer while JDBC in user-writable /tmp or /opt/conda is STILL refused.
out="$(
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    OMOP_REQUIRE_RO_MOUNTS=0 \
    OMOP_VOCAB_DIR="${WORK}/vocab" \
    USAGI_INDEX_DIR="${WORK}/usagi-idx" \
    OMOP_ETL_DATA_DIR="${WORK}/etl" \
    WHITERABBIT_EXTRA_JDBC_DIR="${WORK}/jdbc" \
    PGHOST="db1.internal,db2.internal" \
    PGPORT="5432,5433" \
    PGDATABASE="omop_cdm" \
    PGSSLMODE="verify-full" \
    WEBAPI_URL="https://webapi.example.org/WebAPI" \
    USAGI_HEAP="4g" \
    bash -c ". '${HOOK}'; /usr/local/bin/omop-env-check --json"
)"
/opt/conda/bin/python3 - "${out}" "${WORK}" <<'PY'
import json, sys
rep = json.loads(sys.argv[1])
work = sys.argv[2]
assert rep["cdm_version"] == "5.5", rep
assert rep["mounts"]["OMOP_VOCAB_DIR"]["path"] == f"{work}/vocab", rep
assert rep["mounts"]["USAGI_INDEX_DIR"]["path"] == f"{work}/usagi-idx", rep
assert rep["mounts"]["OMOP_ETL_DATA_DIR"]["path"] == f"{work}/etl", rep
# JDBC inside /tmp must always be refused fail-closed even with OMOP_REQUIRE_RO_MOUNTS=0.
assert rep["mounts"]["WHITERABBIT_EXTRA_JDBC_DIR"]["configured"] is False, rep
assert rep["usagi_work_dir"]["configured"] is True, rep
assert rep["postgres"]["configured"] is True and rep["postgres"]["error"] is None, rep
assert rep["postgres"]["host"] == "db1.internal,db2.internal", rep
assert rep["postgres"]["port"] == "5432,5433", rep
assert rep["webapi"]["origin"] == "https://webapi.example.org", rep
binds = set(rep["apptainer_bindpath"])
assert f"{work}/vocab:{work}/vocab:ro" in binds, binds
assert f"{work}/usagi-idx:{work}/usagi-idx:ro" in binds, binds
assert f"{work}/etl:{work}/etl:ro" in binds, binds
PY

# JDBC under /opt/conda or /dev/shm is also refused.
for bad_jdbc in /opt/conda /dev/shm "${XDG_RUNTIME_DIR}"; do
    bash -c "
        WHITERABBIT_EXTRA_JDBC_DIR='${bad_jdbc}'
        . '${HOOK}'
        [ -z \"\${WHITERABBIT_EXTRA_JDBC_DIR:-}\" ]
    "
done

# 4. Invalid PGPORT (including 64-bit integer overflow!) disables managed
#    PostgreSQL config as a unit and sets OMOP_PG_CONFIG_ERROR.
for bad_port in 99999 0 05432 99999999999999999999999 9223372036854775808; do
    bash -c "
        PGHOST='db.internal'
        PGPORT='${bad_port}'
        PGDATABASE='omop'
        APPTAINERENV_PGHOST='db.internal'
        . '${HOOK}'
        [ -z \"\${PGHOST:-}\" ]
        [ -z \"\${PGPORT:-}\" ]
        [ -z \"\${PGDATABASE:-}\" ]
        [ -z \"\${APPTAINERENV_PGHOST:-}\" ]
        [ -n \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
    "
done

# 5. Credential-bearing or newline-padded WEBAPI_URL is rejected fail-closed.
for bad_url in \
    $'https://webapi.example.org/WebAPI\n' \
    ' https://webapi.example.org/WebAPI' \
    'https://user:supersecret@webapi.example.org/WebAPI' \
    'https://webapi.example.org/WebAPI?token=abc'; do
    bash -c '
        WEBAPI_URL="$1"
        APPTAINERENV_WEBAPI_URL="https://stale.example.org"
        . "$2"
        [ -z "${WEBAPI_URL:-}" ]
        [ -z "${APPTAINERENV_WEBAPI_URL:-}" ]
    ' _ "${bad_url}" "${HOOK}"
done

# 6. Pre-existing :rw bind for a read-only OMOP path is upgraded to :ro (not silently dropped).
upgraded="$(
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    OMOP_REQUIRE_RO_MOUNTS=0 \
    APPTAINER_BINDPATH="/data,${WORK}/vocab:${WORK}/vocab:rw" \
    OMOP_VOCAB_DIR="${WORK}/vocab" \
    bash -c ". '${HOOK}'; printf '%s' \"\${APPTAINER_BINDPATH}\""
)"
[ "${upgraded}" = "/data,${WORK}/vocab:${WORK}/vocab:ro" ]

# 7. Explicit empty APPTAINER_BINDPATH="" opt-out is respected.
bash -c "
    APPTAINER_BINDPATH=''
    OMOP_REQUIRE_RO_MOUNTS=0
    OMOP_VOCAB_DIR='${WORK}/vocab'
    . '${HOOK}'
    [ -z \"\${APPTAINER_BINDPATH}\" ]
"

# 8. Concurrent sessions receive distinct USAGI_WORK_DIR directories and
#    PLOOMBER_STATS_ENABLED defaults to false.
d1="$(bash -c ". '${HOOK}'; printf '%s' \"\${USAGI_WORK_DIR}\"")"
d2="$(bash -c ". '${HOOK}'; printf '%s' \"\${USAGI_WORK_DIR}\"")"
[ -n "${d1}" ] && [ -n "${d2}" ] && [ "${d1}" != "${d2}" ]
[ "$(bash -c ". '${HOOK}'; printf '%s' \"\${PLOOMBER_STATS_ENABLED}\"")" = "false" ]

# 9. Thin profile/bashrc defaults preserve user-exported OMOP_CDM_VERSION.
[ "$(bash -c '. /etc/profile.d/omop-runtime.sh; echo "${OMOP_CDM_VERSION}:${PLOOMBER_STATS_ENABLED}"')" = "5.5:false" ]
[ "$(OMOP_CDM_VERSION=5.4 bash -c '. /etc/profile.d/omop-runtime.sh; echo "${OMOP_CDM_VERSION}"')" = "5.4" ]

# 10. OMOP_AGENT_ASSETS_DIR & OA_CONFIG_PATH: root-owned read-only assets
#     (including ConfigMap-style in-dir ..data symlinks) bind :ro and export
#     the logical OA_CONFIG_PATH; user-owned/tmp/non-toml/escaping paths fail
#     closed even when OMOP_REQUIRE_RO_MOUNTS=0.
out_assets="$(
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    bash -c ". '${HOOK}'; /usr/local/bin/omop-env-check --json; printf -- '---OA---%s\n' \"\${APPTAINERENV_OA_CONFIG_PATH:-}\""
)"
/opt/conda/bin/python3 - "${out_assets}" <<'PY'
import json, sys
raw, _, oa_env = sys.argv[1].partition("---OA---")
rep = json.loads(raw)
assert rep["mounts"]["OMOP_AGENT_ASSETS_DIR"]["path"] == "/omop/test-agent-assets", rep
assert rep["oa_config_path"]["path"] == "/omop/test-agent-assets/omop-config.toml", rep
assert rep["oa_config_path"]["readable"] is True and rep["oa_config_path"]["read_only"] is True, rep
assert "/omop/test-agent-assets:/omop/test-agent-assets:ro" in rep["apptainer_bindpath"], rep
# Exported OA_CONFIG_PATH must preserve the logical path (not ..2026_12_22 target).
assert oa_env.strip() == "/omop/test-agent-assets/omop-config.toml", oa_env
PY

# Explicit non-.toml or escaping symlink OA_CONFIG_PATH is rejected fail-closed.
for bad_oa in /omop/test-agent-assets/bad.txt /etc/hostname /omop/test-agent-assets/../etc/hostname; do
    bash -c "
        OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets
        OA_CONFIG_PATH='${bad_oa}'
        APPTAINERENV_OA_CONFIG_PATH='/stale.toml'
        . '${HOOK}'
        [ -z \"\${OA_CONFIG_PATH:-}\" ]
        [ -z \"\${APPTAINERENV_OA_CONFIG_PATH:-}\" ]
    "
done
bash -c "
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets-escape
    . '${HOOK}'
    [ -z \"\${OMOP_AGENT_ASSETS_DIR:-}\" ]
    [ -z \"\${OA_CONFIG_PATH:-}\" ]
"
bash -c "
    OMOP_REQUIRE_RO_MOUNTS=0
    OMOP_AGENT_ASSETS_DIR='${WORK}/vocab'
    . '${HOOK}'
    [ -z \"\${OMOP_AGENT_ASSETS_DIR:-}\" ]
"

# 11. PGPASSFILE hardening:
#     - user-owned 0600 and 0400 pass and bind :ro when outside $HOME
#     - user-owned 0600 reached via a symlinked parent dir passes with XDG_RUNTIME_DIR unset (H1)
#     - world-accessible (0644) and user-owned group-accessible (0640) disable PG as a unit
#     - Kubernetes fsGroup 0440 + ..data symlink stages an atomic 0600 content-hashed copy
#       in XDG_RUNTIME_DIR (or /tmp/runtime-<uid> fallback when XDG_RUNTIME_DIR is unset)
#     - loose XDG_RUNTIME_DIR (0750), missing XDG_RUNTIME_DIR, and pre-existing omop-pg symlink fail closed
#     - explicit APPTAINER_BINDPATH override warns for both PGPASSFILE and OMOP_AGENT_ASSETS_DIR
printf 'db.internal:5432:omop:reader:synthetic\n' > "${WORK}/pgpass_600"
chmod 0600 "${WORK}/pgpass_600"
printf 'db.internal:5432:omop:reader:synthetic\n' > "${WORK}/pgpass_400"
chmod 0400 "${WORK}/pgpass_400"
printf 'db.internal:5432:omop:reader:synthetic\n' > "${WORK}/pgpass_640"
chmod 0640 "${WORK}/pgpass_640"
printf 'db.internal:5432:omop:reader:synthetic\n' > "${WORK}/pgpass_644"
chmod 0644 "${WORK}/pgpass_644"
ln -s "${WORK}" "${WORK}/linked-parent"

for good_pg in "${WORK}/pgpass_600" "${WORK}/pgpass_400"; do
    bash -c "
        _SCIDESKTOP_BINDPATH_AUTO=1
        PGHOST=db.internal PGPASSFILE='${good_pg}'
        . '${HOOK}'
        [ \"\${PGPASSFILE}\" = '${good_pg}' ]
        [ \"\${APPTAINERENV_PGPASSFILE}\" = '${good_pg}' ]
        [[ \",\${APPTAINER_BINDPATH},\" == *\",${good_pg}:${good_pg}:ro,\"* ]]
    "
done

# User-owned 0600 PGPASSFILE reached via a symlinked directory works even when
# XDG_RUNTIME_DIR is unset (e.g. HPC symlinked $HOME or ~/data).
bash -c "
    unset XDG_RUNTIME_DIR
    _SCIDESKTOP_BINDPATH_AUTO=1
    PGHOST=db.internal PGPASSFILE='${WORK}/linked-parent/pgpass_600'
    . '${HOOK}'
    [ \"\${PGPASSFILE}\" = '${WORK}/pgpass_600' ]
    [ \"\${APPTAINERENV_PGPASSFILE}\" = '${WORK}/pgpass_600' ]
    [ -z \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
"

for bad_pg in "${WORK}/pgpass_640" "${WORK}/pgpass_644"; do
    bash -c "
        PGHOST=db.internal PGPASSFILE='${bad_pg}' APPTAINERENV_PGPASSFILE='${bad_pg}'
        . '${HOOK}'
        [ -z \"\${PGHOST:-}\" ]
        [ -z \"\${PGPASSFILE:-}\" ]
        [ -z \"\${APPTAINERENV_PGPASSFILE:-}\" ]
        [ -n \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
    "
done

staged_pg="$(
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    PGHOST=db.internal \
    PGPASSFILE=/omop/test-pgpass-k8s/pgpass \
    bash -c ". '${HOOK}'; printf '%s|%s|%s' \"\${PGPASSFILE}\" \"\${APPTAINERENV_PGPASSFILE}\" \"\${APPTAINER_BINDPATH}\""
)"
IFS='|' read -r spg apg sbind <<<"${staged_pg}"
[[ "${spg}" =~ ^${XDG_RUNTIME_DIR}/omop-pg/pgpass-[0-9a-f]{16}$ ]]
[ "${apg}" = "${spg}" ]
[ "$(stat -c '%a %u' "${spg}")" = "600 $(id -u)" ]
[[ ",${sbind}," == *",${spg}:${spg}:ro,"* ]]

# When XDG_RUNTIME_DIR is unset, K8s Secret staging falls back cleanly to /tmp/runtime-<uid>.
fallback_pg="$(
    unset XDG_RUNTIME_DIR
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    PGHOST=db.internal \
    PGPASSFILE=/omop/test-pgpass-k8s/pgpass \
    bash -c ". '${HOOK}'; printf '%s' \"\${PGPASSFILE}\""
)"
[[ "${fallback_pg}" =~ ^/tmp/runtime-$(id -u)/omop-pg/pgpass-[0-9a-f]{16}$ ]]
[ "$(stat -c '%a %u' "/tmp/runtime-$(id -u)")" = "700 $(id -u)" ]
[ "$(stat -c '%a %u' "${fallback_pg}")" = "600 $(id -u)" ]
rm -rf "/tmp/runtime-$(id -u)"

# Loose XDG_RUNTIME_DIR (0750), missing XDG_RUNTIME_DIR, and pre-existing omop-pg symlink fail closed.
loose_rt="$(mktemp -d)"
chmod 0750 "${loose_rt}"
bash -c "
    XDG_RUNTIME_DIR='${loose_rt}' PGHOST=db.internal PGPASSFILE=/omop/test-pgpass-k8s/pgpass
    . '${HOOK}'
    [ -z \"\${PGHOST:-}\" ] && [ -z \"\${PGPASSFILE:-}\" ] && [ -n \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
"
rm -rf "${loose_rt}"

bash -c "
    XDG_RUNTIME_DIR='${WORK}/missing-rt' PGHOST=db.internal PGPASSFILE=/omop/test-pgpass-k8s/pgpass
    . '${HOOK}'
    [ -z \"\${PGHOST:-}\" ] && [ -z \"\${PGPASSFILE:-}\" ] && [ -n \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
"

symlink_rt="$(mktemp -d)"
chmod 0700 "${symlink_rt}"
ln -s /tmp "${symlink_rt}/omop-pg"
bash -c "
    XDG_RUNTIME_DIR='${symlink_rt}' PGHOST=db.internal PGPASSFILE=/omop/test-pgpass-k8s/pgpass
    . '${HOOK}'
    [ -z \"\${PGHOST:-}\" ] && [ -z \"\${PGPASSFILE:-}\" ] && [ -n \"\${OMOP_PG_CONFIG_ERROR:-}\" ]
"
rm -rf "${symlink_rt}"

# Explicit APPTAINER_BINDPATH="" warns for both PGPASSFILE and OMOP_AGENT_ASSETS_DIR.
warn_out="$(
    APPTAINER_BINDPATH='' \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    PGHOST=db.internal \
    PGPASSFILE="${WORK}/pgpass_600" \
    bash -c ". '${HOOK}'" 2>&1
)"
grep -q "PGPASSFILE.*was not auto-bound" <<<"${warn_out}"
grep -q "OMOP_AGENT_ASSETS_DIR.*was not auto-bound" <<<"${warn_out}"

# 12. Trailing-newline paths must be rejected before any filesystem creation.
nl_target="${WORK}/usagi-nl-bad"
bash -ec '
    USAGI_WORK_DIR="$1"
    OMOP_VOCAB_DIR="$2"
    . "$3"
    [ -z "${USAGI_WORK_DIR:-}" ]
    [ -z "${OMOP_VOCAB_DIR:-}" ]
' _ "${nl_target}"$'\n' "${WORK}/vocab"$'\n' "${HOOK}"
[ ! -e "${nl_target}" ] && [ ! -e "${nl_target}"$'\n' ]

# 13. Missing or failing python3 fails closed across PGPASSFILE, PGSERVICEFILE,
#     and PGSSLROOTCERT even when the target files are valid and readable.
printf '[omop]\nhost=db.internal\n' > "${WORK}/pg_service.conf"
printf -- '-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n' > "${WORK}/root.crt"
chmod 0644 "${WORK}/pg_service.conf" "${WORK}/root.crt"
declare -A pg_valid_fixture=(
    [PGPASSFILE]="${WORK}/pgpass_600"
    [PGSERVICEFILE]="${WORK}/pg_service.conf"
    [PGSSLROOTCERT]="${WORK}/root.crt"
)
fake_bin="$(mktemp -d)"
printf '#!/bin/sh\nexit 1\n' > "${fake_bin}/python3"
chmod 0755 "${fake_bin}/python3"
for pg_fvar in PGPASSFILE PGSERVICEFILE PGSSLROOTCERT; do
    # Failing python3 must fail closed with validator error.
    bash -ec '
        export PGHOST=db.internal
        export "$1=$2"
        tmp_hook="$(mktemp)"
        trap "rm -f \"\${tmp_hook}\"" EXIT
        sed -E "s|^_omop_py=.*|_omop_py=\"$3\"|; s|^\[ -x \"\\\$\{_omop_py\}\" \].*||" "$4" > "${tmp_hook}"
        . "${tmp_hook}"
        [ -z "${PGHOST:-}" ]
        [ -z "${!1:-}" ]
        [ "${OMOP_PG_CONFIG_ERROR:-}" = "failed to validate $1" ]
    ' _ "${pg_fvar}" "${pg_valid_fixture[${pg_fvar}]}" "${fake_bin}/python3" "${HOOK}"
    # Missing python3 (both interpreter-selection lines overridden) must fail closed
    # with the missing-interpreter error rather than falling back to PATH python3.
    bash -ec '
        export PGHOST=db.internal
        export "$1=$2"
        tmp_hook="$(mktemp)"
        trap "rm -f \"\${tmp_hook}\"" EXIT
        sed -E "s|^_omop_py=.*|_omop_py=\"\"|; s|^\[ -x \"\\\$\{_omop_py\}\" \].*||" "$3" > "${tmp_hook}"
        . "${tmp_hook}"
        [ -z "${PGHOST:-}" ]
        [ -z "${!1:-}" ]
        [ "${OMOP_PG_CONFIG_ERROR:-}" = "$1 validation requires python3" ]
    ' _ "${pg_fvar}" "${pg_valid_fixture[${pg_fvar}]}" "${HOOK}"
done
rm -rf "${fake_bin}"

# 14. PGPASSFILE rejects FIFOs without blocking (O_NONBLOCK + fstat S_ISREG)
#     and enforces the exact 1 MiB staging-size cap (1048576 passes, 1048577 fails).
mkfifo -m 0600 "${WORK}/pgpass_fifo"
timeout -k 1 5 bash -ec "
    PGHOST=db.internal PGPASSFILE='${WORK}/pgpass_fifo'
    . '${HOOK}'
    [ -z \"\${PGHOST:-}\" ]
    [ -z \"\${PGPASSFILE:-}\" ]
    [ \"\${OMOP_PG_CONFIG_ERROR:-}\" = 'PGPASSFILE is not a readable file' ]
"
staged_1m="$(
    _SCIDESKTOP_BINDPATH_AUTO=1 \
    PGHOST=db.internal \
    PGPASSFILE=/omop/test-pgpass-k8s/pgpass-1m \
    bash -ec ". '${HOOK}'; [ -z \"\${OMOP_PG_CONFIG_ERROR:-}\" ]; printf '%s' \"\${PGPASSFILE}\""
)"
[[ "${staged_1m}" =~ ^${XDG_RUNTIME_DIR}/omop-pg/pgpass-[0-9a-f]{16}$ ]]
[ "$(stat -c '%s %a %u' "${staged_1m}")" = "1048576 600 $(id -u)" ]
bash -ec "
    PGHOST=db.internal PGPASSFILE=/omop/test-pgpass-k8s/pgpass-over-1m
    . '${HOOK}'
    [ -z \"\${PGHOST:-}\" ]
    [ -z \"\${PGPASSFILE:-}\" ]
    [ \"\${OMOP_PG_CONFIG_ERROR:-}\" = 'PGPASSFILE exceeds maximum supported size' ]
"

# 15. Manifest exists and is valid JSON.
/opt/conda/bin/python3 -c 'import json; d = json.load(open("/opt/scidesktop/manifest.d/omop-runtime.json")); assert "omop-runtime" in d'
