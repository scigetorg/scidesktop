# syntax=docker/dockerfile:1
# Microscopy defaults for the coding agents, supplied only through the
# coding-agents component's extension points (docs/coding-agents.md): the
# agents' instructions for working with the locked microscopy Python kernel,
# bioimaging viewers, curated sciget/EESSI tools, Linux-compatible alternatives
# to proprietary software, instrument-control scope, AI data-handling guidance,
# and workflow provenance. No key, token, endpoint or model is preset. Not part
# of the base image; copied into microdesktop.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS rootfs
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && install -d -m 0755 /rootfs/opt/scidesktop/manifest.d \
    && printf '{"instructions_sha256": "%s"}\n' \
        "$(sha256sum /rootfs/opt/microscopy-agents/AGENTS.md | cut -d ' ' -f 1)" \
        > /rootfs/opt/scidesktop/manifest.d/microscopy-agents.json

FROM scratch AS component
COPY --from=rootfs /rootfs/ /

FROM os AS test
COPY --from=coding-agents / /
COPY --from=startup / /
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh bash /tmp/test.sh
