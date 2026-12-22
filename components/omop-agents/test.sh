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

# 6. Local stdio Groundworkers MCP wiring (OMOP_GROUNDWORKERS_TRANSPORT=stdio):
#    - Presence of OA_CONFIG_PATH alone NEVER implicitly activates stdio.
#    - Explicit OMOP_GROUNDWORKERS_TRANSPORT=stdio with validated root-owned
#      read-only OMOP_AGENT_ASSETS_DIR + OA_CONFIG_PATH generates OpenCode 2.x
#      `type: "local"` and Claude `type: "stdio"` configs, parses cleanly with
#      `opencode debug config --standalone`, and ignores OMOP_GROUNDWORKERS_MCP_URL.
#    - Invalid transport or untrusted/escaping config fails closed with no fallback.
out_no_implicit="$(
    env -u OPENCODE_CONFIG -u OMOP_GROUNDWORKERS_TRANSPORT \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    OA_CONFIG_PATH=/omop/test-agent-assets/omop-config.toml \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
)"
[ -z "${out_no_implicit}" ]

stdio_cfg="$(
    env -u OPENCODE_CONFIG \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_TRANSPORT=stdio \
    OMOP_GROUNDWORKERS_MCP_URL="https://ignored-remote.example.org/mcp" \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    OA_CONFIG_PATH=/omop/test-agent-assets/omop-config.toml \
    bash -c ". '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
)"
[ "${stdio_cfg}" = "${XDG_RUNTIME_DIR}/omop-agents/opencode.json" ]
[ "$(stat -c '%a' "${stdio_cfg}")" = "600" ]
! grep -q "ignored-remote.example.org" "${stdio_cfg}"
! grep -q "/omop/test-agent-assets" "${stdio_cfg}"

# Verify OpenCode 2.x parses the generated `type: "local"` stdio entry cleanly.
parsed_stdio="$(OPENCODE_CONFIG="${stdio_cfg}" opencode debug config --standalone)"
/opt/conda/bin/python3 - "${parsed_stdio}" "${stdio_cfg}" "${XDG_RUNTIME_DIR}/omop-agents/claude-mcp.json" <<'PY'
import json, sys
docs = json.loads(sys.argv[1])
cfg_path = sys.argv[2]
claude_path = sys.argv[3]
matched = [d for d in docs if d.get("path") == cfg_path]
assert matched, docs
gw = matched[0]["info"]["mcp"]["servers"]["groundworkers"]
assert gw["type"] == "local", gw
assert gw["command"] == ["/opt/omop-agents/bin/omop-groundworkers-mcp"], gw
cl = json.load(open(claude_path))["mcpServers"]["groundworkers"]
assert cl == {"type": "stdio", "command": "/opt/omop-agents/bin/omop-groundworkers-mcp", "args": []}, cl
PY

# Status reports stdio transport, logical config path, and ignored remote URL.
stdio_status="$(
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_TRANSPORT=stdio \
    OMOP_GROUNDWORKERS_MCP_URL="https://ignored-remote.example.org/mcp" \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    OA_CONFIG_PATH=/omop/test-agent-assets/omop-config.toml \
    omop-mcp-status --json
)"
/opt/conda/bin/python3 - "${stdio_status}" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
gw = next(s for s in d["servers"] if s["name"] == "groundworkers")
assert gw["transport"] == "stdio" and gw["configured"] is True, gw
assert gw["config_path"] == "/omop/test-agent-assets/omop-config.toml", gw
assert gw["ignored_url_env"] is True, gw
PY

# Unknown transport or escaping/missing config fails closed without fallback to remote URL.
for bad_args in \
    "OMOP_GROUNDWORKERS_TRANSPORT=bogus OMOP_GROUNDWORKERS_MCP_URL=https://groundworkers.example.org/mcp" \
    "OMOP_GROUNDWORKERS_TRANSPORT=stdio OMOP_GROUNDWORKERS_MCP_URL=https://groundworkers.example.org/mcp OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets-escape" \
    "OMOP_GROUNDWORKERS_TRANSPORT=stdio OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets OMOP_GROUNDWORKERS_VERSION=../bad"; do
    out_bad="$(
        env -u OPENCODE_CONFIG \
        OMOP_AGENTS_ENABLE=1 \
        bash -c "export ${bad_args}; . '${hook}'; printf '%s' \"\${OPENCODE_CONFIG:-}\""
    )"
    [ -z "${out_bad}" ]
done

