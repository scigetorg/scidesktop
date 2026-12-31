# syntax=docker/dockerfile:1
# Slurm Queue Manager extension for JupyterLab (NERSC/jupyterlab-slurm,
# BSD-3-Clause) at /opt/jupyterlab-slurm: the published wheel, with the server
# extension's user lookup patched (patch_jupyterlab_slurm.py). Works alongside
# components/slurm in every desktop image (scidesktop, microdesktop,
# datadesktop, neurodesktop).

# Versions and checksums come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG JUPYTERLAB_SLURM_VERSION
ARG JUPYTERLAB_SLURM_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y curl ca-certificates
# The wheel is pure Python and prebuilt JavaScript: one file for every
# architecture. pip only unpacks it (no index, no dependencies, no build); it
# needs jupyter-server, which the Jupyter environment has.
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,from=components,source=hardlink-dups,target=/usr/local/bin/hardlink-dups \
    --mount=type=bind,source=patch_jupyterlab_slurm.py,target=/tmp/patch_jupyterlab_slurm.py \
    : "${JUPYTERLAB_SLURM_VERSION:?}" "${JUPYTERLAB_SLURM_SHA256:?}" \
    && wheel="jupyterlab_slurm-${JUPYTERLAB_SLURM_VERSION}-py3-none-any.whl" \
    && fetch "https://files.pythonhosted.org/packages/py3/j/jupyterlab_slurm/${wheel}" \
        "${JUPYTERLAB_SLURM_SHA256}" "/tmp/${wheel}" \
    && lib=/out/opt/jupyterlab-slurm/lib \
    && /opt/conda/bin/python -m pip install --no-deps --no-index --no-compile --no-cache-dir \
        --target "${lib}" "/tmp/${wheel}" \
    && /opt/conda/bin/python /tmp/patch_jupyterlab_slurm.py "${lib}/jupyterlab_slurm/handlers.py" \
    && labextension="${lib}/share/jupyter/labextensions/jupyterlab-slurm" \
    && test -f "${labextension}/package.json" \
    && find /out/opt/jupyterlab-slurm -name "*.map" -delete \
    # Hardlink byte-identical labextension assets in the same layer as pip install
    # (avoiding overlayfs cross-layer copy-up inode divergence) and pre-compile
    # bytecode under immutable root-owned /opt/jupyterlab-slurm/lib.
    && /opt/conda/bin/python /usr/local/bin/hardlink-dups \
        --trees "${lib}/jupyterlab_slurm/labextension" "${labextension}" \
    && PYTHONDONTWRITEBYTECODE=1 /opt/conda/bin/python -c \
        'import pathlib, py_compile; root = pathlib.Path("/out/opt/jupyterlab-slurm/lib"); files = sorted((root / "jupyterlab_slurm").rglob("*.py")); assert files; [py_compile.compile(str(p), dfile=str(pathlib.Path("/opt/jupyterlab-slurm/lib") / p.relative_to(root)), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH) for p in files]' \
    && install -m 0644 "${lib}/jupyterlab_slurm-${JUPYTERLAB_SLURM_VERSION}.dist-info/licenses/LICENSE" \
        /out/opt/jupyterlab-slurm/LICENSE \
    # JupyterLab looks for extensions here without being told.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-slurm/lib/share/jupyter/labextensions/jupyterlab-slurm \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-slurm \
    && chmod -R a+rX,go-w /out \
    && printf '{"jupyterlab-slurm": "%s"}\n' "${JUPYTERLAB_SLURM_VERSION}" \
        > /out/opt/scidesktop/manifest.d/jupyterlab-slurm.json

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
COPY --chmod=0644 test_handlers.py /tmp/test_handlers.py
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    PATH="/opt/conda/bin:${PATH}" /opt/conda/bin/python -W error::UserWarning /tmp/test_handlers.py \
    && labs="$(PATH="/opt/conda/bin:${PATH}" jupyter labextension list 2>&1)" \
    && printf '%s\n' "${labs}" \
    && printf '%s\n' "${labs}" | grep -q "jupyterlab-slurm .*enabled.*OK" \
    && test -r /opt/scidesktop/manifest.d/jupyterlab-slurm.json
