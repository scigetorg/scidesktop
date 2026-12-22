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
ARG TARGETARCH
COPY --from=coding-agents / /
COPY --from=startup / /
COPY --from=jupyter-env / /
COPY --from=sciget / /
COPY --from=omop-runtime / /
COPY --from=component / /
# Root-owned read-only test fixtures (test stage only, never shipped) to exercise
# non-user-owned OMOP_AGENT_ASSETS_DIR / OA_CONFIG_PATH validation including
# Kubernetes ConfigMap ..data symlinks and symlink-escape rejection.
RUN install -d -m 0555 /omop/test-agent-assets /omop/test-agent-assets/..2026_12_22 /omop/test-agent-assets-escape \
    && printf '[groundworkers]\nmcp_transport = "streamable-http"\n' > /omop/test-agent-assets/..2026_12_22/omop-config.toml \
    && chmod 0444 /omop/test-agent-assets/..2026_12_22/omop-config.toml \
    && ln -s ..2026_12_22 /omop/test-agent-assets/..data \
    && ln -s ..data/omop-config.toml /omop/test-agent-assets/omop-config.toml \
    && printf '[groundworkers]\n' > /omop/test-agent-assets/direct.toml \
    && chmod 0444 /omop/test-agent-assets/direct.toml \
    && ln -s /etc/hostname /omop/test-agent-assets-escape/omop-config.toml \
    && chmod 0555 /omop/test-agent-assets /omop/test-agent-assets/..2026_12_22 /omop/test-agent-assets-escape
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
