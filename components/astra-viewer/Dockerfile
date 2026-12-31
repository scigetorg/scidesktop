# syntax=docker/dockerfile:1
# Read-only, universe-aware ASTRA provenance viewer at /opt/astra-viewer:
# ships the `neurodesk_astra_view` Python package (AstraView anywidget and
# `neurodesk_astra_view.serverext` Jupyter server extension), its delta
# dependencies (`astra-spec`, `astra-tools`) outside /opt/conda, a .pth hook
# so notebooks on /opt/conda can `from neurodesk_astra_view import AstraView`,
# and the `scidesktop-astra-viewer` federated JupyterLab extension that opens
# `astra.yaml` / `*.astra.yaml` from the file browser.
# Included in the scidesktop base image (images/scidesktop/Dockerfile).

# Versions and settings come from docker-bake.hcl.
ARG NODE_VERSION
ARG UBUNTU_IMAGE

# Federated JupyterLab file-browser extension built against jupyter-env's JupyterLab.
FROM mirror.gcr.io/library/node:${NODE_VERSION} AS build-lab
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY labextension /src/labextension
# npm installs exactly the lock and runs no install script; the build has no network.
RUN --mount=type=cache,target=/root/.npm \
    cd /src/labextension \
    && npm ci --ignore-scripts --no-audit --no-fund
RUN --network=none --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    export PATH="${PATH}:/opt/conda/bin" \
    && cd /src/labextension \
    && jupyter-builder build --core-package-file=/opt/conda/share/jupyter/lab/static/package.json . \
    && find /src/labextension/labextension -name "*.map" -delete \
    && test -f /src/labextension/labextension/package.json \
    && test -n "$(find /src/labextension/labextension/static -type f -name 'remoteEntry*.js')"

# Python package + locked delta dependencies outside /opt/conda.
FROM ${UBUNTU_IMAGE} AS build
ARG NB_UID
ARG NB_GID
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y ca-certificates
# A pin changed without ./lock fails here rather than installing the old lock.
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=requirements.in,target=/src/requirements.in \
    --mount=type=bind,source=requirements.lock,target=/src/requirements.lock \
    check-lock /src/requirements.in /src/requirements.lock
COPY requirements.lock /tmp/requirements.lock
COPY neurodesk_astra_view /src/neurodesk_astra_view
COPY labextension /src/labextension
COPY rootfs /src/rootfs
COPY LICENSE /src/LICENSE
COPY --from=build-lab /src/labextension/labextension /tmp/labextension
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    : "${NB_UID:?}" "${NB_GID:?}" \
    && /opt/conda/bin/python -m pip install \
        --no-cache-dir --no-deps --require-hashes --no-compile \
        --target /out/opt/astra-viewer/lib -r /tmp/requirements.lock \
    && rm -rf /out/opt/astra-viewer/lib/bin \
    && install -d -m 0755 /out/opt/astra-viewer/pkg \
    && cp -r /src/neurodesk_astra_view /out/opt/astra-viewer/pkg/neurodesk_astra_view \
    && install -m 0644 /src/LICENSE /out/opt/astra-viewer/LICENSE \
    && labext=/out/opt/astra-viewer/lib/share/jupyter/labextensions/scidesktop-astra-viewer \
    && install -d -m 0755 "$(dirname "${labext}")" \
    && mv /tmp/labextension "${labext}" \
    && find /out/opt/astra-viewer -type d -name __pycache__ -prune -exec rm -rf {} + \
    && PYTHONDONTWRITEBYTECODE=1 /opt/conda/bin/python -c 'import pathlib, py_compile; root = pathlib.Path("/out/opt/astra-viewer/pkg"); [py_compile.compile(str(p), dfile=str(pathlib.Path("/opt/astra-viewer/pkg") / p.relative_to(root)), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH) for p in sorted((root / "neurodesk_astra_view").rglob("*.py"))]' \
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/astra-viewer/lib/share/jupyter/labextensions/scidesktop-astra-viewer \
        /out/usr/local/share/jupyter/labextensions/scidesktop-astra-viewer \
    && chmod -R a+rX,go-w /out/opt/astra-viewer /out/opt/scidesktop /out/usr \
    # Make `from neurodesk_astra_view import AstraView` importable from the base
    # /opt/conda Python kernel while keeping the delta deps off global sys.path
    # until `neurodesk_astra_view` is actually imported, and match jupyter-env's
    # exact directory metadata.
    && site="$(/opt/conda/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
    && install -d -m 0755 /out/opt \
    && install -d -m 02775 "/out${site}" \
    && printf '/opt/astra-viewer/pkg\n' > "/out${site}/astra-viewer.pth" \
    && chown -R "${NB_UID}:${NB_GID}" /out/opt/conda \
    && chmod -R u=rwX,g=rwX,o=rX /out/opt/conda \
    && find /out/opt/conda -type d -exec chmod g+s {} + \
    && hash="$(find /src/neurodesk_astra_view /src/rootfs /src/labextension/lib /src/labextension/style /src/labextension/package.json /src/labextension/package-lock.json \
        -type f -print | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d ' ' -f 1)" \
    && PYTHONPATH=/out/opt/astra-viewer/lib /opt/conda/bin/python -c \
        'import importlib.metadata as m, json, sys; json.dump({"astra-viewer": "0.1.0", "astra-spec": m.version("astra-spec"), "astra-tools": m.version("astra-tools"), "sha256": sys.argv[1]}, open("/out/opt/scidesktop/manifest.d/astra-viewer.json", "w"))' \
        "${hash}" \
    && chmod 0644 /out/opt/scidesktop/manifest.d/astra-viewer.json \
    && cat /out/opt/scidesktop/manifest.d/astra-viewer.json

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

# Runs on the OS layer with jupyter-env mounted: checks .pth registration,
# federated labextension discovery, widget/graph behavior, and a real Jupyter
# server under a nested base_url for auth, asset parity, and path confinement.
FROM os AS test
COPY --from=component / /
COPY --chmod=0644 labextension/lib/index.js /tmp/astra-labextension-index.js
COPY --chmod=0755 test.sh /tmp/test.sh
USER ${NB_UID}
# Verify the .pth hook before /opt/conda is bind-mounted over during test.sh.
RUN pth="$(find /opt/conda -maxdepth 4 -name 'astra-viewer.pth' -print -quit)" \
    && test -n "${pth}" \
    && [ "$(cat "${pth}")" = "/opt/astra-viewer/pkg" ]
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/etc/jupyter,target=/etc/jupyter \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    bash /tmp/test.sh
