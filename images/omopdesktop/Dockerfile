# syntax=docker/dockerfile:1
# omopdesktop: scidesktop for the OMOP Virtual Research Environment (VRE).
#
# `docker buildx bake omopdesktop` builds scidesktop and the components below
# from this repository and passes them in under these names; nothing is
# pulled from a registry. A plain `docker build` of this folder fails, because
# no image of those names exists outside bake.
#
# This file only assembles. Each component brings its own files, hooks,
# launcher tiles, home defaults and checks; changes to them belong in
# components/, where other images can copy them too (docs/images.md).
#
#   sciget-omop    configures the omop domain catalog (priority 1) alongside the
#                  datascience companion catalog (priority 2)
#   omop-env       locked Python 3.13 OMOP & SQL kernel (duckdb, duckdb-engine,
#                  sqlalchemy, jupysql, psycopg, pyomop, sqlglot, pandas,
#                  polars, pyarrow, statsmodels, scikit-learn, plotly, altair,
#                  httpx, requests) + EESSI R + CRAN metadata
#   jupyterlab-tabular-viewer
#                  opens Parquet, .xlsx and SQLite files as tables in
#                  JupyterLab, with omop-env's polars and pyarrow
#   omop-runtime   OHDSI external launcher tiles (ATLAS 3, Ares, Data2Evidence,
#                  Hecate, OHDSI Shiny), read-only shared mount validation and
#                  Apptainer binding (Athena vocabularies, Usagi index, ETL
#                  data, WhiteRabbit JDBC drivers), session-scoped writable
#                  USAGI_WORK_DIR, PostgreSQL/WebAPI wiring, and omop-env-check
#   omop-agents    OMOP VRE coding-agent instructions (AGENTS.md) and
#                  governance-gated, opt-in MCP/ACP scaffolding for
#                  Groundworkers and OHDSI Study Agent (disabled by default)
#
# Slurm (+ jupyterlab-slurm), VS Code (+ core and coding-agent extensions),
# DataLad, workflow engines (Nextflow, nf-test, Viash, Snakemake), VirtualGL,
# scigethelpers, coding agents, ACP adapters, Notebook Intelligence, T3 Code
# and T3 Connect are inherited from scidesktop.

FROM scidesktop-base

COPY --link --from=sciget-omop / /
COPY --link --from=omop-env / /
COPY --link --from=jupyterlab-tabular-viewer / /
COPY --link --from=omop-runtime / /
COPY --link --from=omop-agents / /

ENV SCIDESKTOP_FLAVOUR=omopdesktop

LABEL org.opencontainers.image.title="omopdesktop" \
      org.opencontainers.image.description="scidesktop for OMOP VRE: OHDSI/OMOP catalog, locked Python 3.13 SQL/OMOP kernel, read-only vocabulary/Usagi/ETL runtime wiring, external OHDSI launcher tiles, and governance-gated OMOP agent defaults"
