"""The datascience-env component, in a session with EESSI mounted.

The datascience kernel: pandas (with openpyxl for .xlsx files), Polars, PyArrow,
DuckDB (with SQLAlchemy and duckdb-engine), scikit-learn, XGBoost, statsmodels, SHAP, Optuna, Plotly,
Altair and JupySQL. The default python3 kernel stays on /opt/conda, and Applications includes R + CRAN.
"""
from harness.envs import eessi_applications, run_kernels, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
import duckdb, sqlalchemy, sql, scipy, statsmodels, xgboost as xgb
import optuna, shap, matplotlib, seaborn, plotly, altair, watermark
from sklearn.linear_model import Ridge

assert sys.executable.startswith("/opt/datascience-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# Polars -> Parquet -> DuckDB + SQLAlchemy roundtrip
df = pl.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [2.0, 4.0, 6.0, 8.0]})
pq = work / "data.parquet"
df.write_parquet(pq)
con = duckdb.connect()
total = con.execute(f"SELECT sum(y) FROM read_parquet('{pq}')").fetchone()[0]
assert total == 20.0, total
eng = sqlalchemy.create_engine("duckdb:///:memory:")
with eng.connect() as conn:
    assert conn.execute(sqlalchemy.text("SELECT 42")).scalar() == 42

# Excel workbook with two sheets
book = work / "book.xlsx"
visits = pd.DataFrame({"id": [1, 2], "ward": ["A", "B"]})
doses = pd.DataFrame({"id": [1, 1, 2], "mg": [0.5, 1.5, 2.0]})
with pd.ExcelWriter(book) as writer:
    visits.to_excel(writer, sheet_name="visits", index=False)
    doses.to_excel(writer, sheet_name="doses", index=False)
sheets = pd.read_excel(book, sheet_name=None)
assert list(sheets) == ["visits", "doses"], list(sheets)
pd.testing.assert_frame_equal(sheets["visits"], visits, check_dtype=False)
pd.testing.assert_frame_equal(sheets["doses"], doses)

# Fit quick models with scikit-learn and XGBoost
X = np.array([[1.0, 0.0], [2.0, 1.0], [3.0, 0.0], [4.0, 1.0]])
y = np.array([1.0, 2.0, 3.0, 4.0])
Ridge().fit(X, y)
xgb.XGBRegressor(n_estimators=2, max_depth=2).fit(X, y)
print("DS_OK", total, pl.__version__, duckdb.__version__)
"""


def test_datascience_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("datascience", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "DS_OK 20.0" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_launcher_registers(eessi_session):
    assert "R + CRAN" in eessi_applications(eessi_session)


def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""


def test_openmetadata_launcher_link_enabled(eessi_session):
    """datadesktop enables the optional OpenMetadata launcher tile via drop-in."""
    run = eessi_session.exec("/opt/conda/bin/python", "-c", """
import sys
sys.path.append("/opt/launcher-links/lib")
from scidesktop_launcher_links.handlers import collect_links

def openmetadata_links(env):
    return [link for link in collect_links(environ=env) if link["id"] == "openmetadata"]

assert openmetadata_links({}) == []
links = openmetadata_links({"SCIDESKTOP_OPENMETADATA_URL": "https://openmetadata.example.org"})
assert len(links) == 1, links
assert links[0]["title"] == "OpenMetadata", links
assert links[0]["url"] == "https://openmetadata.example.org", links
assert links[0]["icon"] == "openmetadata", links
""")
    assert run.returncode == 0, f"openmetadata launcher link: {run.stdout}{run.stderr}"
