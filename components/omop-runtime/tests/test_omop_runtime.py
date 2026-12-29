"""The omop-runtime component in an assembled omopdesktop session:

- Exposes operator-configured OHDSI web service launcher links (ATLAS 3, Ares,
  Data2Evidence, Hecate, OHDSI Shiny) via /etc/scidesktop/launcher-links.d/.
- Validates read-only shared mounts (Athena vocabularies, Usagi index, ETL data,
  WhiteRabbit extra JDBC drivers), creates a session-scoped writable
  USAGI_WORK_DIR, validates PostgreSQL/WebAPI client env vars fail-closed,
  propagates APPTAINERENV_* and :ro Apptainer bind paths, and works under a
  foreign UID with custom HOME (no /home/jovyan assumption).
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from harness.session import docker, run_once

ALPINE = os.environ.get("SMOKE_ALPINE") or "mirror.gcr.io/library/alpine@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f"
needs_apptainer_pull = pytest.mark.skipif((os.environ.get("SMOKE_APPTAINER") or "1") != "1",
                                          reason="SMOKE_APPTAINER=0")


def test_omop_launcher_links_enabled(session):
    """omopdesktop registers all 5 OHDSI launcher tiles when configured and omits them when unset."""
    run = session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

omop_ids = {"atlas", "ares", "data2evidence", "hecate", "ohdsi-shiny"}
assert [l for l in collect_links(environ={}) if l["id"] in omop_ids] == []

env = {
    "SCIDESKTOP_ATLAS_URL": "https://atlas.example.org/atlas",
    "SCIDESKTOP_ARES_URL": "https://ares.example.org",
    "SCIDESKTOP_DATA2EVIDENCE_URL": "https://d2e.example.org",
    "SCIDESKTOP_HECATE_URL": "https://hecate.example.org",
    "SCIDESKTOP_SHINY_URL": "https://shiny.example.org",
}
links = [l for l in collect_links(environ=env) if l["id"] in omop_ids]
assert [l["id"] for l in links] == ["atlas", "ares", "data2evidence", "hecate", "ohdsi-shiny"], links
assert [l["title"] for l in links] == ["ATLAS 3", "Ares", "Data2Evidence", "Hecate", "OHDSI Shiny"], links
expected_icons = {
    "atlas": "compass",
    "ares": "metrics",
    "data2evidence": "pipeline",
    "hecate": "search",
    "ohdsi-shiny": "dashboard",
}
assert {l["id"]: l["icon"] for l in links} == expected_icons, links
assert len({l["icon"] for l in links}) == len(links), links

# Credential-bearing URLs are rejected.
bad = collect_links(environ={"SCIDESKTOP_ATLAS_URL": "https://user:pass@atlas.example.org"})
assert bad == [], bad
""")
    assert run.returncode == 0, f"omop launcher links: {run.stdout}{run.stderr}"


