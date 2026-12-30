# syntax=docker/dockerfile:1
# Notebook Intelligence for JupyterLab (GPL-3.0) at /opt/notebook-intelligence:
# AI coding assistant and inline completions inside JupyterLab. Installed outside
# /opt/conda from the upstream PyPI release with only the delta packages not
# already provided by jupyter-env and anchored build-time patches
# (patch_nbi_claude.py, patch_nbi_tokenizer.py, patch_nbi_unconfigured.py);
# the server extension registers via /etc/scidesktop/jupyter_server_config.d
# and the prebuilt labextension is symlinked under
# /usr/local/share/jupyter/labextensions.
# Included in scidesktop (docs/images.md).

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y binutils ca-certificates
# A pin changed without ./lock fails here rather than installing the old lock.
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/requirements.in /src/requirements.lock
COPY requirements.lock patch_nbi_claude.py patch_nbi_tokenizer.py patch_nbi_unconfigured.py /tmp/
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=strip-debug,target=/usr/local/bin/strip-debug \
    /opt/conda/bin/python -m pip install \
        --no-cache-dir --no-deps --require-hashes --no-compile \
        --target /out/opt/notebook-intelligence/lib -r /tmp/requirements.lock \
    # Gate ClaudeCodeClient.__init__()'s background handshake on enabled mode so
    # idle sessions do not spawn a ~165 MiB `claude` CLI subprocess on boot.
    && /opt/conda/bin/python /tmp/patch_nbi_claude.py \
        /out/opt/notebook-intelligence/lib/notebook_intelligence/claude.py \
    # Defer tiktoken warmup until first chat request so idle sessions do not
    # spend ~69 MiB RAM or make an outbound Azure download on boot.
    && /opt/conda/bin/python /tmp/patch_nbi_tokenizer.py \
        /out/opt/notebook-intelligence/lib/notebook_intelligence/extension.py \
    # Keep fresh workspaces quietly idle until a user opts into a provider,
    # and silence local Ollama ConnectionError warnings when Ollama is not running.
    && /opt/conda/bin/python /tmp/patch_nbi_unconfigured.py \
        /out/opt/notebook-intelligence/lib/notebook_intelligence \
    # claude-agent-sdk (MIT) vendors a ~260 MB Claude Code CLI binary; remove it
    # so Notebook Intelligence uses /usr/local/bin/claude from coding-agents.
    # test -d fails loudly if the SDK relocates its bundle.
    && test -d /out/opt/notebook-intelligence/lib/claude_agent_sdk/_bundled \
    && rm -rf /out/opt/notebook-intelligence/lib/claude_agent_sdk/_bundled \
    # Remove unused LiteLLM proxy web UI / Swagger static assets (~22.6 MB),
    # keeping Python modules under litellm/proxy/ intact for client completions.
    && test -d /out/opt/notebook-intelligence/lib/litellm/proxy/_experimental/out \
    && test -d /out/opt/notebook-intelligence/lib/litellm/proxy/swagger \
    && rm -rf \
        /out/opt/notebook-intelligence/lib/litellm/proxy/_experimental/out \
        /out/opt/notebook-intelligence/lib/litellm/proxy/swagger \
    # Keep a single copy of the unmodified upstream labextension bundle.
    && labext=/out/opt/notebook-intelligence/lib/notebook_intelligence/labextension \
    && test -f "${labext}/package.json" \
    && test -n "$(find "${labext}/static" -type f -name 'remoteEntry*.js')" \
    && rm -rf /out/opt/notebook-intelligence/lib/share/jupyter/labextensions/@plmbr/notebook-intelligence \
    && rm -rf /out/opt/notebook-intelligence/lib/bin \
    && find /out/opt/notebook-intelligence -type d -name __pycache__ -prune -exec rm -rf {} + \
    # Strip DWARF debug info from native extensions before bytecode compilation.
    && strip-debug /out/opt/notebook-intelligence/lib
# Hardlink byte-identical WASM bundles (~5.3 MiB saved while preserving every
# hashed asset filename) and pre-compile startup-imported bytecode under
# immutable root-owned /opt/notebook-intelligence/lib with UNCHECKED_HASH.
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda <<'EOF'
set -euo pipefail
/opt/conda/bin/python - <<'PY'
import filecmp, hashlib, os, pathlib

root = pathlib.Path("/out/opt/notebook-intelligence/lib/notebook_intelligence/labextension/static")
seen = {}
linked = 0
for p in sorted(root.glob("*.wasm")):
    if not p.is_file() or p.is_symlink():
        continue
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    first = seen.get(h)
    if first is None:
        seen[h] = p
    elif filecmp.cmp(first, p, shallow=False):
        os.remove(p)
        os.link(first, p)
        assert p.stat().st_ino == first.stat().st_ino
        linked += 1
