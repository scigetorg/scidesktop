"""The datascience-env component, in a session with EESSI mounted.

The datascience kernel: pandas (with openpyxl for .xlsx files), Polars, PyArrow,
DuckDB (with SQLAlchemy and duckdb-engine), scikit-learn, XGBoost, statsmodels, SHAP, Optuna, Plotly,
Altair and JupySQL. The default python3 kernel stays on /opt/conda, and Applications includes R + CRAN.
"""
from harness.envs import eessi_applications, run_kernels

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
db = work / "measurements.duckdb"
with duckdb.connect(str(db)) as con:
    con.execute("CREATE TABLE measurements AS SELECT * FROM read_parquet(?)", [str(pq)])
eng = sqlalchemy.create_engine(f"duckdb:///{db}")
with eng.connect() as conn:
    rows = conn.execute(sqlalchemy.text("SELECT x, y FROM measurements ORDER BY x")).all()
np.testing.assert_array_equal(rows, df.to_numpy())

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

# For y = 2x the centred sum of squares is 5. Ridge with alpha=1
# shrinks the slope to 10/6 and still passes through (2.5, 5).
x, y = np.asarray(rows).T
X = x[:, None]
ridge = Ridge(alpha=1).fit(X, y)
np.testing.assert_allclose(ridge.predict([[2.5], [5.5]]), [5, 10])
predictions = xgb.XGBRegressor(n_estimators=2, max_depth=2).fit(X, y).predict(X)
assert np.mean((predictions - y) ** 2) < np.var(y), predictions
print("DS_OK", pl.__version__, duckdb.__version__)
"""


def test_datascience_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("datascience", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "DS_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_launcher_registers(eessi_session):
    assert "R + CRAN" in eessi_applications(eessi_session)
