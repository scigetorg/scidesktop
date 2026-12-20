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
assert all(l["category"] == "Scidesktop" and l["icon"] == "external" for l in links), links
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

# 10. Manifest exists and is valid JSON.
/opt/conda/bin/python3 -c 'import json; d = json.load(open("/opt/scidesktop/manifest.d/omop-runtime.json")); assert "omop-runtime" in d'
