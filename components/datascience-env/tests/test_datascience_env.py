"""The datascience-env component, in a session with EESSI mounted.

The datascience kernel: Polars, PyArrow, DuckDB (with SQLAlchemy and duckdb-
engine), scikit-learn, XGBoost, LightGBM, statsmodels, SHAP, Optuna, Plotly,
Altair and JupySQL. The default python3 kernel stays on /opt/conda, and the
domain's EESSI desktop launcher tile (app-eessi-r-cran) registers.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
import duckdb, sqlalchemy, sql, scipy, statsmodels, xgboost as xgb, lightgbm as lgb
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

# Fit quick models with scikit-learn, XGBoost, LightGBM
X = np.array([[1.0, 0.0], [2.0, 1.0], [3.0, 0.0], [4.0, 1.0]])
y = np.array([1.0, 2.0, 3.0, 4.0])
Ridge().fit(X, y)
xgb.XGBRegressor(n_estimators=2, max_depth=2).fit(X, y)
lgb.LGBMRegressor(n_estimators=2, min_child_samples=1, verbose=-1).fit(X, y)
print("DS_OK", total, pl.__version__, duckdb.__version__)
"""


@pytest.mark.ports("datascience-env-smoke.sh", "datascience kernel (Polars, DuckDB, Parquet, XGBoost, LightGBM, SHAP, Optuna) passed")
def test_datascience_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("datascience", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "DS_OK 20.0" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("datascience-env-smoke.sh", "JupyterLab launcher registers app-eessi-r-cran when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-r-cran"' in servers_info(eessi_session)


@pytest.mark.ports("datascience-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
