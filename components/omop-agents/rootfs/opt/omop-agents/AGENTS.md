# Working in omopdesktop

This session is an `omopdesktop` container for the OMOP Virtual Research
Environment (VRE): JupyterLab, a Linux desktop, a locked Python 3.13 OMOP/SQL
kernel (`/opt/omop-env`), rootless Apptainer, and sciget / EESSI tool catalogs.
You run as the notebook user without root. The home folder persists between
sessions; `/tmp` does not.

## Governance and data safety (mandatory)

- **Synthetic and open data only.** This VRE is designed for synthetic and open
  datasets (e.g. Eunomia, Synthea, MIMIC-IV Demo, approved low-fidelity
  synthetic EMR datasets). Never paste sensitive patient-level health records,
  protected health information (PHI), passwords, database credentials, or API
  tokens into prompts, notebooks, commits, or logs.
- **Read-only shared resources.** Treat operator-mounted vocabularies
  (`$OMOP_VOCAB_DIR`), pre-built Usagi indices (`$USAGI_INDEX_DIR`), ETL
  training source datasets (`$OMOP_ETL_DATA_DIR`), extra JDBC drivers
  (`$WHITERABBIT_EXTRA_JDBC_DIR`), and agent assets/config
  (`$OMOP_AGENT_ASSETS_DIR`, `$OA_CONFIG_PATH`) as strictly read-only. Write
  derived outputs, ETL scripts, and mapping CSVs into your workspace under
  `$HOME`.
- **Vocabulary licensing.** Australian terminologies (SNOMED CT-AU, AMT,
  ICD-10-AM/ACHI) and restricted Athena vocabularies (e.g. CPT4) carry specific
  licence terms. Do not redistribute licensed vocabulary files outside the VRE;
  for open ETL training prefer openly available codes and standard concepts.
- **Human-in-the-loop review.** AI-assisted vocabulary mappings must be
  reviewed by a researcher in Usagi before adoption. AI-assisted cohort and
  study designs must pass deterministic HADES / Circe validation and receive
  explicit researcher confirmation before writing anything to a database or
  WebAPI instance.

## OMOP CDM and NeuroContainers pipeline

Default target Common Data Model version is **OMOP CDM v5.5**
(`$OMOP_CDM_VERSION`, configurable per deployment; verify tool-by-tool
compatibility against v5.4 where needed).

Run `omop-env-check` (or `omop-env-check --json`) in a terminal to inspect
mounted paths, session-scoped `$USAGI_WORK_DIR`, PostgreSQL/WebAPI client
configuration, and operator-configured OHDSI service links.

End-to-end OMOP tools packaged as NeuroContainers (offered via `sciget` /
**Applications** as domain catalogs are published) and EESSI:

- **Source profiling and ETL design:** `whiterabbit` (`whiteRabbit`,
  `rabbitInAHat`; honours `$WHITERABBIT_EXTRA_JDBC_DIR` and `$WHITERABBIT_HEAP`)
- **Vocabulary mapping:** `usagi` (`usagi`, `usagi-build-index`; symlinks
  read-only `$USAGI_INDEX_DIR` into session-scoped writable `$USAGI_WORK_DIR`;
  honours `$USAGI_HEAP`)
- **Synthetic source data:** `synthea` (`synthea`; honours `$SYNTHEA_HEAP`)
- **SQL ETL & testing:** `dbt` (`dbt-core`, `dbt-postgres`, `dbt-duckdb`,
  `sqlfluff`; honours `$DBT_PROFILES_DIR`)
- **CDM, Data Quality & HADES analytics:** `ohdsihades` (HADES, CommonDataModel
  v5.5, Achilles, DataQualityDashboard, Eunomia `GiBleed_5.5.sqlite`,
  Strategus, CohortDiagnostics, OhdsiShinyModules, AresIndexer, Capr,
  ROhdsiWebApi, ETLSyntheaBuilder, DARWIN EU, `ohdsi-shiny`)
- **Database & RStudio:** `postgresanalytics`, `rstudio`, and EESSI `R + CRAN`

Run HADES code with `sciget exec ohdsihades/1.23.0 Rscript study.R`. The
`rstudio` container and EESSI R do not contain HADES: use them to edit, not to
run, HADES studies.

There is no Docker daemon inside this session; containers run via rootless
Apptainer (`apptainer` / `sciget`).

## Python OMOP / SQL kernel and external OHDSI services

- The locked `OMOP (Python 3.13)` kernel lives at `/opt/omop-env` and includes
  `duckdb`, `duckdb-engine`, `sqlalchemy`, `jupysql` (`%sql` / `%%sql`),
  `psycopg` (PostgreSQL), `sqlglot`, `pandas`, `polars`, `pyarrow`, `scipy`,
  `statsmodels`, `scikit-learn`, `matplotlib`, `seaborn`, `plotly`, `altair`,
  `httpx`, and `requests`. Do not install packages into `/opt/conda` or
  `/opt/omop-env`; create per-project environments under `~/envs/<name>`
  (`mamba create -p ~/envs/<name> ...` or `uv venv`).
- Shared multi-user OHDSI web services (ATLAS 3, Ares, Data2Evidence, Hecate,
  OHDSI Shiny) are hosted outside the per-user desktop and appear as tiles in
  JupyterLab's **Scidesktop** launcher section when configured by the operator.
- For PostgreSQL authentication inside both Python and Apptainer containers,
  use `~/.pgpass` (mode `0600`) or `$PGPASSFILE` rather than embedding
  passwords in connection strings or `PGPASSWORD`.

## Opt-in agentic OMOP workflows (Groundworkers & OHDSI Study Agent)

Automatic MCP wiring for **Groundworkers** (read-only OMOP vocabulary lookup,
concept mapping, source planning) and **OHDSI Study Agent** (governed OHDSI
study design with ATLAS 3 / WebAPI 3 / HADES) is **disabled by default**
pending LLM governance approval.

- Operators enable automatic OpenCode MCP overlay wiring by setting
  `OMOP_AGENTS_ENABLE=1` alongside either:
  - **Local stdio Groundworkers MCP (preferred on multi-user nodes):**
    `OMOP_GROUNDWORKERS_TRANSPORT=stdio` with a root-owned read-only
    `$OMOP_AGENT_ASSETS_DIR` (`/omop/agent-assets`) and contained
    `$OA_CONFIG_PATH` (`omop-config.toml`), launched fail-closed via
    `/opt/omop-agents/bin/omop-groundworkers-mcp` (`sciget exec --catalog omop`
    forcing `--transport stdio --config-read-only --config-path`), or
  - **Authenticated remote HTTPS MCP endpoints:**
    `OMOP_GROUNDWORKERS_MCP_URL` (when `OMOP_GROUNDWORKERS_TRANSPORT` is unset
    or `remote`) and/or `OMOP_STUDY_AGENT_MCP_URL`, with optional per-session
    API key environment variables (`OMOP_GROUNDWORKERS_API_KEY`,
    `OMOP_STUDY_AGENT_API_KEY`). No model or credential is ever hardcoded.
- Run `omop-mcp-status` to inspect opt-in state and sanitized endpoint origins.
- Reference templates for OpenCode, Claude Code, Codex, and ACP clients live in
  `/opt/omop-agents/templates/`.
- Note: `OMOP_AGENTS_ENABLE` controls automatic agent wiring only; real LLM
  governance enforcement relies on deployment network egress policies and
  endpoint authentication.