def test_omop_runtime_mounts_and_foreign_uid(ref):
    """Read-only /omop mounts, session-scoped USAGI_WORK_DIR, PG/WebAPI wiring,
    and APPTAINER_BINDPATH work cleanly under a foreign UID (12345:100) with a
    custom HOME outside /home/jovyan."""
    root = Path(tempfile.mkdtemp(prefix="sdtest-omop-"))
    try:
        for sub in ("vocabularies", "usagi-index", "etl-data", "jdbc-drivers"):
            d = root / sub
            d.mkdir(parents=True)
            (d / "sentinel.txt").write_text(f"{sub}\n")
        for p in [root, *root.rglob("*")]:
            p.chmod(0o555 if p.is_dir() else 0o444)

        script = """
set -e
/usr/local/bin/omop-env-check --json
echo "---ENV---"
printf 'APPTAINERENV_OMOP_VOCAB_DIR=%s\\n' "${APPTAINERENV_OMOP_VOCAB_DIR:-}"
printf 'APPTAINERENV_USAGI_INDEX_DIR=%s\\n' "${APPTAINERENV_USAGI_INDEX_DIR:-}"
printf 'APPTAINERENV_USAGI_WORK_DIR=%s\\n' "${APPTAINERENV_USAGI_WORK_DIR:-}"
printf 'APPTAINERENV_WHITERABBIT_EXTRA_JDBC_DIR=%s\\n' "${APPTAINERENV_WHITERABBIT_EXTRA_JDBC_DIR:-}"
printf 'APPTAINERENV_PGHOST=%s\\n' "${APPTAINERENV_PGHOST:-}"
printf 'APPTAINERENV_WEBAPI_URL=%s\\n' "${APPTAINERENV_WEBAPI_URL:-}"
"""
        run = run_once(
            ref,
            script,
            options=[
                "--network", "none",
                "--user", "12345:100",
                "-e", "HOME=/tmp/foreign-home",
                "-e", "SCIDESKTOP_SLURM=no",
                "-e", "PGHOST=omop-db.internal",
                "-e", "PGPORT=5432",
                "-e", "PGDATABASE=omop_cdm",
                "-e", "PGSSLMODE=require",
                "-e", "WEBAPI_URL=https://webapi.example.org/WebAPI",
                "-v", f"{root}:/omop:ro",
            ],
        )
        assert run.returncode == 0, run.stdout + run.stderr
        json_part, _, env_part = run.stdout.partition("---ENV---\n")
        # Skip any startup log lines before the JSON object.
        json_start = json_part.index("{")
        rep = json.loads(json_part[json_start:])
        assert rep["mounts"]["OMOP_VOCAB_DIR"]["path"] == "/omop/vocabularies", rep
        assert rep["mounts"]["OMOP_VOCAB_DIR"]["read_only"] is True, rep
        assert rep["mounts"]["USAGI_INDEX_DIR"]["path"] == "/omop/usagi-index", rep
        assert rep["mounts"]["OMOP_ETL_DATA_DIR"]["path"] == "/omop/etl-data", rep
        assert rep["mounts"]["WHITERABBIT_EXTRA_JDBC_DIR"]["path"] == "/omop/jdbc-drivers", rep
        assert rep["usagi_work_dir"]["configured"] is True and rep["usagi_work_dir"]["read_only"] is False, rep
        assert rep["postgres"]["configured"] is True and rep["postgres"]["host"] == "omop-db.internal", rep
        assert rep["webapi"]["origin"] == "https://webapi.example.org", rep
        binds = set(rep["apptainer_bindpath"])
        for expected in (
            "/omop/vocabularies:/omop/vocabularies:ro",
            "/omop/usagi-index:/omop/usagi-index:ro",
            "/omop/etl-data:/omop/etl-data:ro",
            "/omop/jdbc-drivers:/omop/jdbc-drivers:ro",
        ):
            assert expected in binds, binds
        assert "APPTAINERENV_OMOP_VOCAB_DIR=/omop/vocabularies" in env_part
        assert "APPTAINERENV_WHITERABBIT_EXTRA_JDBC_DIR=/omop/jdbc-drivers" in env_part
        assert "APPTAINERENV_PGHOST=omop-db.internal" in env_part
        assert "APPTAINERENV_WEBAPI_URL=https://webapi.example.org/WebAPI" in env_part
    finally:
        for p in [root, *root.rglob("*")]:
            try:
                p.chmod(0o755 if p.is_dir() else 0o644)
            except OSError:
                pass
        shutil.rmtree(root, ignore_errors=True)


def test_omop_runtime_root_startup_drops_privileges(ref):
    """Starting as UID 0 exercises the run-as-user branch of 39-omop-runtime.sh
    and creates USAGI_WORK_DIR owned by NB_USER (not root)."""
    root = Path(tempfile.mkdtemp(prefix="sdtest-omop-root-"))
    try:
        (root / "vocabularies").mkdir()
        (root / "vocabularies").chmod(0o555)
        root.chmod(0o555)
        run = run_once(
            ref,
            'set -e; [ "$(id -u)" != "0" ]; [ -n "${USAGI_WORK_DIR}" ]; '
            '[ "$(stat -c %u "${USAGI_WORK_DIR}")" = "$(id -u)" ]; '
            '[ "${OMOP_VOCAB_DIR}" = "/omop/vocabularies" ] && echo ROOT_DROP_OK',
            options=[
                "--network", "none",
                "--user", "0",
                "-e", "SCIDESKTOP_SLURM=no",
                "-v", f"{root}:/omop:ro",
            ],
        )
        assert run.returncode == 0 and "ROOT_DROP_OK" in run.stdout, run.stdout + run.stderr
    finally:
        for p in [root, *root.rglob("*")]:
            try:
                p.chmod(0o755 if p.is_dir() else 0o644)
            except OSError:
                pass
        shutil.rmtree(root, ignore_errors=True)


