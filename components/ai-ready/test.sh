#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user, with
# nothing from the base image but the OS.
set -euo pipefail
env=/opt/ai-ready/env/bin
airflow=/opt/ai-ready/airflow/bin
content=/etc/scidesktop/home-defaults/ai-ready
work=$(mktemp -d)
trap 'rm -rf "${work}"' EXIT

"${env}/python" -c 'import ipykernel, mlflow, pandas, plotly, psycopg2, shap, sklearn, skops'
"${env}/mlflow" --version
AIRFLOW_HOME="${work}/airflow" "${airflow}/airflow" version
"${airflow}/python" -c 'import airflow.providers.postgres, mlflow, psycopg2, sklearn'
"${env}/python" -m pip check
"${env}/python" -m pip --python "${airflow}/python" check

# PostgreSQL creates a cluster with scram-sha-256 host auth and authenticates a
# passwordless SQLAlchemy/psycopg2 URI via a mode-0600 PGPASSFILE (so MLflow
# never puts the PostgreSQL password on its command line).
printf '%s' 'test-pg-secret-1234' > "${work}/pw"
chmod 0600 "${work}/pw"
"${env}/initdb" -D "${work}/pg" -U aiready --encoding=UTF8 --locale=C \
    --auth-local=trust --auth-host=scram-sha-256 "--pwfile=${work}/pw" >/dev/null
"${env}/pg_ctl" -D "${work}/pg" -w -o "-h 127.0.0.1 -p 55432 -k ${work}" start >/dev/null
"${env}/psql" -h "${work}" -p 55432 -U aiready -d postgres -Atc 'select version()'
"${env}/python" - "${work}" <<'PYTHON'
import os, pathlib, sys
sys.path.insert(0, "/opt/ai-ready/lib")
import ai_ready_services as svc
import sqlalchemy

work = pathlib.Path(sys.argv[1])
state = work / "state"
state.mkdir(mode=0o755)
creds = svc.load_credentials(state)
assert (state / "credentials.json").stat().st_mode & 0o777 == 0o600
pgpass = svc.write_pgpass(state, {"postgres": "test-pg-secret-1234"})
assert pgpass.stat().st_mode & 0o777 == 0o600
# Match the test port 55432 while verifying libpq PGPASSFILE auth over scram-sha-256.
pgpass_test = work / "pgpass-55432"
pgpass_test.write_text("127.0.0.1:55432:*:aiready:test-pg-secret-1234\n")
pgpass_test.chmod(0o600)
os.environ["PGPASSFILE"] = str(pgpass_test)
engine = sqlalchemy.create_engine("postgresql+psycopg2://aiready@127.0.0.1:55432/postgres")
with engine.connect() as conn:
    assert conn.execute(sqlalchemy.text("SELECT 1")).scalar() == 1
engine.dispose()
session = svc.Session.from_environ()
for service in svc.services(session, creds, str(work)):
    for arg in service.argv:
        assert creds["postgres"] not in arg, f"password leaked in {service.name} argv"
PYTHON
"${env}/pg_ctl" -D "${work}/pg" -w -m fast stop >/dev/null

# The kernelspec is valid and its interpreter exists; every seeded notebook
# asks for it.
"${env}/python" - "${content}" <<'PYTHON'
import json, os, pathlib, sys
spec = json.load(open("/usr/local/share/jupyter/kernels/ai-ready/kernel.json"))
assert os.access(spec["argv"][0], os.X_OK), spec["argv"]
assert spec["env"]["PYTHONPATH"] == "${HOME}/ai-ready/src", spec["env"]
assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]
notebooks = sorted(pathlib.Path(sys.argv[1], "notebooks").glob("*.ipynb"))
assert notebooks
for notebook in notebooks:
    assert json.load(open(notebook))["metadata"]["kernelspec"]["name"] == "ai-ready", notebook
json.load(open("/opt/scidesktop/manifest.d/ai-ready.json"))
print(spec["display_name"], "-", len(notebooks), "notebooks")
PYTHON
grep -q '"sklearn.tree._tree.Tree"' "${content}/src/vep_pipeline.py"
test -s /opt/ai-ready/upstream/REVISION -a -f /opt/ai-ready/upstream/variables.json
for icon in Nectar-logo.svg Intersect-logo.svg jupyterlab.svg mlflow.svg airflow.svg desktop.svg; do
    test -f "/opt/ai-ready/upstream/icons/${icon}"
done
test -f /opt/ai-ready/lib/ai_ready_workshop.svg
"${env}/python" -c 'import json; items = json.load(open("/etc/scidesktop/launcher-links.d/ai-ready.json")); assert len(items) == 1 and items[0]["path"] == "ai-ready/" and items[0]["title"] == "AI Ready Workshop", items'

# The hook parses, and the supervisor prints the exports the hook evaluates.
bash -n /usr/local/bin/before-notebook.d/40-ai-ready.sh
test -x /usr/local/bin/before-notebook.d/40-ai-ready.sh
JUPYTERHUB_SERVICE_PREFIX=/user/x/ "${env}/python" /opt/ai-ready/lib/ai_ready_services.py env \
    | grep -qx "export MLFLOW_TRACKING_URI=http://127.0.0.1:5000/user/x/mlflow"
"${env}/python" -c 'import ast, sys; [ast.parse(open(f).read(), f) for f in sys.argv[1:]]' \
    /etc/scidesktop/jupyter_server_config.d/ai-ready.py /opt/ai-ready/lib/ai_ready_dashboard.py

# Deterministic regression check: loading ai-ready.py must not leave any
# list-mutating LazyConfigValue on ServerApp (which doubles exponentially on
# duplicate ServerApp MRO merges once jupyter_lsp calls add_traits()).
"${env}/python" - <<'PYTHON'
from traitlets.config.loader import Config, LazyConfigValue, PyFileConfigLoader

cfg = PyFileConfigLoader("/etc/scidesktop/jupyter_server_config.d/ai-ready.py").load_config()
server_cfg = cfg.get("ServerApp", {})
exts = server_cfg.get("jpserver_extensions")
resolved_exts = exts.get_value({}) if isinstance(exts, LazyConfigValue) else (exts or {})
assert resolved_exts.get("ai_ready_dashboard") is True, resolved_exts
# Simulate Configurable._find_my_config merging ServerApp twice.
for _ in range(4):
    merged = Config()
    merged.merge(server_cfg)
    merged.merge(server_cfg)
for key, val in server_cfg.items():
    if isinstance(val, LazyConfigValue):
        assert not (val._extend or val._prepend or val._inserts), (
            f"ServerApp.{key} carries a list LazyConfigValue: "
            f"extend={len(val._extend)} prepend={len(val._prepend)} inserts={len(val._inserts)}"
        )
PYTHON

# Nothing root-owned is writable by group or others, and the user can read it all.
if find /opt/ai-ready "${content}" /usr/local/bin/before-notebook.d/40-ai-ready.sh \
        /etc/scidesktop/jupyter_server_config.d/ai-ready.py \
        /etc/scidesktop/launcher-links.d/ai-ready.json \
        /usr/local/share/jupyter/kernels/ai-ready \
        ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
