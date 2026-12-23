# syntax=docker/dockerfile:1
# The GeoJSON viewer for JupyterLab (jupyterlab-geojson, BSD-3-Clause) at
# /opt/jupyterlab-geojson: double-clicking a .geojson file in the file browser
# opens it on a map. The published wheel, unmodified. It is a JupyterLab
# extension only: nothing runs in the notebook server, so the component has no
# server configuration. The background map comes from OpenStreetMap's servers.
# Installed outside the Jupyter environment, so the component stays optional.
# Not part of the base image; domain images copy it (docs/images.md).

# Versions and checksums come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG JUPYTERLAB_GEOJSON_VERSION
ARG JUPYTERLAB_GEOJSON_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y curl ca-certificates
# The wheel is pure Python and prebuilt JavaScript: one file for every
# architecture. pip only unpacks it (no index, no dependencies, no build).
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${JUPYTERLAB_GEOJSON_VERSION:?}" "${JUPYTERLAB_GEOJSON_SHA256:?}" \
    && wheel="jupyterlab_geojson-${JUPYTERLAB_GEOJSON_VERSION}-py3-none-any.whl" \
    && fetch "https://files.pythonhosted.org/packages/py3/j/jupyterlab_geojson/${wheel}" \
        "${JUPYTERLAB_GEOJSON_SHA256}" "/tmp/${wheel}" \
    && /opt/conda/bin/python -m pip install --no-deps --no-index --no-compile --no-cache-dir \
        --target /out/opt/jupyterlab-geojson/lib "/tmp/${wheel}" \
    && labextension=/out/opt/jupyterlab-geojson/lib/share/jupyter/labextensions/@jupyterlab/geojson-extension \
    && test -f "${labextension}/package.json" \
    && find /out/opt/jupyterlab-geojson -name "*.map" -delete \
    # JupyterLab looks for extensions here without being told.
    && install -d -m 0755 "/out/usr/local/share/jupyter/labextensions/@jupyterlab" /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-geojson/lib/share/jupyter/labextensions/@jupyterlab/geojson-extension \
        "/out/usr/local/share/jupyter/labextensions/@jupyterlab/geojson-extension" \
    && chmod -R a+rX,go-w /out \
    && printf '{"jupyterlab-geojson": "%s"}\n' "${JUPYTERLAB_GEOJSON_VERSION}" \
        > /out/opt/scidesktop/manifest.d/jupyterlab-geojson.json

FROM scratch AS component
COPY --from=build /out/ /

# The viewer is served by the notebook server, so the test borrows the
# Jupyter environment and runs a server with this component's configuration.
FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=tests,source=viewer-check.py,target=/tmp/viewer-check.py \
    --mount=type=bind,from=components,source=viewer-test,target=/tmp/viewer-test \
    bash /tmp/viewer-test jupyterlab-geojson