@needs_apptainer_pull
def test_pgpassfile_visible_inside_apptainer_cleanenv(ref):
    """A 0600 PGPASSFILE mounted outside HOME (matching sciget-cloud v1.2.5's
    /run/omop-pgpass/pgpass) is visible read-only with mode 0600 inside
    `apptainer exec --cleanenv` via APPTAINER_BINDPATH + APPTAINERENV_PGPASSFILE."""
    pgdir = Path(tempfile.mkdtemp(prefix="sdtest-omop-pgpass-"))
    try:
        # Prepare a 0600 pgpass file owned by NB_UID (1000:100), matching
        # sciget-cloud v1.2.5's omop-pgpass-init container. Running as the
        # default jovyan user ensures Apptainer's /etc/passwd lookup succeeds.
        docker(
            "run", "--rm", "--user", "0", "-v", f"{pgdir}:/run/omop-pgpass:rw",
            "--entrypoint", "sh", ref, "-c",
            "printf 'omop-db.internal:5432:omop_cdm:omop_reader:synthetic-sentinel\\n' > /run/omop-pgpass/pgpass "
            "&& chown 1000:100 /run/omop-pgpass /run/omop-pgpass/pgpass "
            "&& chmod 0755 /run/omop-pgpass && chmod 0600 /run/omop-pgpass/pgpass",
            check=True,
        )
        script = """
set -euo pipefail
sb="$(mktemp -d -u /tmp/pgsb.XXXXXX)"
if ! apptainer build --sandbox "${sb}" "docker://${SMOKE_ALPINE}" >/tmp/pgsb.log 2>&1; then
    cat /tmp/pgsb.log >&2
    exit 1
fi
# Verify inside `apptainer exec --cleanenv` that PGPASSFILE is injected,
# readable, mode 0600, matches expected synthetic host, and is mounted :ro by
# Apptainer itself (the host bind into Docker is :rw to prove Apptainer's :ro).
apptainer exec --cleanenv "${sb}" /bin/sh -c '
    set -eu
    [ "${PGPASSFILE:-}" = "/run/omop-pgpass/pgpass" ]
    [ -f "${PGPASSFILE}" ] && [ -r "${PGPASSFILE}" ]
    [ "$(stat -c %a "${PGPASSFILE}")" = "600" ]
    cut -d: -f1-4 "${PGPASSFILE}" | grep -qx "omop-db.internal:5432:omop_cdm:omop_reader"
    ! (echo x >> "${PGPASSFILE}" 2>/dev/null)
    echo APPTAINER_PGPASS_OK
'
"""
        run = run_once(
            ref,
            script,
            options=[
                "--security-opt", "seccomp=unconfined",
                "--security-opt", "apparmor=unconfined",
                "-e", "SCIDESKTOP_SLURM=no",
                "-e", f"SMOKE_ALPINE={ALPINE}",
                "-e", "PGHOST=omop-db.internal",
                "-e", "PGPORT=5432",
                "-e", "PGDATABASE=omop_cdm",
                "-e", "PGUSER=omop_reader",
                "-e", "PGPASSFILE=/run/omop-pgpass/pgpass",
                "-v", f"{pgdir}:/run/omop-pgpass:rw",
            ],
        )
        assert run.returncode == 0 and "APPTAINER_PGPASS_OK" in run.stdout, run.stdout + run.stderr
        assert "synthetic-sentinel" not in run.stdout + run.stderr
    finally:
        docker(
            "run", "--rm", "--user", "0", "-v", f"{pgdir}:/run/omop-pgpass:rw",
            "--entrypoint", "sh", ref, "-c", "rm -rf /run/omop-pgpass/pgpass",
            check=False,
        )
        shutil.rmtree(pgdir, ignore_errors=True)
