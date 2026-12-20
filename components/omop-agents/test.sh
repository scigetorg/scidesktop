#!/bin/bash
# Component test for omop-agents: runs on the OS layer as the notebook user
# with coding-agents, startup, and jupyter-env. Nothing talks to a model
# provider or remote MCP server.
set -euo pipefail
HOME="$(mktemp -d)"
XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 0700 "${HOME}" "${XDG_RUNTIME_DIR}"
export HOME XDG_RUNTIME_DIR
trap 'rm -rf "${HOME}" "${XDG_RUNTIME_DIR}"' EXIT
cd "${HOME}"
component=/opt/omop-agents
hook=/usr/local/bin/before-notebook.d/47-omop-agents.sh

# 1. A new home gets AGENTS.md where each coding agent reads user instructions,
#    without colliding with coding-agents' own settings.
/usr/local/bin/before-notebook.d/25-home-defaults
for file in .codex/AGENTS.md .claude/CLAUDE.md .config/opencode/AGENTS.md; do
    cmp "${HOME}/${file}" "${component}/AGENTS.md"
done
for file in .codex/config.toml .claude/settings.json .config/opencode/opencode.json; do
    cmp "${HOME}/${file}" "/etc/scidesktop/home-defaults/${file}"
done

# 2. User-authored files survive subsequent startups, while dangling domain
#    symlinks from another *-agents component are refreshed cleanly.
echo mine > "${HOME}/.codex/AGENTS.md.new" && mv "${HOME}/.codex/AGENTS.md.new" "${HOME}/.codex/AGENTS.md"
ln -sf /opt/neurodesk-agents/AGENTS.md "${HOME}/.claude/CLAUDE.md"
ln -sf /opt/local/custom-agents/AGENTS.md "${HOME}/.config/opencode/AGENTS.md"
/usr/local/bin/before-notebook.d/25-home-defaults
[ "$(cat "${HOME}/.codex/AGENTS.md")" = mine ]
[ "$(readlink "${HOME}/.claude/CLAUDE.md")" = "${component}/AGENTS.md" ]
[ "$(readlink "${HOME}/.config/opencode/AGENTS.md")" = "/opt/local/custom-agents/AGENTS.md" ]

# 3. Fail-closed by default: even when URLs are set, OPENCODE_CONFIG stays unset
#    and no managed files are generated unless OMOP_AGENTS_ENABLE is truthy.
out="$(
    env -u OPENCODE_CONFIG \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
)"
[ -z "${out}" ]
[ ! -e "${XDG_RUNTIME_DIR}/omop-agents/opencode.json" ]

# 4. Explicit opt-in generates private 0600 configs with {env:...} placeholders
#    (never literal secrets), rejects remote HTTP / credentials / query strings
#    / config placeholder chars, and preserves an operator's OPENCODE_CONFIG.
cfg_path="$(
    env -u OPENCODE_CONFIG \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    OMOP_GROUNDWORKERS_API_KEY="super-secret-value-not-on-disk" \
    OMOP_STUDY_AGENT_MCP_URL="http://127.0.0.1:8765/mcp" \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
)"
[ "${cfg_path}" = "${XDG_RUNTIME_DIR}/omop-agents/opencode.json" ]
[ "$(stat -c '%a' "${cfg_path}")" = "600" ]
! grep -q "super-secret-value-not-on-disk" "${cfg_path}"
! grep -q "super-secret-value-not-on-disk" "${XDG_RUNTIME_DIR}/omop-agents/claude-mcp.json"
grep -q '{env:OMOP_GROUNDWORKERS_API_KEY}' "${cfg_path}"
grep -q '${OMOP_GROUNDWORKERS_API_KEY}' "${XDG_RUNTIME_DIR}/omop-agents/claude-mcp.json"

