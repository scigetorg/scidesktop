# datadesktop

`scidesktop` for general-purpose data science: narrows sciget to the
`datascience` catalog (`sciget-datascience`) and adds a locked Python 3.13
**Data Science** Jupyter kernel (`/opt/datascience-env`) with `numpy`, `scipy`,
`pandas` (+ `openpyxl` for Excel files), `polars`, `pyarrow`, `duckdb` (+ `jupysql` / `duckdb-engine`),
`scikit-learn`, `statsmodels`, `xgboost`, `optuna`, `shap`,
`matplotlib`, `seaborn`, `plotly`, `altair`, and `sqlalchemy`. It also carries
Intersect Australia's
[AI Ready workshop](https://github.com/IntersectAustralia/ai-ready-containers):
the workshop's notebooks and kernel, and an Airflow, MLflow and PostgreSQL of
its own in every session. A session opens JupyterLab, whose launcher has
**AI Ready Workshop**, **Airflow** and **MLflow** tiles under **AI Ready**; the
workshop start page is at `/ai-ready/`
([docs/ai-ready.md](../../docs/ai-ready.md)).

## OpenMetadata

When `SCIDESKTOP_OPENMETADATA_URL` is configured by the operator, `datadesktop`
exposes an **OpenMetadata** tile on JupyterLab's launcher (via
`/etc/scidesktop/launcher-links.d/openmetadata.json`) that opens your platform's
shared OpenMetadata deployment in a new browser tab.

Because OpenMetadata's ingestion SDK/CLI (`openmetadata-ingestion`) must match
the hosted server's version, keep it out of `/opt/datascience-env` and run it
from a project-local `uv` environment (`scigethelpers uv init`) or a matching
neurocontainer when publishing metadata or lineage from a session.

| Component | What it adds |
| --- | --- |
| `sciget-datascience` | narrows sciget to the datascience catalog |
| `openmetadata-link` | optional OpenMetadata launcher tile (`SCIDESKTOP_OPENMETADATA_URL`) |
| `datascience-env` | locked Python 3.13 data science kernel (`/opt/datascience-env`) |
| `jupyterlab-tabular-viewer` | Opens Parquet, `.xlsx` and SQLite files as tables in JupyterLab ([limits](../../docs/viewers.md#using-them)) |
| `ai-ready` | AI Ready workshop: notebooks, kernel, Airflow, MLflow and PostgreSQL |

```sh
docker buildx bake datadesktop
./test/image-smoke.sh datadesktop
```
