# syntax=docker/dockerfile:1
# Neuroglancer for JupyterLab at /opt/jupyterlab-neuroglancer: an interactive
# WebGL2 viewer for TIFF images and whole slides, OME-Zarr (Zarr v2/v3), N5,
# Precomputed, NIfTI and mesh datasets, opened from the JupyterLab launcher or file browser context menu.
# Builds the official standalone Google Neuroglancer client (Apache-2.0) from
# a pinned commit and packages a JupyterLab federated extension plus an
# authenticated server extension outside /opt/conda so the component stays
# optional (copied by microdesktop; see docs/viewers.md).

# Versions come from docker-bake.hcl, those of the Python packages from
# requirements.in.
ARG NODE_VERSION
ARG UBUNTU_IMAGE

# JavaScript/WASM only: the built static client and JupyterLab extension are
# architecture-independent. JupyterLab's own builder comes from jupyter-env.
FROM mirror.gcr.io/library/node:${NODE_VERSION} AS build
ARG NEUROGLANCER_COMMIT
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY --from=neuroglancer-src . /src/neuroglancer
COPY labextension /src/labextension
COPY jupyterlab_neuroglancer /src/jupyterlab_neuroglancer
# npm installs exactly each lock and runs no install script; the build has no network.
RUN --mount=type=cache,target=/root/.npm \
    cd /src/neuroglancer \
    && npm ci --ignore-scripts --no-audit --no-fund \
    && cd /src/labextension \
    && npm ci --ignore-scripts --no-audit --no-fund
RUN --network=none --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    : "${NEUROGLANCER_COMMIT:?}" \
    && export PATH="${PATH}:/opt/conda/bin" \
    # 1. Build the official standalone Neuroglancer web client.
    && cd /src/neuroglancer \
    # google/neuroglancer#696 re-encodes @ in HTTP paths. JupyterHub routes
    # /user/name@host/ literally. Drop when upstream preserves @ on reads.
    && test "$(grep -Fxc '  return base + encodePathForUrl(path) + queryAndFragment;' src/kvstore/url.ts)" -eq 1 \
    && sed -i '/^  return base + encodePathForUrl(path) + queryAndFragment;$/i\  if (base === self.location.origin + "/") return base + encodePathForUrl(path).replaceAll("%40", "@") + queryAndFragment;' src/kvstore/url.ts \
    && static_dir=/out/opt/jupyterlab-neuroglancer/lib/jupyterlab_neuroglancer/static/neuroglancer \
    && install -d -m 0755 "${static_dir}" \
    && npm run build -- --no-typecheck --no-lint --output "${static_dir}" \
    && test -f "${static_dir}/index.html" \
    # 2. Build the JupyterLab federated extension against jupyter-env's JupyterLab.
    && cd /src/labextension \
    && jupyter-builder build --core-package-file=/opt/conda/share/jupyter/lab/static/package.json . \
    # 3. Assemble the Python server extension and labextension layout.
    && labextension=/out/opt/jupyterlab-neuroglancer/lib/share/jupyter/labextensions/jupyterlab-neuroglancer \
    && install -d -m 0755 /out/opt/jupyterlab-neuroglancer/lib "$(dirname "${labextension}")" \
    && cp -r /src/jupyterlab_neuroglancer/. /out/opt/jupyterlab-neuroglancer/lib/jupyterlab_neuroglancer/ \
    && mv /src/labextension/labextension "${labextension}" \
    && find /out/opt/jupyterlab-neuroglancer -name __pycache__ -prune -exec rm -rf {} + \
    && find /out/opt/jupyterlab-neuroglancer -name "*.map" -delete \
    && test -f "${labextension}/package.json" \
    && test -f "${static_dir}/index.html" \
    && install -m 0644 /src/neuroglancer/LICENSE /out/opt/jupyterlab-neuroglancer/LICENSE \
    # JupyterLab discovers federated extensions under /usr/local/share/jupyter/labextensions.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-neuroglancer/lib/share/jupyter/labextensions/jupyterlab-neuroglancer \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-neuroglancer \
    && chmod -R a+rX,go-w /out \
    && printf '{"neuroglancer": "%s"}\n' "${NEUROGLANCER_COMMIT}" \
        > /out/opt/scidesktop/manifest.d/jupyterlab-neuroglancer.json

# The packages that read TIFF: wheels only, one per architecture.
FROM ${UBUNTU_IMAGE} AS packages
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
    lib=/out/opt/jupyterlab-neuroglancer/lib \
    && /opt/conda/bin/python -m pip install --no-deps --require-hashes --only-binary :all: --no-compile --no-cache-dir \
        --target "${lib}" -r /src/requirements.lock \
    && rm -rf "${lib:?}/bin" \
    # Together with the Jupyter environment nothing is missing or conflicts,
    # and no package is in both, where /opt/conda's would win.
    && PYTHONPATH="${lib}" /opt/conda/bin/python -m pip check \
    && /opt/conda/bin/python -c 'import importlib.metadata as m, sys; ours = {d.name.lower() for d in m.distributions(path=[sys.argv[1]])}; both = ours & {d.name.lower() for d in m.distributions()}; sys.exit(f"also in /opt/conda: {both}" if both or not ours else 0)' "${lib}" \
    && chmod -R a+rX,go-w /out

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=packages /out/ /
COPY --from=build /out/ /

# The viewer is served by the notebook server, so the test borrows the
# Jupyter environment and runs a server with this component's configuration.
FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/etc/jupyter,target=/etc/jupyter \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    --mount=type=bind,from=tests,source=viewer-check.py,target=/tmp/viewer-check.py \
    --mount=type=bind,from=components,source=viewer-test,target=/tmp/viewer-test \
    bash /tmp/viewer-test jupyterlab-neuroglancer
