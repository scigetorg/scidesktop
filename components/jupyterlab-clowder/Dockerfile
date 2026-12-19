# syntax=docker/dockerfile:1
# Clowder Data Sync panel for JupyterLab at /opt/jupyterlab-clowder:
# a federated JupyterLab extension (Launcher tile under Scidesktop and Command
# Palette entry) backed by an authenticated Tornado API wrapping `clowder`
# (profiles, check, browse, async pull/push jobs with cancel). Optional
# component included in microdesktop.

# Versions come from docker-bake.hcl.
ARG NODE_VERSION
ARG UBUNTU_IMAGE

# JavaScript-only federated extension built against jupyter-env's JupyterLab.
FROM docker.io/library/node:${NODE_VERSION}-bookworm-slim AS build
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY labextension /src/labextension
COPY jupyterlab_clowder /src/jupyterlab_clowder
COPY rootfs /src/rootfs
# npm installs exactly the lock and runs no install script; the build has no network.
RUN --mount=type=cache,target=/root/.npm \
    cd /src/labextension \
    && npm ci --ignore-scripts --no-audit --no-fund
RUN --network=none --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    export PATH="${PATH}:/opt/conda/bin" \
    && cd /src/labextension \
    && jupyter-builder build --core-package-file=/opt/conda/share/jupyter/lab/static/package.json . \
    && labextension=/out/opt/jupyterlab-clowder/lib/share/jupyter/labextensions/jupyterlab-clowder \
    && install -d -m 0755 /out/opt/jupyterlab-clowder/lib "$(dirname "${labextension}")" \
    && cp -r /src/jupyterlab_clowder/. /out/opt/jupyterlab-clowder/lib/jupyterlab_clowder/ \
    && mv /src/labextension/labextension "${labextension}" \
    && find /out/opt/jupyterlab-clowder \( -name __pycache__ -o -name '*.pyc' -o -name '*.pyo' \) -prune -exec rm -rf {} + \
    && find /out/opt/jupyterlab-clowder -name "*.map" -delete \
    && test -f "${labextension}/package.json" \
    && test -f "${labextension}/schemas/jupyterlab-clowder/plugin.json" \
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-clowder/lib/share/jupyter/labextensions/jupyterlab-clowder \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-clowder \
    && chmod -R a+rX,go-w /out \
    && hash="$(find /src/jupyterlab_clowder /src/rootfs /src/labextension/lib /src/labextension/schema /src/labextension/style /src/labextension/package.json /src/labextension/package-lock.json \
        \( -name __pycache__ -o -name '*.pyc' -o -name '*.pyo' \) -prune -o -type f -print | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d ' ' -f 1)" \
    && printf '{"extension_sha256": "%s"}\n' "${hash}" \
        > /out/opt/scidesktop/manifest.d/jupyterlab-clowder.json

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

# Runs a real Jupyter server with this component's config and the clowder CLI
# under a nested base_url to verify auth, XSRF/Origin, SSRF/path confinement,
# and offline mock Clowder v1/v2 browse, pull, push, and cancel flows.
FROM os AS test
COPY --from=clowder / /
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/etc/jupyter,target=/etc/jupyter \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=tests,source=jupyterlab-clowder-check.py,target=/tmp/jupyterlab-clowder-check.py \
    --mount=type=bind,source=test_handlers.py,target=/tmp/test_handlers.py \
    --mount=type=bind,source=test.sh,target=/tmp/test.sh \
    bash /tmp/test.sh
