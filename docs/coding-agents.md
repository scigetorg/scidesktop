# Coding agents and T3 Code

`scidesktop` (and every domain image built on it) comes with four command-line
coding agents and a browser interface for them. They are separate components in
`components/`:

| Component | What it adds | Where |
| --- | --- | --- |
| `coding-agents` | [Codex](https://github.com/openai/codex), [Claude Code](https://code.claude.com/docs) and [OpenCode](https://opencode.ai) for terminals | `/opt/coding-agents`, commands `codex`, `claude`, `opencode` |
| `antigravity-acp` | Native Google Antigravity CLI and its ACP server for Gemini | `/opt/antigravity-acp`, command `agy` |
| `t3-code` | [T3 Code](https://github.com/pingdotgg/t3code), opened from the **scigent.ai** launcher tile | `/opt/t3-code`, command `t3` |

`t3-code` can also use separately installed agents.

## Using the agents

Open a terminal and run `codex`, `claude`, `agy` or `opencode`. Each asks you to sign
in to its provider the first time. The image presets no provider, model,
endpoint or key, and makes no request to a model on its own.

What an agent stores (its sign-in, settings and history) is in your home:
`~/.codex`, `~/.claude` and `~/.claude.json`, `~/.config/opencode` and
`~/.local/share/opencode`. Treat these folders as private.

### Platform guidance

`coding-agents` ships a concise, domain-neutral platform manifest at
`/etc/scidesktop/AGENTS.md` describing the container environment (unprivileged
session without `sudo`, Lmod/`sciget` container tools, Jupyter vs user Python
environments, cgroup memory/CPU limits via `scigethelpers info`, Slurm/`tmux`,
and prompt-injection hygiene). It is loaded from system-level paths so existing
persistent homes receive updates automatically while user, project and domain
guidance keeps precedence:

| Agent | System path | Precedence |
| --- | --- | --- |
| Claude Code | `/etc/claude-code/CLAUDE.md` (symlink to `/etc/scidesktop/AGENTS.md`) | loaded alongside `~/.claude/CLAUDE.md` and project `CLAUDE.md` |
| Codex | `/etc/codex/config.toml` (`developer_instructions`) | overridden by user `~/.codex/config.toml`, CLI `-c`, or client thread instructions |
| OpenCode | `/etc/opencode/opencode.json` (`instructions`) | combined with `~/.config/opencode/opencode.json` and `OPENCODE_CONFIG` |
| Antigravity (`agy`) | none | `agy` currently has no system-level `/etc/` instructions path |

### Updating your agents

Each session checks for newer releases in the background, up to a minute after
it starts, and installs them for the user. It checks Claude Code's `stable` channel and the
newest OpenCode and Antigravity. Codex stays within the image's minor version
(for example 0.180.x), because Jupyter AI's Codex adapter supports no other.
New chats use the new version. If an update fails, or the home has less than
2 GiB free or does not support file locks, the agent keeps its version. The
result is in `~/.local/share/scidesktop/agents/update.log`. The copies take up
to 1.7 GB in the home. An update removes a copy that the image has caught up
with.

To turn the check off:

- for one user: `touch ~/.local/share/scidesktop/agents/no-automatic-updates`
- for a deployment: set `SCIDESKTOP_AGENT_UPDATES=no`. With `image`,
  sessions run the image's versions only: the releases already in a home are
  removed at the start. Use it to recall a bad release.

T3 can report a new Codex or Claude release without showing an update
button for the bundled CLI. To update without waiting for the next session,
run the matching command in a terminal as the notebook user. Each installs the
vendor's release only if it is newer. `codex update` also installs a new minor
version, which Jupyter AI's adapter may not accept. No sudo or npm is needed.

```sh
codex update
claude update
opencode update
agy update
```

The launchers verify the download digest and executable version before
replacing the file at `~/.local/share/scidesktop/agents/<command>`. For Codex
that file is a link into a `codex-<version>.<id>/` directory, which holds `codex` and the
`codex-code-mode-host` it runs tools with. The previous version's directory is
kept for running sessions. The upgrade persists with the home directory.
Refresh the provider in **Settings → Providers** and start a new chat.
Running processes keep their version. Where several machines share the home
over NFS, an update on one can stop an agent that runs on another; restart it.
User-configured provider paths take precedence.

An older, prerelease, unresponsive or unreadable user binary, or a Codex
without its `codex-code-mode-host`, falls back to the image. To return to the
tested image version after an incompatible upgrade, turn the check off as
above and move the corresponding file out of that directory. Jupyter AI's
Codex and Claude adapters use the same launchers. The build verifies those
adapters against the bundled versions.

The `agy` launcher disables the agent's own background updates. The image does the
same in new Codex, Claude and OpenCode config files. Existing files are
preserved.

T3 checks vendor release services when refreshing providers on new
profiles. To avoid those requests on a restricted network, turn off
**Settings → Maintenance → Provider update checks**. T3 preserves that
choice across restarts. Manual updates still work with checks off if the
release services are reachable.

## Using T3 Code

Choose **scigent.ai** in JupyterLab's launcher. T3 Code opens in a JupyterLab
tab. It is also at `<session URL>/t3-code/` in a browser tab of its own.

T3 Code starts when it is first opened, not with the session. The first page
appears after about four seconds and shows "T3 Code is starting" until then.
A session that never opens the tile runs no T3 process.

New chats default to **Auto-accept edits** when the profile has no explicit
permission setting. This applies across providers. Managed Codex accounts
can reject **Full access** even after sign-in. If an existing chat fails to
start, choose **Auto-accept edits** in that chat and retry. Existing chats
and explicit permissions stay unchanged.

T3 Code drives the agents installed in the image. When `coding-agents` is
installed, T3 starts with bundled provider defaults for Codex
(`config.setupMode: "existing"`, reusing the CLI's login under `~/.codex`), Claude and
OpenCode (`enabled: true`), without overwriting any explicit user provider
configuration under `providerInstances`. Because T3 writes
`providers.opencode: {"enabled": false}` automatically for its own default-off
bookkeeping, that exact legacy entry is treated as inert on upgrade; to disable
OpenCode persistently, turn it off in T3 Code's **Settings → Providers** (which
records `providerInstances.opencode.enabled: false` and is always preserved).
Sign in to an agent in a terminal first, or in T3 Code's provider settings,
where each agent can also be turned on or off.

**T3 Connect** (using this session's T3 Code from the T3 desktop or mobile
app, through T3's relay) is the `t3-connect` component, also included in
`scidesktop`. It is off until the user sets it up; see
[t3-connect.md](t3-connect.md).

### Signing in to Claude

In **Settings → Providers → Claude**, choose **Sign in**, then **Open
browser**. Approve access in the new tab, copy the code it shows and paste
it into T3 Code. Keep the link and the code private. If the browser blocks
the popup, follow the steps under [Signing in to Gemini](#signing-in-to-gemini).

### Signing in to Gemini

When `antigravity-acp` is installed, Antigravity is on by default. In
**Settings → Providers → Antigravity**, choose Google sign-in and select
**Open browser**. Complete sign-in in the separate browser tab and follow
the prompt back in SciGent. Keep sign-in links and codes private. You can
also configure a Gemini API key. Refresh models after either method.

If the browser blocks the popup, allow popups for your JupyterLab site
or open SciGent directly in a new tab. In the JupyterLab URL, replace
`/lab` and everything after it with `/t3-code/`.
Cancel any pending sign-in and start a fresh one there.

Leave the binary path empty for automatic discovery of `agy`. Retired image binary paths
(such as `/opt/neurodesktop/t3-provider-bin/{codex,claude,opencode}` from
earlier Neurodesktop homes or `/opt/antigravity-acp/agy_acp_server.par`) are
migrated automatically on startup when absent on disk, preserving other
provider settings.

## What runs

| Process | Listens on | Reached at |
| --- | --- | --- |
| T3 Code server (`/opt/t3-code/app/t3`), from the first use of the tile | `127.0.0.1`, a port the proxy picks | `<session URL>/t3-code/` |
| the agents T3 Code or a terminal starts | nothing | |

Jupyter Server Proxy starts the server with `/opt/t3-code/lib/t3_code_serve.py`,
and an `atexit` hook (`t3_code_proxy.stop_server`) signals and waits up to 20 s
for that notebook server's own child `t3 serve` process to stop child provider
servers (such as `opencode serve`), remove its runtime file, and close its
SQLite database before the container exits. When stopping a container directly
with Docker, pass a stop timeout that covers Jupyter, T3, and other session
hooks (for example `docker stop --timeout=40`, above Docker's 10 s default).

## Isolation

T3 Code listens on loopback only. Jupyter Server Proxy is the only way to it,
and it checks the notebook server's login on every request, page, API call and
WebSocket alike. Behind JupyterHub that is the Hub's login for this user's
server.

T3 has its own sessions as well. The browser never holds one:

- When the server starts, `t3_code_serve.py` issues a T3 session for the proxy
  and stores its token in `~/.t3/jupyter-proxy-session.json`, readable by the
  user only. The session from the previous start is revoked.
- The proxy adds that token to each request after the notebook server has
  accepted it, and drops the notebook server's own cookies and token before
  forwarding. T3 sets no cookie; a `Set-Cookie` or cross-origin header from T3
  would be removed.
- T3 prints a pairing token when it starts. It goes nowhere: T3's standard
  output is discarded, so the token is not in the container log.
- A request that changes something (anything but `GET`, `HEAD` and
  `OPTIONS`) gets the token only when it names the session's own origin, or
  one the notebook server is configured to allow, as Jupyter requires of a
  WebSocket. Jupyter Server Proxy leaves that check to the proxied
  application, and T3 has none: without it, a page on another site could have
  the browser send its Hub cookie with a request that T3 then accepts. A
  client that sends the notebook server's token is not held to it.
- T3's client puts a short-lived ticket in its WebSocket URL, and the proxy
  logs the URLs it connects to. The ticket is replaced by `[redacted]` in
  the notebook server's log.

Do not expose T3's port through a Service or an ingress.

T3 Code's telemetry is off unless `T3CODE_TELEMETRY_ENABLED` is set.

## Persistence

Everything T3 Code keeps is in `~/.t3`: its database, settings, worktrees,
logs and secrets. The folder is created private to the user (mode `0700`).

- Deleting `~/.t3` resets T3 Code. The next start creates it again.
- Use one session per home at a time. Two T3 servers on the same `~/.t3`
  would share one database.
- T3 migrates its database when a newer version first opens it. An older T3
  may not open it again.

## Behind the session's URL

T3's web client has no base-path option: it addresses its server from the root
of the origin. `/opt/t3-code/lib/t3_code_proxy.py` adapts it on the way
through the proxy. It prefixes the page's own URLs, bases the client's router
at `<session URL>/t3-code`, and adds a small script
(`t3_code_adapter.js`) that sends the client's `fetch` and `WebSocket` calls
to the same place. Nothing in `/opt/t3-code/app` is modified.

JupyterLab's sandbox restrictions follow popups opened by the proxy iframe.
When T3's external link handler opens Google's or Claude's OAuth
authorization page, the adapter asks the same-origin notebook window
to open a blank tab. T3 clears the opener and follows a link in that tab
without sending a referrer. Other destinations keep the iframe's normal
popup restrictions.

The adapter matches specific code in the pinned T3 release. The component
test runs it over the installed client and fails the build if a required
bundle or anchor changes.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `T3_CODE_WORKDIR` | the home folder | The folder T3 Code starts in and offers for new projects |
| `T3CODE_HOME` | `~/.t3` | T3's data directory (T3's own variable) |
| `T3CODE_TELEMETRY_ENABLED` | `false` | T3's telemetry (T3's own variable) |
| `T3CODE_LOG_LEVEL` | `Warn` | What T3 writes to the notebook server's log (T3's own variable) |
| `JUPYTERHUB_SERVICE_PREFIX` | `/` | Set by JupyterHub. T3 Code is served below it |

No `cmd` or extra port is needed in a JupyterHub profile. Everything in the
[operator runbook](operator-runbook.md) applies as for scidesktop.

**Sizing.** On amd64, the four agents and T3 Code add about 1.7 GiB
uncompressed. An idle T3 Code server holds about 400 MB of
memory once opened, and each running agent adds its own.

## Extending them in a domain image

These components carry no community's defaults. An image that has some
supplies them through the same places, without changing a component:

| To set | Put |
| --- | --- |
| an agent's default settings (a provider, an MCP server, instructions) | the file at its home path under `/etc/scidesktop/home-defaults/`, for example `.codex/AGENTS.md`, `.claude/CLAUDE.md`, `.config/opencode/AGENTS.md`. An image's own Dockerfile may also replace one of the settings files this component ships: the image's layer wins. Another component may not (rule L1) |
| an OpenCode provider or MCP server, from a component | a JSON file of its own, and a start hook in `/usr/local/bin/before-notebook.d/` that sets `OPENCODE_CONFIG` to it. OpenCode merges that file with the user's `~/.config/opencode/opencode.json` |
| Defaults for the T3 Code server's environment | a JSON file of variable names and values in `/etc/scidesktop/t3-code/environment.d/`. A variable the deployment set is kept. `t3-connect` names T3's relay client there |
| T3 Code's default settings (provider instances, binary paths) | a JSON file in `/etc/scidesktop/t3-code/settings.d/`. The files are applied in name order to `~/.t3/userdata/settings.json` when T3 starts. Top-level keys fill gaps recursively without changing existing values. `providerInstances` uses instance-ID and driver-level precedence (first drop-in in name order wins per driver/ID; later fragments do not merge into existing instances), with three migration exceptions: retired bundled image binary paths (such as `/opt/neurodesktop/t3-provider-bin/{codex,claude,opencode}` and `/opt/antigravity-acp/agy_acp_server.par`) are updated in place when absent on disk, an earlier bundled Codex instance (`binaryPath` only) is upgraded in place to add `setupMode: "existing"`, and T3's default-off `providers.opencode: {"enabled": false}` bookkeeping (plus an exact legacy `providers.codex` `binaryPath`-only default) is treated as inert |
| environment for T3 Code and the agents it starts | `ENV` in the image's Dockerfile, or a start hook in `/usr/local/bin/before-notebook.d/` |

`T3CODE_*` variables set in the image reach T3, except where it listens
(`T3CODE_HOST`, `T3CODE_PORT`, `T3CODE_LAN`): the proxy decides that.

## What is left out

The components were ported from
[neurodesktop](https://github.com/neurodesk/neurodesktop). These parts of its
integration were not:

- **Tailscale.** T3 Connect and its relay client are the `t3-connect`
  component ([t3-connect.md](t3-connect.md)). neurodesktop's other way to
  reach T3 Code, through a tailnet, is not here.
- **Neurodesk's defaults** are not in these components. The `neurodesktop`
  image gets its instructions and model provider from the `neurodesk-agents`
  component, through the extension points above
  ([neurodesktop.md](neurodesktop.md#coding-agents)). The provider wrappers
  and the MCP server, which needs a personal token, were not ported.
- **The launcher extension.** The tile is a Jupyter Server Proxy launcher
  entry. Links in T3's chat do not open files in JupyterLab, and there is no
  retry dialog: if T3 exits, the next request starts it again.
- **Node.js on `PATH`.** The agents are self-contained binaries. The two
  Jupyter AI adapters, `codex-acp` and `claude-agent-acp`, are Node.js
  programs that share the Node.js interpreter from `code-server` ([jupyter-ai.md](jupyter-ai.md#the-adapters-for-codex-and-claude-code)).

## Updating

The agents and their ACP adapters are updated every day by
`.github/workflows/coding-agents.yml`. It runs
`.github/scripts/update-coding-agents` and opens one pull request, or
refreshes the open one:

| Tool | Version |
| --- | --- |
| Claude Code | the vendor's `stable` channel |
| claude-agent-acp | the newest release made for that Claude Code or an older one |
| codex-acp | the newest release |
| Codex | the newest release that codex-acp accepts |
| OpenCode, Antigravity | the newest release |

A person with write access chooses **Approve workflows to run** in the pull
request, because GitHub holds the checks of a pull request that a workflow
opened. When they pass, it can be merged. The job leaves a pull request alone
once it is approved or has a commit from somebody else. To decline a set of
versions, close the pull request and keep its branch: the job proposes nothing
until a newer version appears.

To update at another time, run the workflow by hand, or run the script (it
needs npm) and commit its changes.

Renovate proposes new versions of T3 Code. Every version is in
`docker-bake.hcl` with its checksums, and the build fails until all checksums
of that tool are updated:

| Tool | Where the checksums come from |
| --- | --- |
| Codex | the `sha256` digests of `codex-{x86_64,aarch64}-unknown-linux-musl.tar.gz` and `codex-code-mode-host-{x86_64,aarch64}-unknown-linux-musl.tar.gz` on the GitHub release `rust-v<version>` |
| Claude Code | `platforms.linux-{x64,arm64}.checksum` in `https://downloads.claude.ai/claude-code-releases/<version>/manifest.json` |
| OpenCode | `sha256sum` of `https://registry.npmjs.org/@opencode/cli-linux-{x64,arm64}/-/cli-linux-{x64,arm64}-<version>.tgz` |
| Antigravity | Google's [amd64](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_amd64.json) and [arm64](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json) manifests. Verify each archive's SHA-512, record its SHA-256 and pin the version with its build ID from the URL. |
| T3 Code | the `sha256` digests of `t3-<version>-linux-{x64,arm64}.tar.gz` on the GitHub release `v<version>` |

Check an image with:

```sh
docker buildx bake scidesktop coding-agents-test acp-adapters-test antigravity-acp-test t3-code-test t3-connect-test
./test/image-smoke.sh scidesktop
```

A T3 Code update whose web client moved an anchor fails `t3-code-test` with
the anchor's name. Find the new spelling in the bundle under
`/opt/t3-code/app/client/assets` and update the anchor in `t3_code_proxy.py`.
The T3 component also runs an offline Codex turn against a loopback Responses
fixture with managed account restrictions. The turn includes a tool call. It
checks both new and legacy provider settings and verifies that Claude and Antigravity offer sign-in.

## Licences

The images redistribute these binaries unmodified. Each comes with its licence
or notice in the image.

| Tool | Licence | In the image |
| --- | --- | --- |
| Codex | Apache-2.0 | `/opt/coding-agents/licenses/codex-LICENSE`, `codex-NOTICE` |
| OpenCode | MIT | `/opt/coding-agents/licenses/opencode-LICENSE` |
| Claude Code | proprietary: "© Anthropic PBC. All rights reserved. Use is subject to Anthropic's Commercial Terms of Service" | `/opt/coding-agents/licenses/claude-code-LICENSE.md` |
| T3 Code | MIT; its bundled packages are listed with their licences | `/opt/t3-code/app/LICENSE`, `/opt/t3-code/app/client/third-party-licenses.json` |
| the tile's icon | MIT (original SciGet / scidesktop artwork, repository [LICENSE](../LICENSE)) | `/opt/t3-code/lib/scigent.svg` |

Claude Code is not open source and its terms grant no redistribution right in
so many words. The image carries Anthropic's own release binary, unmodified
and with its notice. To build without it, remove its stage from
`components/coding-agents/Dockerfile`.
