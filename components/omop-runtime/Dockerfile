# syntax=docker/dockerfile:1
# Shared OMOP runtime wiring for omopdesktop:
#   - External OHDSI web service launcher drop-in (/etc/scidesktop/launcher-links.d/omop-services.json)
#   - Startup hook (39-omop-runtime.sh) validating read-only shared mounts
#     (Athena vocabularies, Usagi index, ETL training data, WhiteRabbit JDBC
#     drivers), session-scoped writable USAGI_WORK_DIR, PostgreSQL/WebAPI client
#     settings, and Apptainer bind/APPTAINERENV propagation
#   - Thin shell defaults (/etc/profile.d, /etc/bash.bashrc.d)
#   - Read-only diagnostic CLI (/usr/local/bin/omop-env-check)
#   - Generic OMOP UX launchers (/etc/scidesktop/omop-apps.d/*.desktop,
#     40-omop-launchers.sh, omop-workshop-open, omop-hades-shell, omop-start-here)

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && chmod 0755 \
        /rootfs/usr/local/bin/omop-env-check \
        /rootfs/usr/local/bin/omop-workshop-open \
        /rootfs/usr/local/bin/omop-hades-shell \
        /rootfs/usr/local/bin/omop-start-here \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && sha="$(cat \
        /rootfs/etc/scidesktop/launcher-links.d/omop-services.json \
        /rootfs/etc/scidesktop/omop-apps.d/omop-workshop.desktop \
        /rootfs/etc/scidesktop/omop-apps.d/omop-hades-shell.desktop \
        /rootfs/etc/scidesktop/omop-apps.d/omop-start-here.desktop \
        /rootfs/usr/local/bin/before-notebook.d/38-omop-launchers-preflight.sh \
        /rootfs/usr/local/bin/before-notebook.d/39-omop-runtime.sh \
        /rootfs/usr/local/bin/before-notebook.d/40-omop-launchers.sh \
        /rootfs/etc/profile.d/omop-runtime.sh \
        /rootfs/etc/bash.bashrc.d/omop-runtime.sh \
        /rootfs/usr/local/bin/omop-env-check \
        /rootfs/usr/local/bin/omop-workshop-open \
        /rootfs/usr/local/bin/omop-hades-shell \
        /rootfs/usr/local/bin/omop-start-here \
        | sha256sum | cut -d ' ' -f 1)" \
    && printf '{"omop-runtime": "0.1.0", "sha256": "%s"}\n' "${sha}" \
        > /rootfs/opt/scidesktop/manifest.d/omop-runtime.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

FROM os AS test
COPY --from=startup / /
COPY --from=apptainer / /
COPY --from=jupyter-env / /
COPY --from=launcher-links / /
COPY --from=component / /
# Root-owned read-only test fixtures (test stage only, never shipped) to exercise
# OMOP_AGENT_ASSETS_DIR / OA_CONFIG_PATH (ConfigMap ..data symlinks & escape
# rejection) and Kubernetes fsGroup (0440 + ..data symlink) PGPASSFILE staging.
RUN install -d -m 0555 /omop/test-agent-assets /omop/test-agent-assets/..2026_12_22 /omop/test-agent-assets-escape \
    && printf '[groundworkers]\nmcp_transport = "stdio"\n' > /omop/test-agent-assets/..2026_12_22/omop-config.toml \
    && chmod 0444 /omop/test-agent-assets/..2026_12_22/omop-config.toml \
    && ln -s ..2026_12_22 /omop/test-agent-assets/..data \
    && ln -s ..data/omop-config.toml /omop/test-agent-assets/omop-config.toml \
    && printf '[groundworkers]\n' > /omop/test-agent-assets/direct.toml \
    && chmod 0444 /omop/test-agent-assets/direct.toml \
    && printf 'not-toml\n' > /omop/test-agent-assets/bad.txt \
    && chmod 0444 /omop/test-agent-assets/bad.txt \
    && ln -s /etc/hostname /omop/test-agent-assets-escape/omop-config.toml \
    && chmod 0555 /omop/test-agent-assets /omop/test-agent-assets/..2026_12_22 /omop/test-agent-assets-escape \
    && install -d -m 0750 -o 0 -g "${NB_GID}" /omop/test-pgpass-k8s /omop/test-pgpass-k8s/..2026_12_22 \
    && printf 'db.internal:5432:omop_cdm:omop_reader:synthetic-k8s-pass\n' > /omop/test-pgpass-k8s/..2026_12_22/pgpass \
    && chown 0:"${NB_GID}" /omop/test-pgpass-k8s/..2026_12_22/pgpass \
    && chmod 0440 /omop/test-pgpass-k8s/..2026_12_22/pgpass \
    && ln -s ..2026_12_22 /omop/test-pgpass-k8s/..data \
    && ln -s ..data/pgpass /omop/test-pgpass-k8s/pgpass \
    && truncate -s 1048576 /omop/test-pgpass-k8s/pgpass-1m \
    && truncate -s 1048577 /omop/test-pgpass-k8s/pgpass-over-1m \
    && chown 0:"${NB_GID}" /omop/test-pgpass-k8s/pgpass-1m /omop/test-pgpass-k8s/pgpass-over-1m \
    && chmod 0440 /omop/test-pgpass-k8s/pgpass-1m /omop/test-pgpass-k8s/pgpass-over-1m
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
RUN --mount=type=bind,source=tests/test_omop_launchers.py,target=/tmp/test_omop_launchers.py \
    OMOP_LAUNCHERS_INSTALLED=1 /opt/conda/bin/python3 -m unittest -v /tmp/test_omop_launchers.py