# 7. End-to-end test of the fail-closed stdio wrapper (`omop-groundworkers-mcp`)
#    using the real `/usr/local/bin/sciget` binary against a local catalog cache
#    and a fake apptainer binary (configured via SCIGET_CONFIG apptainer_path).
sciget_work="$(mktemp -d)"
cat_url="https://example.invalid/domains.json"
cat_hash="$(printf '%s\n%s' "${cat_url}" "omop" | sha256sum | cut -c1-12)"
arch_tool="groundworkers"
[ "${TARGETARCH:-amd64}" = "arm64" ] && arch_tool="groundworkers_arm64"
mkdir -p "${sciget_work}/cache/catalogs/omop-${cat_hash}" \
    "${sciget_work}/containers/${arch_tool}_0.19.1_20261222"
touch "${sciget_work}/containers/${arch_tool}_0.19.1_20261222/${arch_tool}_0.19.1_20261222.simg"
printf '[{"name":"omop","url":"%s","domain":"omop","use":true,"dir":"%s/containers"}]\n' \
    "${cat_url}" "${sciget_work}" > "${sciget_work}/catalogs.json"
printf '{"%s":{"apps":{"%s 0.19.1":{"version":"20261222"}}}}\n' \
    "${arch_tool}" "${arch_tool}" > "${sciget_work}/cache/catalogs/omop-${cat_hash}/apps.json"
cat > "${sciget_work}/fake-apptainer" <<'SH'
#!/bin/bash
printf '%s\n' "$PWD" > "${FAKE_APPTAINER_LOG}.pwd"
printf '%s\n' "$@" > "${FAKE_APPTAINER_LOG}.argv"
printf 'OA=%s\nASSETS=%s\nPGPASS=%s\n' \
    "${APPTAINERENV_OA_CONFIG_PATH:-}" \
    "${APPTAINERENV_OMOP_AGENT_ASSETS_DIR:-}" \
    "${APPTAINERENV_PGPASSWORD:-}" > "${FAKE_APPTAINER_LOG}.env"
printf '{"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n'
SH
chmod 0755 "${sciget_work}/fake-apptainer"
printf '{"cache_dir":"%s/cache","apptainer_path":"%s/fake-apptainer"}\n' \
    "${sciget_work}" "${sciget_work}" > "${sciget_work}/config.json"

# Wrapper refuses to launch when disabled or transport != stdio (nothing on stdout).
! out_refused="$(OMOP_AGENTS_ENABLE=0 OMOP_GROUNDWORKERS_TRANSPORT=stdio /opt/omop-agents/bin/omop-groundworkers-mcp 2>/dev/null)"
[ -z "${out_refused}" ]

# Wrapper resolves exact tool/version, chdir('/'), forces --transport stdio
# --config-read-only --config-path, strips APPTAINERENV_PGPASSWORD, and emits
# ONLY the JSON-RPC response on stdout.
rpc_out="$(
    SCIGET_SYSTEM_CATALOGS="${sciget_work}/catalogs.json" \
    SCIGET_CONFIG="${sciget_work}/config.json" \
    FAKE_APPTAINER_LOG="${sciget_work}/call" \
    OMOP_AGENTS_ENABLE=1 \
    OMOP_GROUNDWORKERS_TRANSPORT=stdio \
    OMOP_AGENT_ASSETS_DIR=/omop/test-agent-assets \
    OA_CONFIG_PATH=/omop/test-agent-assets/omop-config.toml \
    APPTAINERENV_PGPASSWORD=must-be-stripped \
    /opt/omop-agents/bin/omop-groundworkers-mcp
)"
[ "${rpc_out}" = '{"jsonrpc":"2.0","id":1,"result":{"ok":true}}' ]
[ "$(cat "${sciget_work}/call.pwd")" = "/" ]
/opt/conda/bin/python3 - "${sciget_work}/call.argv" "${sciget_work}/containers/${arch_tool}_0.19.1_20261222/${arch_tool}_0.19.1_20261222.simg" <<'PY'
import sys
argv = open(sys.argv[1]).read().splitlines()
simg = sys.argv[2]
assert argv[:3] == ["--silent", "exec", "--cleanenv"], argv
assert "--pwd" in argv and argv[argv.index("--pwd") + 1] == "/", argv
expected_tail = [
    simg,
    "groundworkers",
    "--transport",
    "stdio",
    "--config-read-only",
    "--config-path",
    "/omop/test-agent-assets/omop-config.toml",
]
assert argv[-len(expected_tail):] == expected_tail, argv
PY
grep -qx "OA=/omop/test-agent-assets/omop-config.toml" "${sciget_work}/call.env"
grep -qx "ASSETS=/omop/test-agent-assets" "${sciget_work}/call.env"
grep -qx "PGPASS=" "${sciget_work}/call.env"
rm -rf "${sciget_work}"

# 8. No preset LLM model or literal credential is shipped in /opt/omop-agents.
if grep -rnE '"model"|sk-[A-Za-z0-9]{8}|Bearer [A-Za-z0-9._-]{8}' "${component}"; then
    echo "omop-agents unexpectedly presets a model or carries a literal credential" >&2
    exit 1
fi
