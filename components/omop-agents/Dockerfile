# syntax=docker/dockerfile:1
# OMOP VRE defaults for the coding agents, supplied only through the
# coding-agents component's extension points (docs/coding-agents.md):
#   - Domain AGENTS.md instructions (OMOP CDM v5.5, NeuroContainers OMOP tools,
#     read-only mounts, synthetic/open-data-only governance, vocabulary
#     licensing, human-in-the-loop Usagi/HADES review)
#   - Reference MCP/ACP templates and governance-gated, opt-in (default OFF)
#     MCP configuration helper for Groundworkers and OHDSI Study Agent
#
# No key, token or model is preset. Not part of the base image; copied into
# omopdesktop.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && chmod 0755 /rootfs/opt/omop-agents/bin/omop-agents-configure \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && printf '{"instructions_sha256": "%s", "configure_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/opt/omop-agents/AGENTS.md | cut -d ' ' -f 1)" \
        "$(sha256sum /rootfs/opt/omop-agents/bin/omop-agents-configure | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/omop-agents.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

FROM os AS test
COPY --from=coding-agents / /
COPY --from=startup / /
COPY --from=jupyter-env / /
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
