#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user, with
# the coding agents and the home-defaults hook. Nothing here talks to a
# model provider.
set -euo pipefail
HOME="$(mktemp -d)"
export HOME
trap 'rm -rf "${HOME}"' EXIT
cd "${HOME}"
component=/opt/neurodesk-agents

# A new home gets the instructions where each agent reads its user-level ones,
# beside the settings coding-agents ships, which stay as they are.
/usr/local/bin/before-notebook.d/25-home-defaults
for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
    cmp "${HOME}/${file}" "${component}/AGENTS.md"
done
for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
    cmp "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}"
done
# A file the user already has is theirs.
echo mine > "${HOME}/.codex/AGENTS.md.new" && mv "${HOME}/.codex/AGENTS.md.new" "${HOME}/.codex/AGENTS.md"
/usr/local/bin/before-notebook.d/25-home-defaults
[ "$(cat "${HOME}/.codex/AGENTS.md")" = mine ]

# The start hook points OpenCode at the provider file and keeps a
# deployment's own choice.
hook=/usr/local/bin/before-notebook.d/45-neurodesk-agents.sh
[ "$(env -u OPENCODE_CONFIG bash -c ". ${hook}; echo \"\${OPENCODE_CONFIG}\"")" = "${component}/opencode.json" ]
[ "$(OPENCODE_CONFIG=/elsewhere.json bash -c ". ${hook}; echo \"\${OPENCODE_CONFIG}\"")" = /elsewhere.json ]

# OpenCode offers the Neurodesk model with the hook's setting, on top of the
# user's own configuration, and does not without it. No key is needed to list.
. "${hook}"
# OpenCode gives its own start-up a fixed time ("Location plugins did not
# finish activating" or "No plugins were active in ... after 5s"), which a
# builder running every component's test at once can exceed during a cold OS
# rebuild. Only those timeout errors are tried again, with backoff so retries
# outlast the CPU saturation window.
list_models() {
    local out="$1"; shift
    for attempt in 1 2 3 4 5 6; do
        "$@" opencode models --standalone > "${out}" 2>&1 && return 0
        if [ "${attempt}" = 6 ] || ! grep -qE 'did not finish activating|No plugins were active in ' "${out}"; then
            cat "${out}" >&2
            return 1
        fi
        sleep $((attempt * 10))
    done
}
list_models "${HOME}/models"
grep -qx 'neurodesk/neurodesk' "${HOME}/models" || { cat "${HOME}/models" >&2; exit 1; }
list_models "${HOME}/models-without" env -u OPENCODE_CONFIG
if grep -q '^neurodesk/' "${HOME}/models-without"; then
    echo "OpenCode offers the Neurodesk model without the hook's setting" >&2
    exit 1
fi

# The key comes from the session's environment and nowhere else: no secret,
# token or default model is preset.
grep -q '"apiKey": "{env:NEURODESK_API_KEY}"' "${component}/opencode.json"
[ -z "${NEURODESK_API_KEY:-}" ]
if grep -rnE '"model"|sk-[A-Za-z0-9]{8}|Bearer ' "${component}"; then
    echo "the files above preset a model or carry a credential" >&2
    exit 1
fi