print(f"hardlinked {linked} identical WASM bundle(s)")
assert linked >= 1, "expected at least one duplicate WASM bundle to hardlink"
PY
PYTHONDONTWRITEBYTECODE=1 LITELLM_LOCAL_MODEL_COST_MAP=True \
    PYTHONPATH=/out/opt/notebook-intelligence/lib \
    /opt/conda/bin/python - <<'PY'
import pathlib, py_compile, sys
import notebook_intelligence, notebook_intelligence.extension, litellm  # noqa: F401

build_root = pathlib.Path("/out/opt/notebook-intelligence/lib").resolve()
runtime_root = pathlib.Path("/opt/notebook-intelligence/lib")
mode = py_compile.PycInvalidationMode.UNCHECKED_HASH
seen = set()
for mod in list(sys.modules.values()):
    src = getattr(mod, "__file__", None)
    if src and src.endswith(".py"):
        p = pathlib.Path(src).resolve()
        if p.is_relative_to(build_root) and p.is_file():
            seen.add(p)
for p in sorted(seen):
    py_compile.compile(
        str(p),
        dfile=str(runtime_root / p.relative_to(build_root)),
        doraise=True,
        invalidation_mode=mode,
    )
print(f"pre-compiled {len(seen)} startup .pyc files in /opt/notebook-intelligence/lib")
assert len(seen) >= 80, len(seen)
PY
EOF
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    # Notebook Intelligence is GPL-3.0; place its licence text, modification
    # notice (GPL-3.0 s.5(a)), patch scripts, and upstream corresponding-source
    # directions next to the installed package.
    nbi_ver="$(PYTHONPATH=/out/opt/notebook-intelligence/lib /opt/conda/bin/python -c 'import importlib.metadata as m; print(m.version("notebook-intelligence"))')" \
    && install -d -m 0755 /out/opt/notebook-intelligence/licenses \
    && install -m 0644 "/out/opt/notebook-intelligence/lib/notebook_intelligence-${nbi_ver}.dist-info/licenses/LICENSE" \
        /out/opt/notebook-intelligence/licenses/LICENSE \
    && install -m 0644 /tmp/patch_nbi_claude.py \
        /out/opt/notebook-intelligence/licenses/patch_nbi_claude.py \
    && install -m 0644 /tmp/patch_nbi_tokenizer.py \
        /out/opt/notebook-intelligence/licenses/patch_nbi_tokenizer.py \
    && install -m 0644 /tmp/patch_nbi_unconfigured.py \
        /out/opt/notebook-intelligence/licenses/patch_nbi_unconfigured.py \
    && grep -q "GNU GENERAL PUBLIC LICENSE" /out/opt/notebook-intelligence/licenses/LICENSE \
    && grep -q "Version 3" /out/opt/notebook-intelligence/licenses/LICENSE \
    && printf '%s\n' \
        "notebook-intelligence ${nbi_ver}, GPL-3.0, modified (2026-12-04, 2026-12-26, 2026-12-29):" \
        "1. notebook_intelligence/claude.py is patched by patch_nbi_claude.py" \
        "(included in this directory and at" \
        "https://github.com/scigetorg/scidesktop/tree/main/components/notebook-intelligence)" \
        "to gate ClaudeCodeClient.__init__()'s background CLI connect on" \
        "claude_settings.enabled." \
        "2. notebook_intelligence/extension.py is patched by patch_nbi_tokenizer.py" \
        "(included in this directory and at the same repository path) to defer" \
        "warm_tokenizer_encoding() from startup until first chat request." \
        "3. notebook_intelligence/config.py and" \
        "notebook_intelligence/llm_providers/ollama_llm_provider.py are patched by" \
        "patch_nbi_unconfigured.py (included in this directory and at the same" \
        "repository path) to default chat_model and inline_completion_model to" \
        "none until configured and demote unreachable local Ollama ConnectionError" \
        "logs to DEBUG." \
        "Upstream corresponding source for this version:" \
        "https://github.com/plmbr/notebook-intelligence/tree/v${nbi_ver}" \
        > /out/opt/notebook-intelligence/licenses/SOURCE \
    # JupyterLab discovers the federated extension here without a second copy.
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions/@plmbr /out/opt/scidesktop/manifest.d \
    && ln -s /opt/notebook-intelligence/lib/notebook_intelligence/labextension \
        /out/usr/local/share/jupyter/labextensions/@plmbr/notebook-intelligence \
    && chmod -R a+rX,go-w /out \
    && PYTHONPATH=/out/opt/notebook-intelligence/lib /opt/conda/bin/python -c \
        'import importlib.metadata as m, json; json.dump({p: m.version(p) for p in ("notebook-intelligence", "litellm", "claude-agent-sdk")}, open("/out/opt/scidesktop/manifest.d/notebook-intelligence.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/notebook-intelligence.json

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

FROM os AS test
COPY --from=coding-agents / /
COPY --from=component / /
COPY --chmod=0755 test.sh /tmp/test.sh
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    bash /tmp/test.sh
