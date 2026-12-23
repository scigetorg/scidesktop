"""The omop-env component, in a session with EESSI mounted.

The omop kernel: DuckDB (+ duckdb-engine, JupySQL), SQLAlchemy, psycopg
(PostgreSQL driver), pyomop, sqlglot, Polars, PyArrow, pandas, scipy,
statsmodels, scikit-learn, Plotly, Altair, httpx, requests, and watermark.
The default python3 kernel stays on /opt/conda, and Applications includes R + CRAN.
"""
from pathlib import Path

from harness.envs import eessi_applications, run_kernels, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
import duckdb, duckdb_engine, sqlalchemy, psycopg, sql, pyomop, sqlglot
import ploomber_core.telemetry.telemetry as pt
import scipy, statsmodels, sklearn, matplotlib, seaborn, plotly, altair, httpx, requests, watermark

assert sys.executable.startswith("/opt/omop-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
assert pt.check_telemetry_enabled() is False, "jupysql/ploomber telemetry should be disabled"

# Synthetic OMOP person table roundtrip through Polars -> Parquet -> DuckDB -> SQLAlchemy
work = pathlib.Path(tempfile.mkdtemp())
person = pl.DataFrame({
    "person_id": [1, 2, 3],
    "gender_concept_id": [8507, 8532, 8507],
    "year_of_birth": [1970, 1985, 1992],
})
pq = work / "person.parquet"
person.write_parquet(pq)

con = duckdb.connect()
count = con.execute(f"SELECT count(*) FROM read_parquet('{pq}')").fetchone()[0]
assert count == 3, count

eng = sqlalchemy.create_engine("duckdb:///:memory:")
with eng.connect() as conn:
    conn.execute(sqlalchemy.text(f"CREATE TABLE person AS SELECT * FROM read_parquet('{pq}')"))
    male_count = conn.execute(
        sqlalchemy.text("SELECT count(*) FROM person WHERE gender_concept_id = 8507")
    ).scalar()
    assert male_count == 2, male_count

# Verify psycopg SQLAlchemy dialect registration (without requiring a live server)
pg_dialect = sqlalchemy.engine.url.make_url("postgresql+psycopg://user@localhost:5432/omop").get_dialect()
assert pg_dialect.driver == "psycopg", pg_dialect

# Transpile an OMOP SQL query from Postgres dialect to DuckDB via sqlglot
transpiled = sqlglot.transpile(
    "SELECT person_id, year_of_birth FROM cdm.person WHERE gender_concept_id = 8507 LIMIT 5",
    read="postgres",
    write="duckdb",
)[0]
assert "gender_concept_id = 8507" in transpiled, transpiled

# Verify pyomop CDM vocabulary/table definitions are importable
assert hasattr(pyomop, "CdmEngineFactory") or hasattr(pyomop, "__version__"), dir(pyomop)
print("OMOP_ENV_OK", count, male_count, duckdb.__version__, psycopg.__version__)
"""


def test_omop_kernel(eessi_session):
    out, base = run_kernels(
        eessi_session,
        ("omop", KERNEL_CODE),
        ("python3", "import sys; print(sys.executable)"),
    )
    assert "OMOP_ENV_OK 3 2" in out, out
    assert base.startswith("/opt/conda/"), base


def test_pyomop_mcp_stdio(eessi_session):
    """Both ways to start pyomop's MCP server complete initialize, tools/list and tool calls."""
    check = Path(__file__).resolve().parents[1] / "check_pyomop_mcp.py"
    run = eessi_session.exec("/opt/omop-env/bin/python", "-", input=check.read_text())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.stdout.count("PYOMOP_MCP_OK") == 2, run.stdout


def test_eessi_launcher_registers(eessi_session):
    assert "R + CRAN" in eessi_applications(eessi_session)


def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
