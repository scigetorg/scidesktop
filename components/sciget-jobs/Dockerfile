# syntax=docker/dockerfile:1
# `sciget-jobs`: reproducible containerized Slurm jobs over SSH with DataLad
# input snapshots, verified result collection, and offline-restorable archives.
# Ported and renamed from neurodesk/neurodesktop's `neurodesk-jobs` (MIT).
# Pure Python stdlib (remote helper stays Python 3.9+ compatible); runs on
# jupyter-env's Python and uses datalad + git-annex + ssh on the desktop side.
# Included in the scidesktop base image (images/scidesktop/Dockerfile).

ARG UBUNTU_IMAGE

# Integration files from rootfs/ plus the single-sourced scripts/verify_remote_jobs.py,
# readable and without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
COPY --from=scripts verify_remote_jobs.py /rootfs/opt/sciget-jobs/verify_remote_jobs.py
RUN chmod 0755 /rootfs/usr/local/bin/sciget-jobs /rootfs/opt/sciget-jobs/verify_remote_jobs.py \
    && find /rootfs/opt/sciget-jobs -type d -name __pycache__ -prune -exec rm -rf {} + \
    && chmod -R a+rX,go-w /rootfs \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && hash="$(find /rootfs/opt/sciget-jobs /rootfs/usr/local/bin/sciget-jobs \
        -type f -print | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d ' ' -f 1)" \
    && printf '{"cli_sha256": "%s"}\n' "${hash}" \
        > /rootfs/opt/scidesktop/manifest.d/sciget-jobs.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

# On the OS layer with Apptainer, DataLad, git-annex, and jupyter-env's Python + pytest.
FROM os AS test
COPY --from=apptainer / /
COPY --from=datalad / /
COPY --from=component / /
COPY --chmod=0755 test.sh /tmp/test.sh
COPY --chmod=0755 checks/ /tmp/checks/
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    bash /tmp/test.sh
