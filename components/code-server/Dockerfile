# syntax=docker/dockerfile:1
# code-server (VS Code in the browser) at /opt/code-server, opened from the
# VS Code launcher tile. It is the upstream release for the build's
# architecture, checked against the checksum in docker-bake.hcl, with three of
# its bundled npm packages (cross-spawn, tar, ws) replaced by fixed releases. Not part of the base image; domain images copy it
# (docs/images.md).

# Versions and checksums come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
ARG CODE_SERVER_VERSION
ARG CODE_SERVER_SHA256_AMD64
ARG CODE_SERVER_SHA256_ARM64
ARG CROSS_SPAWN_VERSION
ARG CROSS_SPAWN_SHA256
ARG NODE_TAR_VERSION
ARG NODE_TAR_SHA256
ARG NODE_WS_VERSION
ARG NODE_WS_SHA256
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y curl ca-certificates
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${CODE_SERVER_VERSION:?}" "${CODE_SERVER_SHA256_AMD64:?}" "${CODE_SERVER_SHA256_ARM64:?}" \
      "${CROSS_SPAWN_VERSION:?}" "${CROSS_SPAWN_SHA256:?}" \
      "${NODE_TAR_VERSION:?}" "${NODE_TAR_SHA256:?}" \
      "${NODE_WS_VERSION:?}" "${NODE_WS_SHA256:?}" \
    && sha256="CODE_SERVER_SHA256_${TARGETARCH^^}" \
    && release="code-server-${CODE_SERVER_VERSION}-linux-$(target-arch deb)" \
    && fetch "https://github.com/coder/code-server/releases/download/v${CODE_SERVER_VERSION}/${release}.tar.gz" \
        "${!sha256}" /tmp/code-server.tar.gz \
    && mkdir -p /opt/code-server \
    && tar -xzf /tmp/code-server.tar.gz -C /opt/code-server --strip-components=1 --no-same-owner \
    && rm /tmp/code-server.tar.gz \
    # Patch bundled cross-spawn 7.0.6 -> 7.1.2 (CVE-2026-137199; identical 7.x deps).
    && fetch "https://registry.npmjs.org/cross-spawn/-/cross-spawn-${CROSS_SPAWN_VERSION}.tgz" \
        "${CROSS_SPAWN_SHA256}" /tmp/cross-spawn.tgz \
    && rm -rf /opt/code-server/node_modules/cross-spawn \
    && mkdir -p /opt/code-server/node_modules/cross-spawn \
    && tar -xzf /tmp/cross-spawn.tgz -C /opt/code-server/node_modules/cross-spawn --strip-components=1 --no-same-owner \
    && rm /tmp/cross-spawn.tgz \
    # Replace VS Code's bundled tar 7.x, which has no fixed 7.x release.
    && fetch "https://registry.npmjs.org/tar/-/tar-${NODE_TAR_VERSION}.tgz" \
        "${NODE_TAR_SHA256}" /tmp/node-tar.tgz \
    && test -d /opt/code-server/lib/vscode/node_modules/tar \
    && rm -rf /opt/code-server/lib/vscode/node_modules/tar \
    && mkdir -p /opt/code-server/lib/vscode/node_modules/tar \
    && tar -xzf /tmp/node-tar.tgz -C /opt/code-server/lib/vscode/node_modules/tar --strip-components=1 --no-same-owner \
    && rm /tmp/node-tar.tgz \
    # Replace bundled ws in code-server (8.23.0) and VS Code (8.23.1) for
    # CVE-2026-162252, CVE-2026-162253, GHSA-25qv-j4h4-x525, and
    # GHSA-8862-65x6-997w; drop once a coder/code-server release ships
    # ws >= 8.23.4 in both locations.
    && fetch "https://registry.npmjs.org/ws/-/ws-${NODE_WS_VERSION}.tgz" \
        "${NODE_WS_SHA256}" /tmp/node-ws.tgz \
    && for ws_dir in /opt/code-server/node_modules/ws /opt/code-server/lib/vscode/node_modules/ws; do \
        { test -d "${ws_dir}" \
        && rm -rf "${ws_dir}" \
        && mkdir -p "${ws_dir}" \
        && tar -xzf /tmp/node-ws.tgz -C "${ws_dir}" --strip-components=1 --no-same-owner; } || exit 1; \
    done \
    && rm /tmp/node-ws.tgz \
    && test "$(find /opt/code-server -path '*/ws/package.json' | wc -l)" -eq 2 \
    # Remove source maps, TypeScript declaration files, and unused bundled
    # Copilot SDK native prebuilds (~223 MB) not used in this stack. Guard the
    # directory check so a future upstream rename fails loudly instead of going
    # silent.
    && copilot_sdk="/opt/code-server/lib/vscode/node_modules/@microsoft/copilot-sdk-linux-$(target-arch node)" \
    && test -d "${copilot_sdk}" \
    && rm -rf \
        "${copilot_sdk}" \
        /opt/code-server/lib/vscode/node_modules/@github/copilot-sdk-linux-* \
        /opt/code-server/lib/vscode/extensions/copilot/node_modules/@github/copilot/sdk/prebuilds \
    && find /opt/code-server -type f \( -name '*.map' -o -name '*.d.ts' \) -delete \
    && chmod -R a+rX,go-w /opt/code-server \
    && /opt/code-server/bin/code-server --version | grep -F "${CODE_SERVER_VERSION}" \
    && test -s /opt/code-server/LICENSE \
    && test -s /opt/code-server/ThirdPartyNotices.txt \
    # The folder code-server reads as its system extensions: a link to each
    # extension of the release, and whatever extensions other components put
    # beside them (install-extension). Every user gets them; none is copied
    # into a home.
    && install -d -m 0755 /out/usr/local/share/code-server/extensions \
    && for bundled in /opt/code-server/lib/vscode/extensions/*; do \
        ln -s "${bundled}" "/out/usr/local/share/code-server/extensions/$(basename "${bundled}")"; \
    done \
    && test -L /out/usr/local/share/code-server/extensions/git \
    && install -d -m 0755 /out/manifest \
    && printf '{"code-server": "%s", "vscode": "%s"}\n' "${CODE_SERVER_VERSION}" \
        "$(sed -n 's/^ *"version": "\(.*\)",$/\1/p' /opt/code-server/lib/vscode/package.json | head -n 1)" \
        > /out/manifest/code-server.json \
    && cat /out/manifest/code-server.json

# Integration files from rootfs/ (the command link, the launcher tile, home
# defaults) at their image paths, readable and without group or other write
# permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/code-server /opt/code-server
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/
COPY --from=build /out/usr/ /usr/

FROM os AS test
ARG NODE_WS_VERSION
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,source=test.sh,target=/tmp/test.sh \
    : "${NODE_WS_VERSION:?}" && NODE_WS_VERSION="${NODE_WS_VERSION}" bash /tmp/test.sh
