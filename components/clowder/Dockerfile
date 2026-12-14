# syntax=docker/dockerfile:1
# The `clowder` CLI at /opt/clowder: pull and push microscopy datasets with
# NCSA Clowder v1 (/api/...) and Clowder v2 (/api/v2/...) servers, plus an
# optional SCIDESKTOP_CLOWDER_URL launcher tile. Pure Python running on the
# Jupyter environment's /opt/conda interpreter (which locks httpx), following
# components/scigethelpers-cli.

ARG UBUNTU_IMAGE

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
# Strip any stray bytecode before hashing so local and CI manifests match,
# then write the content-hash manifest (`clowder --version` prints it).
RUN find /rootfs/opt/clowder \( -name __pycache__ -o -name '*.pyc' -o -name '*.pyo' \) -prune -exec rm -rf {} + \
    && chmod -R a+rX,go-w /rootfs \
    && chmod 0755 /rootfs/opt/clowder/lib/clowder_cli.py \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && hash="$(find /rootfs/opt/clowder /rootfs/etc/scidesktop/launcher-links.d/clowder.json \
        -type f -print | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d ' ' -f 1)" \
    && printf '{"cli_sha256": "%s"}\n' "${hash}" \
        > /rootfs/opt/scidesktop/manifest.d/clowder.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

# On the OS layer with the Jupyter environment's Python (providing httpx) and
# launcher-links to validate the drop-in schema and run offline mock v1/v2 tests.
FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=launcher-links,source=/opt/launcher-links,target=/opt/launcher-links \
    --mount=type=bind,source=test_unit.py,target=/tmp/test_unit.py \
    --mount=type=bind,source=test.sh,target=/tmp/test.sh \
    bash /tmp/test.sh
