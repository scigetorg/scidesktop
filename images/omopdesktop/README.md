# omopdesktop

`scidesktop` for the Observational Medical Outcomes Partnership (OMOP) Virtual
Research Environment (VRE), targeting **OMOP CDM v5.5** by default. It keeps
shared multi-user OHDSI web services (ATLAS 3 / WebAPI 3, Ares, Data2Evidence,
Hecate, shared Shiny Server) outside the per-user desktop and wires the
container as a client alongside NeuroContainers OMOP tools and a locked Python
3.13 OMOP/SQL Jupyter kernel.

## Components

| Component | What it adds |
| --- | --- |
| `sciget-omop` | Pre-registers the `omop` domain catalog (disabled until published to `apps-catalog/domains.json`) alongside the active `datascience` companion catalog (`postgresanalytics`, `rstudio`, and `datascience/eessi.json`). |
| `omop-env` | Locked Python 3.13 **OMOP** Jupyter kernel (`/opt/omop-env`) with `duckdb`, `duckdb-engine`, `sqlalchemy`, `jupysql`, `psycopg[binary]`, `pyomop`, `sqlglot`, `pandas`, `polars`, `pyarrow`, `scipy`, `statsmodels`, `scikit-learn`, `matplotlib`, `seaborn`, `plotly`, `altair`, `httpx`, `requests`, `openpyxl`, `tabulate`, `pyyaml`, and `watermark`, plus EESSI `R + CRAN` metadata. |
| `omop-runtime` | External OHDSI launcher tiles (`/etc/scidesktop/launcher-links.d/omop-services.json`), startup hook (`39-omop-runtime.sh`) validating read-only shared mounts and Apptainer bind/env propagation, session-scoped `USAGI_WORK_DIR`, PostgreSQL/WebAPI validation, and `omop-env-check`. |
| `omop-agents` | Domain `AGENTS.md` instructions (synthetic/open-data-only governance, vocabulary licensing, human-in-the-loop Usagi/HADES review) and opt-in, default-off MCP/ACP scaffolding (`OMOP_AGENTS_ENABLE=1`, `omop-mcp-status`, `/opt/omop-agents/templates/`) for Groundworkers and OHDSI Study Agent. |

## External OHDSI service launcher tiles

Set any of the following environment variables on the session container to
expose corresponding external tiles under **Scidesktop** in JupyterLab's
launcher (ignored on non-`omopdesktop` flavours; credential-bearing URLs are
rejected):

| Variable | Tile |
| --- | --- |
| `SCIDESKTOP_ATLAS_URL` | **ATLAS 3** |
| `SCIDESKTOP_ARES_URL` | **Ares** |
| `SCIDESKTOP_DATA2EVIDENCE_URL` | **Data2Evidence** |
| `SCIDESKTOP_HECATE_URL` | **Hecate** |
| `SCIDESKTOP_SHINY_URL` | **OHDSI Shiny** |

## Shared mounts, Usagi, PostgreSQL, and WebAPI

Operators should mount shared OMOP resources **read-only** into the desktop
container (true read-only enforcement is the container mount boundary;
`39-omop-runtime.sh` verifies read-only status fail-closed at startup and
binds each approved directory `:ro` into Apptainer):

| Variable | Default mount | Notes |
| --- | --- | --- |
| `OMOP_VOCAB_DIR` | `/omop/vocabularies` | Read-only Athena standardised vocabularies. |
| `USAGI_INDEX_DIR` | `/omop/usagi-index` | Read-only pre-built Usagi Lucene/BerkeleyDB index. |
| `OMOP_ETL_DATA_DIR` | `/omop/etl-data` | Read-only ETL training source datasets (e.g. MIMIC-IV Demo, Synthea CSVs). |
| `WHITERABBIT_EXTRA_JDBC_DIR` | `/omop/jdbc-drivers` | Optional extra JDBC drivers (trusted executable JARs; always refused if writable or inside `$HOME`/`/tmp`). |
| `USAGI_WORK_DIR` | auto per-session under `$XDG_CACHE_HOME/usagi-sessions/` | Writable per-session directory so Usagi 1.4.3 can symlink read-only `USAGI_INDEX_DIR` without colliding across concurrent sessions. |
| `DBT_PROFILES_DIR` | `~/.dbt` (dbt default) | Optional dbt profiles directory; bound into Apptainer if outside `$HOME`. |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE`, `PGPASSFILE` | unset | Validated as a unit (invalid values disable managed PG config and set `OMOP_PG_CONFIG_ERROR`). Use `~/.pgpass` (`chmod 0600`) or `PGPASSFILE` for passwords rather than `PGPASSWORD`. |
| `WEBAPI_URL` | unset | OHDSI WebAPI 3 base URL (`http`/`https`, no embedded credentials or query strings). |
| `OMOP_CDM_VERSION` | `5.5` | Target CDM version propagated to session and Apptainer tools. |
| `OMOP_REQUIRE_RO_MOUNTS` | `1` | Set to `0` only for local dev when data mounts are not mounted read-only (JDBC drivers still require read-only). |

Run `omop-env-check` (or `omop-env-check --json`) inside a session to inspect
all detected mounts, sanitized service origins, and Apptainer bind paths.

## Catalog activation

While the `omop` domain is being published to `apps-catalog/domains.json`,
`sciget-omop` keeps `omop` pre-registered with `"use": false` and uses
`datascience` as the active companion catalog. Do not run `sciget catalog use
omop` before `omop` is published to `domains.json` (that writes a persistent
user override that causes `sciget find` to fail until `sciget catalog unuse
omop` is run). Once published, flip `"use": true` in
`components/sciget-omop/rootfs/etc/sciget/catalogs.json` (or mount an updated
system `/etc/sciget/catalogs.json`) so both `sciget` and `eessi-catalog`
activate the `omop` domain system-wide.

## Agentic OMOP workflows (opt-in)

Automatic MCP configuration for **Groundworkers** and **OHDSI Study Agent** is
disabled by default pending LLM governance review. To opt in once approved,
set `OMOP_AGENTS_ENABLE=1` with HTTPS endpoint URLs
(`OMOP_GROUNDWORKERS_MCP_URL`, `OMOP_STUDY_AGENT_MCP_URL`) and optional
session API key env vars (`OMOP_GROUNDWORKERS_API_KEY`,
`OMOP_STUDY_AGENT_API_KEY`). No model or credential is hardcoded or written to
disk. Note that `OMOP_AGENTS_ENABLE` controls automatic agent wiring only;
governance enforcement relies on network egress controls and endpoint
authentication. Run `omop-mcp-status` to check status.

```sh
docker buildx bake omopdesktop
./test/image-smoke.sh omopdesktop
```
