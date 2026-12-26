# syntax=docker/dockerfile:1
# The Claude Code and Codex VS Code extensions (anthropic.claude-code,
# openai.chatgpt), kept separate from vscode-core because each carries its own
# copy of its agent (~1.5 GB together). Installed at build time into
# code-server's system extensions folder (/usr/local/share/code-server/extensions).
# Extensions only: an image copies code-server and coding-agents as well.
# Included in base scidesktop (docs/images.md).

# Versions and checksums come from docker-bake.hcl.
ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
ARG VSCODE_CLAUDE_CODE_VERSION
ARG VSCODE_CLAUDE_CODE_SHA256_AMD64
ARG VSCODE_CLAUDE_CODE_SHA256_ARM64
ARG VSCODE_CHATGPT_VERSION
ARG VSCODE_CHATGPT_SHA256_AMD64
ARG VSCODE_CHATGPT_SHA256_ARM64
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y binutils curl ca-certificates jq unzip
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,from=components,source=code-server/install-extension,target=/usr/local/bin/install-extension \
    platform="linux-$(target-arch node)" \
    && claude="VSCODE_CLAUDE_CODE_SHA256_${TARGETARCH^^}" \
    && chatgpt="VSCODE_CHATGPT_SHA256_${TARGETARCH^^}" \
    && install-extension Anthropic claude-code "${VSCODE_CLAUDE_CODE_VERSION:?}" "${!claude:?}" /out "${platform}" \
    && install-extension openai chatgpt "${VSCODE_CHATGPT_VERSION:?}" "${!chatgpt:?}" /out "${platform}" \
    # Deduplicate the ~381 MB claude and ~315 MB codex native binaries against
    # components/coding-agents (/opt/coding-agents/bin/{claude,codex}) and drop
    # ~331 MB of non-English locale JS bundles in openai.chatgpt/webview/assets.
    && claude_bin="/out/usr/local/share/code-server/extensions/anthropic.claude-code-${VSCODE_CLAUDE_CODE_VERSION}/resources/native-binary/claude" \
    && test -f "${claude_bin}" \
    && ln -sf /opt/coding-agents/bin/claude "${claude_bin}" \
    && codex_bins=(/out/usr/local/share/code-server/extensions/openai.chatgpt-"${VSCODE_CHATGPT_VERSION}"/bin/linux-*/codex) \
    && [ "${#codex_bins[@]}" -ge 1 ] && test -f "${codex_bins[0]}" \
    && for cb in "${codex_bins[@]}"; do \
        ln -sf /opt/coding-agents/bin/codex "${cb}"; \
        bin_dir="$(dirname "${cb}")"; \
        # The extension's codex symlink runs /opt/coding-agents/libexec/codex,
        # which resolves codex-code-mode-host beside itself; remove the unused
        # ~70 MB duplicate bundled in the extension.
        test -f "${bin_dir}/codex-code-mode-host" && rm -f "${bin_dir}/codex-code-mode-host"; \
        # Deduplicate the identical 5.4 MB rg pair inside the extension.
        if [ -f "${bin_dir}/rg" ] && [ -f "${bin_dir}/codex-path/rg" ] && cmp -s "${bin_dir}/rg" "${bin_dir}/codex-path/rg"; then \
            ln -sf ../rg "${bin_dir}/codex-path/rg"; \
        fi; \
        # Strip DWARF debug info (~28.5 MB) from codex-voice-host.
        if [ -f "${bin_dir}/codex-resources/voice/bin/codex-voice-host" ]; then \
            strip --strip-debug "${bin_dir}/codex-resources/voice/bin/codex-voice-host"; \
        fi; \
    done \
    && chatgpt_assets="/out/usr/local/share/code-server/extensions/openai.chatgpt-${VSCODE_CHATGPT_VERSION}/webview/assets" \
    && if [ -d "${chatgpt_assets}" ]; then \
         find "${chatgpt_assets}" -maxdepth 1 -type f \
           -regextype posix-extended \
           -regex '.*/[a-z]{2,3}(-[A-Za-z0-9]{2,4})?-[0-9a-f]{12}\.js$' \
           ! -name 'en-*' ! -name 'en_*.js' -delete; \
       fi \
    && install -d -m 0755 /out/opt/scidesktop/manifest.d \
    && printf '{"anthropic.claude-code": "%s", "openai.chatgpt": "%s"}\n' \
        "${VSCODE_CLAUDE_CODE_VERSION}" "${VSCODE_CHATGPT_VERSION}" \
        > /out/opt/scidesktop/manifest.d/vscode-coding-agents.json

FROM scratch AS component
COPY --from=build /out/ /

FROM os AS test
COPY --from=code-server / /
COPY --from=coding-agents / /
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=tests,source=vscode-extensions-check.py,target=/tmp/vscode-extensions-check.py \
    /opt/conda/bin/python /tmp/vscode-extensions-check.py vscode-coding-agents \
    && test -x /usr/local/share/code-server/extensions/anthropic.claude-code-*/resources/native-binary/claude \
    && test -x /usr/local/share/code-server/extensions/openai.chatgpt-*/bin/linux-*/codex \
    && ! ls /usr/local/share/code-server/extensions/openai.chatgpt-*/bin/linux-*/codex-code-mode-host >/dev/null 2>&1