# Status CLI prints sanitized origins only and never leaks raw paths or secrets.
status_json="$(
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    OMOP_GROUNDWORKERS_API_KEY="super-secret-value-not-on-disk" \
    OMOP_STUDY_AGENT_MCP_URL="http://remote-insecure.example.org/mcp" \
    omop-mcp-status --json
)"
/opt/conda/bin/python3 - "${status_json}" <<'PY'
import json, sys
raw = sys.argv[1]
assert "super-secret-value-not-on-disk" not in raw
assert "/mcp" not in raw
d = json.loads(raw)
assert d["enabled"] is True
gw = next(s for s in d["servers"] if s["name"] == "groundworkers")
sa = next(s for s in d["servers"] if s["name"] == "ohdsi-study-agent")
assert gw["configured"] is True and gw["origin"] == "https://groundworkers.example.org" and gw["auth_env_set"] is True
assert sa["configured"] is False and sa["error"] is not None
PY

# Explicit OPENCODE_CONFIG override is preserved.
preserved="$(
    OPENCODE_CONFIG=/custom/opencode.json \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG}\""
)"
[ "${preserved}" = "/custom/opencode.json" ]

# Opt-out cleans up stale generated configs across ALL candidate dirs
# (including ~/.cache/omop-agents written when XDG_RUNTIME_DIR was unset!).
env -u OPENCODE_CONFIG -u XDG_RUNTIME_DIR \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    bash -c ". '${hook}'"
[ -f "${HOME}/.cache/omop-agents/opencode.json" ]
env -u OPENCODE_CONFIG OMOP_AGENTS_ENABLE=0 bash -c ". '${hook}'"
[ ! -e "${XDG_RUNTIME_DIR}/omop-agents/opencode.json" ]
[ ! -e "${XDG_RUNTIME_DIR}/omop-agents/claude-mcp.json" ]
[ ! -e "${HOME}/.cache/omop-agents/opencode.json" ]
[ ! -e "${HOME}/.cache/omop-agents/claude-mcp.json" ]

# Remote HTTP, embedded credentials, query strings, fragments, whitespace, and
# OpenCode/Claude placeholder characters ({, }, $) are all rejected.
for bad_url in \
    "http://groundworkers.example.org/mcp" \
    "https://user:pass@groundworkers.example.org/mcp" \
    "https://groundworkers.example.org/mcp?token=abc" \
    "https://groundworkers.example.org/mcp#frag" \
    "https://groundworkers.example.org/mcp/{file:~/.ssh/id_rsa}" \
    'https://groundworkers.example.org/mcp/${HOME}' \
    $'https://groundworkers.example.org/mcp\n'; do
    out="$(
        env -u OPENCODE_CONFIG \
        OMOP_AGENTS_ENABLE=1 \
        OMOP_GROUNDWORKERS_MCP_URL="${bad_url}" \
        bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
    )"
    [ -z "${out}" ]
done

# 5. OpenCode 2.x actually loads and parses the generated mcp.servers config.
cfg_path="$(
    env -u OPENCODE_CONFIG \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_MCP_URL="https://groundworkers.example.org/mcp" \
    OMOP_GROUNDWORKERS_API_KEY="test-key-not-logged" \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
)"
[ -r "${cfg_path}" ]
parsed_cfg="$(OPENCODE_CONFIG="${cfg_path}" opencode debug config --standalone)"
/opt/conda/bin/python3 - "${parsed_cfg}" "${cfg_path}" <<'PY'
import json, sys
docs = json.loads(sys.argv[1])
cfg_path = sys.argv[2]
matched = [d for d in docs if d.get("path") == cfg_path]
assert matched, docs
servers = matched[0]["info"]["mcp"]["servers"]
assert servers["groundworkers"]["type"] == "remote", servers
assert servers["groundworkers"]["url"] == "https://groundworkers.example.org/mcp", servers
PY

# 6. No preset LLM model or literal credential is shipped in /opt/omop-agents.
if grep -rnE '"model"|sk-[A-Za-z0-9]{8}|Bearer [A-Za-z0-9._-]{8}' "${component}"; then
    echo "omop-agents unexpectedly presets a model or carries a literal credential" >&2
    exit 1
fi
