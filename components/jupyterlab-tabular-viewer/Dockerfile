# syntax=docker/dockerfile:1
# The tabular viewer for JupyterLab (jupyterlab-tabular-data-viewer-extension,
# BSD-3-Clause) at /opt/jupyterlab-tabular-viewer: double-clicking a Parquet,
# .xlsx or SQLite file in the file browser opens it as a table to sort and
# filter. The published wheels, with patch_tabular_viewer.py: it refuses tables
# too large for the notebook server's memory. The server extension that reads
# the files borrows polars, pyarrow and pandas from the image's data kernel
# (needs). Not part of the base image; domain images copy it (docs/images.md).

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y ca-certificates
# A pin changed without ./lock fails here rather than installing the old lock.
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/requirements.in /src/requirements.lock
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,source=.,target=/src \
    lib=/out/opt/jupyterlab-tabular-viewer/lib \
    && labextension=share/jupyter/labextensions/@stellarshenson/jupyterlab-tabular-data-viewer-extension \
    && /opt/conda/bin/python -m pip install --no-deps --require-hashes --only-binary :all: --no-compile --no-cache-dir \
        --target "${lib}" -r /src/requirements.lock \
    && /opt/conda/bin/python /src/patch_tabular_viewer.py "${lib}" \
    && cp /src/scidesktop_tabular_viewer.py /src/scidesktop_tabular_limits.py "${lib}/" \
    && rm -rf "${lib:?}/bin" "${lib}/etc" \
    && find "${lib}" -name "*.map" -delete \
    # Nothing is missing or conflicts but the data kernel's packages, whose
    # versions the test below checks.
    && { PYTHONPATH="${lib}" /opt/conda/bin/python -m pip check || true; } | tee /tmp/check \
    && ! grep -vE ' requires (polars|pyarrow|pandas), which is not installed\.$|^No broken' /tmp/check \
    && test -f "${lib}/${labextension}/package.json" \
    # JupyterLab looks for extensions here without being told.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions/@stellarshenson /out/opt/scidesktop/manifest.d \
    && ln -s "/opt/jupyterlab-tabular-viewer/lib/${labextension}" "/out/usr/local/${labextension}" \
    && chmod -R a+rX,go-w /out \
    && PYTHONPATH="${lib}" /opt/conda/bin/python -c \
        'import importlib.metadata as m, json; print(json.dumps({p: m.version(p) for p in ("jupyterlab-tabular-data-viewer-extension", "openpyxl", "xlsxwriter")}))' \
        > /out/opt/scidesktop/manifest.d/jupyterlab-tabular-viewer.json

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

# The viewer is served by the notebook server, so the test borrows the Jupyter
# environment and runs a server with this component's configuration, once with
# each data kernel whose packages it may read files with.
FROM os AS test-base
COPY --from=component / /
COPY tests/check_kernel.py /tmp/check_kernel.py
USER ${NB_UID}

FROM test-base AS test-datascience
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=datascience-env,source=/opt/datascience-env,target=/opt/datascience-env \
    --mount=type=bind,from=tests,source=viewer-check.py,target=/tmp/viewer-check.py \
    --mount=type=bind,from=components,source=viewer-test,target=/tmp/viewer-test \
    /opt/conda/bin/python /tmp/check_kernel.py \
    && bash /tmp/viewer-test jupyterlab-tabular-viewer \
    && touch /tmp/passed

FROM test-base AS test-omop
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=omop-env,source=/opt/omop-env,target=/opt/omop-env \
    --mount=type=bind,from=tests,source=viewer-check.py,target=/tmp/viewer-check.py \
    --mount=type=bind,from=components,source=viewer-test,target=/tmp/viewer-test \
    /opt/conda/bin/python /tmp/check_kernel.py \
    && bash /tmp/viewer-test jupyterlab-tabular-viewer \
    && touch /tmp/passed

FROM scratch AS test
COPY --from=test-datascience /tmp/passed /datascience
COPY --from=test-omop /tmp/passed /omop
