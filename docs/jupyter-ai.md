# Jupyter AI: a chat with the coding agents in JupyterLab

Every image has [Jupyter AI](https://github.com/jupyterlab/jupyter-ai): a
chat panel in JupyterLab. Choose **Chat** in the launcher, or right-click a
folder and create a chat there. A chat is a `.chat` file in that folder, and
the agent works in that folder.

Jupyter AI 3 has no model of its own. It talks to the coding agents an image
has, over the Agent Client Protocol. Each agent is a persona in the menu below
the chat's text box:

| Image | Personas |
| --- | --- |
| `scidesktop` and every image built on it (`microdesktop`, `datadesktop`, `dermdesktop`, `ecodesktop`, `preclinicaldesktop`, `molecularimagingdesktop`, `genomicsdesktop`, `omopdesktop`, `neurodesktop`, `mrseqdesktop`, `molecularmodelingdesktop`, `engineeringdesktop`, `astronomydesktop`) | **OpenCode**, **Codex** and **Claude** |
| a custom image without `coding-agents` or `acp-adapters` | none (or **OpenCode** only, with `coding-agents` alone) |

A message goes to the agent selected in that menu. A new chat has **OpenCode**
selected, and each chat can use another. An `@`-mention of an agent does not
send it the message, although the text box still says "@ to mention"; `@file:`
attaches a file. With **No one** selected, nothing answers.

The agent a persona runs is the image's own, started for the chat as the
notebook user. It uses that agent's sign-in and configuration: what `codex`,
`claude` or `opencode` does in a terminal, it does in the chat. Sign in to it
in a terminal first ([coding-agents.md](coding-agents.md)).

OpenCode speaks the protocol itself (`opencode acp`). Codex and Claude Code
need an adapter each, which the `acp-adapters` component brings
([below](#the-adapters-for-codex-and-claude-code)).

## Nothing preset

It is part of the base's Jupyter environment (`components/jupyter-env`), so
it carries no provider key, endpoint or model preset, and none can be set in
it: a model is the agent's business. An image gives its users a default
provider through the agent's own extension points
([coding-agents.md](coding-agents.md#extending-them-in-a-domain-image)).
neurodesktop does: its `neurodesk-agents` component names the Neurodesk
provider for OpenCode, and the OpenCode persona in neurodesktop's chat uses
it, with `NEURODESK_API_KEY` from the deployment.

The agent a new chat has selected is a setting of `coding-agents`
(`PersonaManager.default_persona_id`, in its part of the Jupyter
configuration). A user can name another, or `None`, in
`~/.jupyter/jupyter_server_config.py`.

## What is installed

`jupyter-ai` 3.3.0 from conda-forge, in the Jupyter environment's lock for
both architectures, with what it depends on: the chat (`jupyterlab-chat`,
`jupyter-chat-components`), the agent client (`jupyter-ai-acp-client`), the
persona manager, router and chat commands (`jupyter-ai-chat-commands`), live
documents (`jupyter-live-content`) and the notebook tools the agents can call
(`jupyter-ai-tools`, `jupyter-server-mcp`). The optional model packages
(`jupyter-ai-litellm`, Jupyternaut, the `%%ai` magics) are not installed.

Three anchored build-time patches apply to Jupyter AI packages in
`components/jupyter-env/patches/`:

- `acp_client_workarounds.py` (from neurodesktop) patches
  `jupyter-ai-acp-client` 0.4.0 to demote its four per-event `INFO` logs
  (`agent_message_chunk`, `session_update`, `tool_call_start`,
  `tool_call_progress`) to `DEBUG`, keeping server logs readable during
  streaming replies. OpenCode 2.x support is native in `0.4.0`.
- `jupyter_ai_chat_commands_compat.py` patches `jupyter-ai-chat-commands` 0.0.4
  to drop the leftover template `/jupyter-ai-chat-commands/get-example` client
  call and server handler and widen its `@jupyter/chat` shared-singleton range
  to `>=0.17.0 <1` (renaming modified webpack assets by content hash) so
  `jupyterlab-chat` 0.26.x loads without version-mismatch warnings while
  keeping `@file:` and `/refresh-personas` intact.
- `persona_manager_mcp_port.py` patches `jupyter-ai-persona-manager` 0.4.0.
  The Jupyter MCP server listens on a free port the system picks, but the
  agents were given port 0. They now get the real port.

Each is tied to the exact upstream text or file hash, and the build fails when
that changes, so an update cannot keep or misapply a workaround silently.

## The adapters for Codex and Claude Code

`acp-adapters` is included in `scidesktop` alongside `coding-agents`. It holds
`codex-acp` and `claude-agent-acp`, the programs Jupyter AI
starts for its Codex and Claude personas, at `/opt/acp-adapters`.

- **They are Node.js programs.** At runtime they share `code-server`'s
  Node.js interpreter at `/opt/code-server/lib/node` rather than shipping a
  second Node binary, and no `node` or `npm` command is added to `PATH`.
- **They are installed from a lock.** `npm ci` installs exactly
  `components/acp-adapters/package-lock.json`, checks each package's
  integrity hash and runs no install script.
- **They run the shared agent launchers.** Each adapter's package would bring its
  own copy of its agent, about 250 MB each. The lock's optional packages are
  left out, and the commands point the adapters at
  `/opt/coding-agents/bin/codex` and `/opt/coding-agents/bin/claude`
  (`CODEX_PATH` and `CLAUDE_CODE_EXECUTABLE` name others). The build fails
  if a copy is installed after all. The launchers also honor
  [per-user upgrades](coding-agents.md#updating-your-agents).
- **Codex compatibility is enforced at build time.**
  `components/acp-adapters/verify_codex_acp_compatibility.cjs` checks that
  `CODEX_VERSION` satisfies `codex-acp`'s declared `@openai/codex` semver
  range unless `CODEX_ACP_RANGE_EXCEPTION` in `docker-bake.hcl` equals
  `CODEX_VERSION` exactly for a deliberate, probe-validated exception.

To update an adapter, change its version in
`components/acp-adapters/package.json` and run `components/acp-adapters/lock`.
An adapter is written against a range of its agent's versions; the
component's test verifies `initialize` (adapter handshake) and `session/new`
(agent launch) both through the default wrappers and through a recording shim
confirming the agent launchers receive their expected flags.

## What is left out

- **Seeding `AGENTS.md` into a chat's folder**, which neurodesktop does with a
  contents hook. The agents here read their instructions from the home
  ([coding-agents.md](coding-agents.md)).
- **neurodesktop's widget and collaboration patches.** They work around
  `jupyter-collaboration` and `jupyter-server-documents`, which Jupyter AI
  3.3 on conda-forge no longer needs.

## Checks

`components/jupyter-env`'s test checks the extensions load, are compatible
with this JupyterLab and carry the workarounds, and lists the Jupyter MCP
server's tools at the address the agents get. `test/core/test_common.py` checks on
every image that JupyterLab's page loads the chat extensions and the
notebook server loads theirs. `components/acp-adapters/tests/` starts each adapter in a session, verifies
`initialize` and `session/new` against both the default launchers and a
recording shim, and leaves opening a chat to manual browser testing (`NOT TESTED`).

## Licences

Jupyter AI and its packages are BSD-3-Clause (Project Jupyter). The
workarounds file is MIT, from neurodesktop. The two adapters are Apache-2.0;
their dependencies' licences are in `/opt/acp-adapters/lib/node_modules`.
Node.js is MIT (shared from `components/code-server`).
Notebook Intelligence (`components/notebook-intelligence`) is GPL-3.0,
installed from its upstream PyPI release with three anchored build-time patches
(without neurodesktop's settings-refresh or Ollama empty-family patches):

- `patch_nbi_claude.py`: gates `ClaudeCodeClient.__init__`'s background CLI
  connect on `claude_settings.enabled`.
- `patch_nbi_tokenizer.py`: defers `warm_tokenizer_encoding()` from startup
  until the first chat request.
- `patch_nbi_unconfigured.py`: defaults unconfigured `chat_model` and
  `inline_completion_model` to `{"provider": "none", "model": "none"}` so fresh
  workspaces stay quietly idle until a user configures a provider (operators
  using `NBI_CHAT_MODEL_*` or `NBI_INLINE_COMPLETION_MODEL_*` env overrides
  must therefore set both provider and model ID together), and demotes
  unreachable local Ollama `ConnectionError` probe logs to `DEBUG`.

Its licence text is in `/opt/notebook-intelligence/licenses/LICENSE`, the
modification notice and upstream corresponding-source directions are in
`/opt/notebook-intelligence/licenses/SOURCE`, and all three patch scripts ship
next to them under `/opt/notebook-intelligence/licenses/`.
