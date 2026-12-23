# syntax=docker/dockerfile:1
# Ecology Python analysis kernel at /opt/ecology-env: TERN's data clients
# (terndata.ecoplots for plot observations and samples, terndata.flux for flux
# towers) with geopandas, rasterio, rioxarray, xarray, netcdf4, pyproj,
# shapely, cartopy, folium, ipyleaflet, scikit-learn, statsmodels and
# matplotlib. Installed in its own prefix and registered as a Jupyter kernel
# under /usr/local/share/jupyter/kernels so jupyter-env stays lean for
# non-ecology desktops.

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
COPY linux-*.lock requirements.lock patch_ecoplots.py _scidesktop_json.py _scidesktop_cache.py /tmp/
# JupyterLab runs from /opt/conda, so the map widget's extension is linked into
# the shared labextensions folder; without it ipyleaflet maps stay blank.
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/ecology-env \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/ecology-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/requirements.lock \
    && /opt/ecology-env/bin/python /tmp/patch_ecoplots.py \
        "$(/opt/ecology-env/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
    && /opt/ecology-env/bin/python -m ipykernel install --prefix /opt/ecology-env \
        --name ecology \
        --display-name "Ecology (Python $(/opt/ecology-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/ecology-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/usr/local/share/jupyter/labextensions \
        /out/opt/scidesktop/manifest.d \
    && mv /opt/ecology-env/share/jupyter/kernels/ecology /out/usr/local/share/jupyter/kernels/ecology \
    && rm -rf /opt/ecology-env/share/jupyter/kernels/python3 \
    && ln -s /opt/ecology-env/share/jupyter/labextensions/jupyter-leaflet \
        /out/usr/local/share/jupyter/labextensions/jupyter-leaflet \
    && /opt/ecology-env/bin/python -c 'import importlib.metadata as m, json; pkgs = ("terndata.ecoplots", "terndata.flux", "numpy", "scipy", "pandas", "geopandas", "rasterio", "rioxarray", "xarray", "netcdf4", "pyproj", "shapely", "cartopy", "folium", "ipyleaflet", "scikit-learn", "statsmodels", "matplotlib"); json.dump({p: m.version(p) for p in pkgs}, open("/out/opt/scidesktop/manifest.d/ecology-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/ecology-env.json \
    && trim-python-env /opt/ecology-env \
    && rm -rf /tmp/mamba-root /opt/ecology-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/ecology-env /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/ecology-env /opt/ecology-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,source=test.py,target=/tmp/test.py \
    /opt/ecology-env/bin/python -c 'import json, os, numpy, scipy, pandas, geopandas, rasterio, rioxarray, xarray, netCDF4, pyproj, shapely, cartopy.crs, folium, ipyleaflet, sklearn, statsmodels.api, matplotlib, seaborn, terndata.flux; from terndata.ecoplots import AsyncEcoPlots, EcoPlots; spec = json.load(open("/usr/local/share/jupyter/kernels/ecology/kernel.json")); assert os.access(spec["argv"][0], os.X_OK), spec["argv"]; assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]; print("ecology-env ok:", spec["display_name"])' \
    && /opt/ecology-env/bin/python /tmp/test.py \
    && /opt/ecology-env/bin/python -m pip check \
    && jq -er '.jupyterlab._build.load' /usr/local/share/jupyter/labextensions/jupyter-leaflet/package.json \
    && test -r /opt/scidesktop/manifest.d/ecology-env.json
