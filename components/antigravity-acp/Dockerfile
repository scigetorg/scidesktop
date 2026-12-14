# syntax=docker/dockerfile:1
# T3 discovers agy on PATH and runs its native ACP server.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
ARG ANTIGRAVITY_ACP_VERSION
ARG ANTIGRAVITY_ACP_SHA256_AMD64
ARG ANTIGRAVITY_ACP_SHA256_ARM64
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y curl ca-certificates
COPY rootfs/ /out/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,from=components,source=agent-launcher,target=/agent-launcher \
    : "${ANTIGRAVITY_ACP_VERSION:?}" "${ANTIGRAVITY_ACP_SHA256_AMD64:?}" "${ANTIGRAVITY_ACP_SHA256_ARM64:?}" \
    && arch="$(target-arch node)" \
    && sha256="ANTIGRAVITY_ACP_SHA256_${TARGETARCH^^}" \
    && fetch "https://storage.googleapis.com/antigravity-public/antigravity-cli/${ANTIGRAVITY_ACP_VERSION}/linux-${arch/arm64/arm}/cli_linux_${arch}.tar.gz" \
        "${!sha256}" /tmp/agy.tar.gz \
    && tar -xzf /tmp/agy.tar.gz -C /tmp --no-same-owner antigravity \
    && install -Dm755 /tmp/antigravity /out/opt/antigravity-acp/libexec/agy \
    && install -Dm755 /agent-launcher /out/opt/antigravity-acp/bin/agy \
    && install -d -m 0755 /out/usr/local/bin /out/opt/scidesktop/manifest.d \
    && ln -s /opt/antigravity-acp/bin/agy /out/usr/local/bin/agy \
    && version="$(HOME=/tmp/home /out/opt/antigravity-acp/libexec/agy --version)" \
    && test "$version" = "${ANTIGRAVITY_ACP_VERSION%%-*}" \
    && sed -i "s/@TARGETARCH@/${TARGETARCH:?}/; s/@IMAGE_VERSION@/$version/" /out/opt/antigravity-acp/bin/agy \
    && printf '{"antigravity-acp": "%s"}\n' "$version" > /out/opt/scidesktop/manifest.d/antigravity-acp.json \
    && chmod -R a+rX,go-w /out

FROM scratch AS component
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,source=test.py,target=/tmp/test.py \
    /opt/conda/bin/python /tmp/test.py
RUN --network=none --mount=type=bind,from=tests,source=agent-update-check.sh,target=/agent-update-check.sh \
    bash /agent-update-check.sh agy
