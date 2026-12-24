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
| `sciget-omop` | Configures the `omop` domain catalog (priority 1, `omop/apps.json` and `omop/eessi.json`) alongside the `datascience` companion catalog (priority 2, `postgresanalytics`, `rstudio`, and `datascience/eessi.json`). |
| `omop-env` | Locked Python 3.13 **OMOP** Jupyter kernel (`/opt/omop-env`) with `duckdb`, `duckdb-engine`, `sqlalchemy`, `jupysql`, `psycopg[binary]`, `pyomop`, `sqlglot`, `pandas`, `polars`, `pyarrow`, `scipy`, `statsmodels`, `scikit-learn`, `matplotlib`, `seaborn`, `plotly`, `altair`, `httpx`, `requests`, `openpyxl`, `tabulate`, `pyyaml`, and `watermark`, plus EESSI `R + CRAN` metadata. Plotly and Altair charts are drawn without asking an outside host for scripts; a notebook grows by about 1 MB for each Altair chart saved in it, because the chart carries its scripts. |
| `jupyterlab-tabular-viewer` | Opens Parquet, `.xlsx` and SQLite files as tables in JupyterLab ([limits](../../docs/viewers.md#using-them)) |
| `omop-runtime` | External OHDSI launcher tiles (`/etc/scidesktop/launcher-links.d/omop-services.json`), startup hook (`39-omop-runtime.sh`) validating read-only shared mounts and Apptainer bind/env propagation, session-scoped `USAGI_WORK_DIR`, PostgreSQL/WebAPI validation, and `omop-env-check`. |
| `omop-agents` | Domain `AGENTS.md` instructions (synthetic/open-data-only governance, vocabulary licensing, human-in-the-loop Usagi/HADES review) and opt-in, default-off MCP/ACP scaffolding (`OMOP_AGENTS_ENABLE=1`, `omop-mcp-status`, `/opt/omop-agents/templates/`) for Groundworkers and OHDSI Study Agent. |

## External OHDSI service launcher tiles

When the session container has internet connectivity, JupyterLab's launcher
automatically includes a **Webapps** tile under **Scidesktop** opening
[OMOP Webapps](https://omopapps.sciget.org/) in a new browser tab (hidden
automatically in offline/air-gapped environments; override or disable with
`SCIDESKTOP_WEBAPPS_URL`).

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

## Catalog configuration

`sciget-omop` enables both the `omop` domain catalog (priority 1) and the
`datascience` companion catalog (priority 2) system-wide in
`/etc/sciget/catalogs.json`, so both `sciget` and `eessi-catalog` automatically
sync `omop` (`omop/apps.json` and `omop/eessi.json`) alongside `datascience`.

## HADES in R

HADES comes from the `ohdsihades` NeuroContainer. Run it from a JupyterLab
terminal, in the folder that holds the study code:

```sh
sciget refresh                               # once in a new home folder
sciget exec ohdsihades/1.23.0 R              # interactive R with HADES
sciget exec ohdsihades/1.23.0 Rscript study.R
```

The `rstudio` NeuroContainer and EESSI's RStudio Server bring their own R and
do not contain HADES. Use them to edit files in the home folder, and run the
code with the commands above. The container includes a synthetic dataset that
needs no download:
`Eunomia::getDatabaseFile("GiBleed", cdmVersion = "5.5", overwrite = FALSE)`.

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

`pyomop` also includes an MCP server, `/opt/omop-env/bin/pyomop-mcp-server`
(stdio only). No agent is configured to use it, with or without
`OMOP_AGENTS_ENABLE`. A user who adds it to an agent should know that:

- `run_sql` runs any statement, including writes, on the database it is given.
  Use it only with synthetic data.
- `create_eunomia` and `example_query` download from GitHub. The other tools
  work offline.
- `get_table_columns`, `get_single_table_info` and `get_usable_table_names`
  need `pyomop[llm]`, which the image leaves out. Query the database's own
  catalog with `run_sql` instead.
- `pyomop-mcp-server-http` does not work, and has no authentication.

```sh
docker buildx bake omopdesktop
./test/image-smoke.sh omopdesktop
```
