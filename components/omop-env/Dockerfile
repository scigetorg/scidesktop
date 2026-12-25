# syntax=docker/dockerfile:1
# OMOP / SQL Python analysis kernel at /opt/omop-env:
# numpy, scipy, pandas, polars, pyarrow, duckdb (+ duckdb-engine, jupysql),
# psycopg[binary], sqlalchemy, pyomop, sqlglot, statsmodels, scikit-learn,
# matplotlib, seaborn, plotly, altair, httpx, requests, openpyxl, tabulate,
# pyyaml, ipycanvas, and watermark. Installed in its own prefix and registered
# as a Jupyter kernel under /usr/local/share/jupyter/kernels so jupyter-env
# stays lean for non-OMOP desktops.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/environment.yml /src/linux-*.lock \
    && check-lock /src/requirements.in /src/requirements.lock
COPY --from=micromamba /usr/local/bin/micromamba /usr/local/bin/micromamba
COPY linux-*.lock requirements.lock patch_pyomop_mcp.py ipython_kernel_config.py /tmp/
# JupyterLab runs from /opt/conda, so Plotly's extension is linked into the shared
# labextensions folder; without it Plotly charts are not drawn.
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/omop-env \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/omop-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/requirements.lock \
    && pyomop_dir="$(/opt/omop-env/bin/python -c 'import importlib.util; print(importlib.util.find_spec("pyomop").submodule_search_locations[0])')" \
    && /opt/omop-env/bin/python /tmp/patch_pyomop_mcp.py "${pyomop_dir}" \
    && /opt/omop-env/bin/python -m ipykernel install --prefix /opt/omop-env \
        --name omop \
        --display-name "OMOP (Python $(/opt/omop-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/omop-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
        --env PLOOMBER_STATS_ENABLED false \
    && install -D -m 0644 /tmp/ipython_kernel_config.py /opt/omop-env/etc/ipython/ipython_kernel_config.py \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/usr/local/share/jupyter/labextensions \
        /out/opt/scidesktop/manifest.d \
    && mv /opt/omop-env/share/jupyter/kernels/omop /out/usr/local/share/jupyter/kernels/omop \
    && rm -rf /opt/omop-env/share/jupyter/kernels/python3 \
    && ln -s /opt/omop-env/share/jupyter/labextensions/jupyterlab-plotly \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-plotly \
    && /opt/omop-env/bin/python -c 'import importlib.metadata as m, json; pkgs = ("numpy", "scipy", "pandas", "polars", "pyarrow", "duckdb", "sqlalchemy", "psycopg", "jupysql", "pyomop", "sqlglot", "statsmodels", "scikit-learn", "plotly", "altair", "httpx"); json.dump({p: m.version(p) for p in pkgs}, open("/out/opt/scidesktop/manifest.d/omop-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/omop-env.json \
    && trim-python-env /opt/omop-env \
    && rm -rf /tmp/mamba-root /opt/omop-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/omop-env /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/omop-env /opt/omop-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN PLOOMBER_STATS_ENABLED=false /opt/omop-env/bin/python -c 'import json, os, numpy, scipy, pandas, polars, pyarrow, duckdb, duckdb_engine, sqlalchemy, psycopg, sql, pyomop, sqlglot, statsmodels, sklearn, matplotlib, seaborn, plotly, altair, httpx, requests, openpyxl, tabulate, yaml, watermark, ploomber_core.telemetry.telemetry as pt; assert pt.check_telemetry_enabled() is False; spec = json.load(open("/usr/local/share/jupyter/kernels/omop/kernel.json")); assert os.access(spec["argv"][0], os.X_OK), spec["argv"]; assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]; assert spec["env"].get("PLOOMBER_STATS_ENABLED") == "false", spec["env"]; con = duckdb.connect(); assert con.execute("SELECT 42").fetchone()[0] == 42; eng = sqlalchemy.create_engine("duckdb:///:memory:"); assert eng.connect().execute(sqlalchemy.text("SELECT 1")).scalar() == 1; transpiled = sqlglot.transpile("SELECT person_id FROM cdm.person LIMIT 10", read="postgres", write="duckdb")[0]; assert "person_id" in transpiled, transpiled; print("omop-env ok:", spec["display_name"])' \
    && /opt/omop-env/bin/python -m pip check \
    && jq -er '.jupyterlab._build.load' /usr/local/share/jupyter/labextensions/jupyterlab-plotly/package.json \
    && test -r /opt/scidesktop/manifest.d/omop-env.json
RUN --network=none --mount=type=bind,source=check_pyomop_mcp.py,target=/tmp/check_pyomop_mcp.py \
    /opt/omop-env/bin/python /tmp/check_pyomop_mcp.py
