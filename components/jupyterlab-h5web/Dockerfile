# syntax=docker/dockerfile:1
# The H5Web viewer for JupyterLab (jupyterlab-h5web, MIT) at
# /opt/jupyterlab-h5web: double-clicking an HDF5 or NetCDF-4 file in the file
# browser opens it. The published wheels, without orjson (patch_h5web.py). It
# holds a JupyterLab extension and a server extension that reads the files; both
# are installed outside the Jupyter environment, so the component stays optional.
# Not part of the base image; domain images copy it (docs/images.md).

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
# Wheels only: h5py brings its own HDF5 library, one wheel per architecture.
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,source=.,target=/src \
    lib=/out/opt/jupyterlab-h5web/lib \
    && /opt/conda/bin/python -m pip install --no-deps --require-hashes --only-binary :all: --no-compile --no-cache-dir \
        --target "${lib}" -r /src/requirements.lock \
    && /opt/conda/bin/python /src/patch_h5web.py "${lib}" \
    # h5py's wheel bundles HDF5 2.0.0 with an older notice, and libaec and
    # libsz without one. A new HDF5 in the wheel needs its own LICENSE.hdf5.
    && test "$(PYTHONPATH="${lib}" /opt/conda/bin/python -c 'import h5py; print(h5py.version.hdf5_version)')" = 2.0.0 \
    && install -m 0644 /src/LICENSE.hdf5 /src/LICENSE.libaec "$(echo "${lib}"/h5py-*.dist-info/licenses)" \
    && rm -rf "${lib:?}/bin" \
    && find "${lib}" -name "*.map" -delete \
    # Together with the Jupyter environment nothing is missing or conflicts,
    # and no package is in both, where /opt/conda's would win.
    && PYTHONPATH="${lib}" /opt/conda/bin/python -m pip check \
    && /opt/conda/bin/python -c 'import importlib.metadata as m, sys; ours = {d.name.lower() for d in m.distributions(path=[sys.argv[1]])}; both = ours & {d.name.lower() for d in m.distributions()}; sys.exit(f"also in /opt/conda: {both}" if both or not ours else 0)' "${lib}" \
    && test -f "${lib}/share/jupyter/labextensions/jupyterlab-h5web/package.json" \
    # JupyterLab looks for extensions here without being told.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-h5web/lib/share/jupyter/labextensions/jupyterlab-h5web \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-h5web \
    && chmod -R a+rX,go-w /out \
    && PYTHONPATH="${lib}" /opt/conda/bin/python -c \
        'import importlib.metadata as m, json; print(json.dumps({p: m.version(p) for p in ("jupyterlab-h5web", "h5grove", "h5py")}))' \
        > /out/opt/scidesktop/manifest.d/jupyterlab-h5web.json

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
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
    bash /tmp/viewer-test jupyterlab-h5web
