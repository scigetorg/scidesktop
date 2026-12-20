# syntax=docker/dockerfile:1
# Shared OMOP runtime wiring for omopdesktop:
#   - External OHDSI web service launcher drop-in (/etc/scidesktop/launcher-links.d/omop-services.json)
#   - Startup hook (39-omop-runtime.sh) validating read-only shared mounts
#     (Athena vocabularies, Usagi index, ETL training data, WhiteRabbit JDBC
#     drivers), session-scoped writable USAGI_WORK_DIR, PostgreSQL/WebAPI client
#     settings, and Apptainer bind/APPTAINERENV propagation
#   - Thin shell defaults (/etc/profile.d, /etc/bash.bashrc.d)
#   - Read-only diagnostic CLI (/usr/local/bin/omop-env-check)

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && chmod 0755 /rootfs/usr/local/bin/omop-env-check \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && sha="$(cat \
        /rootfs/etc/scidesktop/launcher-links.d/omop-services.json \
        /rootfs/usr/local/bin/before-notebook.d/39-omop-runtime.sh \
        /rootfs/etc/profile.d/omop-runtime.sh \
        /rootfs/etc/bash.bashrc.d/omop-runtime.sh \
        /rootfs/usr/local/bin/omop-env-check \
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
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
