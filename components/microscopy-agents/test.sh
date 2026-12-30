#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user, with
# coding-agents and the home-defaults hook. Nothing talks to a model provider.
set -euo pipefail
HOME="$(mktemp -d)"
export HOME
trap 'rm -rf "${HOME}"' EXIT
cd "${HOME}"
component=/opt/microscopy-agents

# A new home gets the instructions where each agent reads its user-level ones,
# beside the settings coding-agents ships, which stay intact.
/usr/local/bin/before-notebook.d/25-home-defaults
for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
    cmp "${HOME}/${file}" "${component}/AGENTS.md"
done
for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
    cmp "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}"
done

# A file the user already has is preserved on subsequent startups.
echo mine > "${HOME}/.codex/AGENTS.md.new" && mv "${HOME}/.codex/AGENTS.md.new" "${HOME}/.codex/AGENTS.md"
/usr/local/bin/before-notebook.d/25-home-defaults
[ "$(cat "${HOME}/.codex/AGENTS.md")" = mine ]

# Switching domain images with a persistent home refreshes dangling image-managed
# /opt/<domain>-agents/AGENTS.md symlinks at the known agent instruction paths
# while preserving custom user symlinks (even under /opt/local/custom-agents/).
ln -sf /opt/neurodesk-agents/AGENTS.md "${HOME}/.claude/CLAUDE.md"
ln -sf /opt/local/custom-agents/AGENTS.md "${HOME}/.config/opencode/AGENTS.md"
ln -sf /opt/local/custom-agents/config.toml "${HOME}/.codex/config.toml"
ln -sf $'/opt/neurodesk-agents/AGENTS.md\n' "${HOME}/.codex/AGENTS.md"
/usr/local/bin/before-notebook.d/25-home-defaults
[ "$(readlink "${HOME}/.claude/CLAUDE.md")" = "${component}/AGENTS.md" ]
[ "$(readlink "${HOME}/.config/opencode/AGENTS.md")" = "/opt/local/custom-agents/AGENTS.md" ]
[ "$(readlink "${HOME}/.codex/config.toml")" = "/opt/local/custom-agents/config.toml" ]
nl_target="$(readlink -n "${HOME}/.codex/AGENTS.md" && printf X)"
[ "${nl_target%X}" = $'/opt/neurodesk-agents/AGENTS.md\n' ]

# No secret, token, preset model, or hardcoded external URL is shipped.
if grep -rnE '"model"|sk-[A-Za-z0-9]{8}|Bearer |https?://' "${component}"; then
    echo "microscopy-agents unexpectedly presets a model, endpoint URL, or credential" >&2
    exit 1
fi

# Required governance and guidance clauses stay present.
for text in \
    "No credentials or secrets" \
    "No PPI or sensitive data" \
    "No model training on institutional data" \
    "Raw data is read-only" \
    "local or sovereign LLM" \
    "not a technical enforcement mechanism"; do
    grep -qF "${text}" "${component}/AGENTS.md" || {
        echo "microscopy-agents/AGENTS.md missing required guidance: ${text}" >&2
        exit 1
    }
done
