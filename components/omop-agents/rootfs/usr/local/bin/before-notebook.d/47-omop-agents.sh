# shellcheck shell=bash
# Sourced by start.sh: governance-gated, opt-in (default OFF) MCP overlay
# wiring for Groundworkers and OHDSI Study Agent.
#
# When OMOP_AGENTS_ENABLE is unset/false, removes any stale generated MCP
# overlay and leaves OPENCODE_CONFIG untouched. When explicitly opted in with
# either OMOP_GROUNDWORKERS_TRANSPORT=stdio + validated read-only OA_CONFIG_PATH
# or valid HTTPS (or loopback HTTP) endpoints, generates a private per-user
# OpenCode MCP overlay (never writing literal credentials or hardcoded models)
# and points OPENCODE_CONFIG at it if unset.
#
# Never uses `set -e`/`-u` or `exit` (sourced by start.sh).

if [ -x /opt/omop-agents/bin/omop-agents-configure ]; then
    _omop_ag_cfg=""
    if [ "$(id -u)" -eq 0 ] && [ -x /opt/scidesktop/run-as-user ]; then
        _omop_ag_cfg="$(/opt/scidesktop/run-as-user /opt/omop-agents/bin/omop-agents-configure --apply || true)"
    else
        _omop_ag_cfg="$(/opt/omop-agents/bin/omop-agents-configure --apply || true)"
    fi
    if [ -n "${_omop_ag_cfg}" ] && [ -z "${OPENCODE_CONFIG:-}" ]; then
        export OPENCODE_CONFIG="${_omop_ag_cfg}"
    fi
    unset _omop_ag_cfg
fi
