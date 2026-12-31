#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user, with
# nothing from the base image but the OS.
set -euo pipefail
HOME="$(mktemp -d)"
export HOME
socket="${HOME}/code-server.sock"
# code-server is waited for before its home is removed: it writes there until
# it has exited, and under `set -e` a failed removal would fail the test.
trap 'kill "${pid:-}" 2>/dev/null || true; wait "${pid:-}" 2>/dev/null || true; rm -rf "${HOME}" || true' EXIT
cd "${HOME}"

# The command a terminal finds is the component's, and the manifest names the
# version that answers.
[ "$(readlink -f "$(command -v code-server)")" = /opt/code-server/bin/code-server ]
manifest=/opt/scidesktop/manifest.d/code-server.json
version="$(sed -n 's/.*"code-server": "\([^"]*\)".*/\1/p' "${manifest}")"
code-server --version | grep -F "${version}"

# VS Code's bundled tar is a fixed release, and code-server's own Node extracts
# an archive with it the way VS Code calls it.
mkdir "${HOME}/tar-in" "${HOME}/tar-out"
echo ok > "${HOME}/tar-in/file"
tar -czf "${HOME}/test.tgz" -C "${HOME}/tar-in" file
cat > "${HOME}/tar-test.mjs" <<'EOF'
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
const require = createRequire("/opt/code-server/lib/vscode/out/server-main.js");
const [major, minor, patch] = require("tar/package.json").version.split(".").map(Number);
if (major < 8 || (major === 8 && minor === 0 && patch < 2)) throw new Error(`tar ${major}.${minor}.${patch}`);
const tar = await import(pathToFileURL(require.resolve("tar")));
await tar.x({ file: process.argv[2], cwd: process.argv[3] });
EOF
/opt/code-server/lib/node "${HOME}/tar-test.mjs" "${HOME}/test.tgz" "${HOME}/tar-out"
[ "$(cat "${HOME}/tar-out/file")" = ok ]

# Both bundled ws copies (code-server and VS Code) are at the patched release
# (>= 8.23.4), no stale ws copy exists under /opt/code-server, and each copy
# serves a loopback WebSocket ping and message exchange under code-server's Node.
mapfile -t ws_pkgs < <(find /opt/code-server -path '*/ws/package.json' | sort)
[ "${#ws_pkgs[@]}" -eq 2 ]
[ "${ws_pkgs[0]}" = /opt/code-server/lib/vscode/node_modules/ws/package.json ]
[ "${ws_pkgs[1]}" = /opt/code-server/node_modules/ws/package.json ]
cat > "${HOME}/ws-test.mjs" <<'EOF'
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const expected = process.env.NODE_WS_VERSION;
const require = createRequire(import.meta.url);
const dirs = [
  "/opt/code-server/node_modules/ws",
  "/opt/code-server/lib/vscode/node_modules/ws",
];

function meetsMinVersion(version, min) {
  const parts = version.split(".").map(Number);
  for (let i = 0; i < 3; i += 1) {
    if (parts[i] !== min[i]) return parts[i] > min[i];
  }
  return true;
}

for (const dir of dirs) {
  const pkg = require(`${dir}/package.json`);
  assert.equal(pkg.name, "ws");
  assert.equal(pkg.version, expected, `${dir}: got ${pkg.version}, want ${expected}`);
  assert.ok(meetsMinVersion(pkg.version, [8, 23, 4]), `${dir}: ${pkg.version} < 8.23.4`);

  const wsMod = require(dir);
  const WebSocket = wsMod.WebSocket || wsMod;
  const { WebSocketServer } = wsMod;

  await new Promise((resolve, reject) => {
    const wss = new WebSocketServer({ host: "127.0.0.1", port: 0 });
    let settled = false;
    const finish = (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      wss.close(() => (err ? reject(err) : resolve()));
    };
    const timer = setTimeout(() => {
      finish(new Error(`ws smoke test timed out for ${dir}`));
    }, 10000);

    wss.on("error", finish);
    wss.on("connection", (serverWs) => {
      serverWs.on("message", (data) => serverWs.send(`echo:${data.toString()}`));
    });
    wss.on("listening", () => {
      const { port } = wss.address();
      const client = new WebSocket(`ws://127.0.0.1:${port}`);
      let gotPong = false;
      let gotMessage = false;

      client.on("error", finish);
      client.on("open", () => {
        client.ping("probe");
        client.send("hello");
      });
      client.on("pong", (data) => {
        try {
          assert.equal(data.toString(), "probe");
          gotPong = true;
          if (gotPong && gotMessage) client.close();
        } catch (err) {
          client.terminate();
          finish(err);
        }
      });
      client.on("message", (data) => {
        try {
          assert.equal(data.toString(), "echo:hello");
          gotMessage = true;
          if (gotPong && gotMessage) client.close();
        } catch (err) {
          client.terminate();
          finish(err);
        }
      });
      client.on("close", () => {
        if (!gotPong || !gotMessage) {
          finish(new Error(`closed early for ${dir}: pong=${gotPong} msg=${gotMessage}`));
          return;
        }
        finish();
      });
    });
  });
}
EOF
NODE_WS_VERSION="${NODE_WS_VERSION:?}" /opt/code-server/lib/node "${HOME}/ws-test.mjs"

# It serves the editor on a Unix socket only the user can open, as the tile
# starts it, on this OS and without a network.
code-server --auth none --disable-telemetry --disable-update-check \
    --disable-getting-started-override \
    --builtin-extensions-dir /usr/local/share/code-server/extensions \
    --socket "${socket}" --socket-mode 0600 "${HOME}" >"${HOME}/log" 2>&1 &
pid=$!
ready=0
deadline=$((SECONDS + 180))
while [ "${SECONDS}" -lt "${deadline}" ]; do
    if ! kill -0 "${pid}" 2>/dev/null; then
        echo "code-server exited before becoming ready" >&2
        break
    fi
    if [ "$(curl -s --max-time 5 -o /dev/null -w '%{http_code}' --unix-socket "${socket}" http://localhost/healthz || true)" = 200 ]; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    echo "code-server did not become ready within 180s" >&2
    tail -n 60 "${HOME}/log" >&2 || true
    exit 1
fi
[ "$(stat -c %a "${socket}")" = 600 ]
# Each answer is saved before it is searched: grep -q stops reading at the
# first match, and curl then fails on a page it could not finish writing.
curl -fsS --unix-socket "${socket}" -o "${HOME}/healthz" http://localhost/healthz
grep -q '"status"' "${HOME}/healthz"
curl -fsSL --unix-socket "${socket}" -o "${HOME}/page" "http://localhost/?folder=${HOME}"
grep -q 'vscode-workbench-web-configuration' "${HOME}/page" || { cat "${HOME}/log" >&2; exit 1; }
grep -q 'isEnabledCoderGettingStarted&quot;:false' "${HOME}/page" || { cat "${HOME}/log" >&2; exit 1; }
grep -q 'enableWorkspaceTrust&quot;:true' "${HOME}/page" || { cat "${HOME}/log" >&2; exit 1; }

# The system extensions folder holds every extension of the release, and is
# the one the tile starts code-server with.
[ "$(ls /usr/local/share/code-server/extensions | sort)" = "$(ls /opt/code-server/lib/vscode/extensions | sort)" ]
test -s /usr/local/share/code-server/extensions/git/package.json
grep -q '"--builtin-extensions-dir", "/usr/local/share/code-server/extensions"' \
    /etc/scidesktop/jupyter_server_config.d/code-server.py
grep -q '"--disable-getting-started-override"' \
    /etc/scidesktop/jupyter_server_config.d/code-server.py
! grep -q -- '--disable-workspace-trust' \
    /etc/scidesktop/jupyter_server_config.d/code-server.py
test -x /opt/scidesktop/code_server_ready.py
test -x /usr/local/bin/before-notebook.d/26-code-server
grep -q '"/opt/scidesktop/code_server_ready.py"' \
    /etc/scidesktop/jupyter_server_config.d/code-server.py

# Default workbench settings keep Workspace Trust intact, suppress unauthenticated
# Copilot/Agent Host startup against pruned SDK prebuilds, and hide only
# internal container dotfiles.
/opt/code-server/lib/node -e '
const assert = require("node:assert/strict");
const fs = require("node:fs");
const settings = JSON.parse(
  fs.readFileSync("/etc/scidesktop/home-defaults/.local/share/code-server/User/settings.json", "utf8")
);
assert.equal(settings["chat.disableAIFeatures"], true);
assert.equal(settings["chat.defaultToCopilotHarness"], false);
assert.equal(settings["chat.editor.preferCopilotHarness"], false);
assert.equal(settings["workbench.startupEditor"], "none");
assert.equal(settings["workbench.secondarySideBar.defaultVisibility"], "hidden");
assert.equal(settings["workbench.welcomePage.walkthroughs.openOnInstall"], false);
assert.equal(settings["workbench.welcomePage.experimentalOnboarding"], false);
assert.notEqual(settings["security.workspace.trust.enabled"], false);
assert.equal(
  Object.keys(settings).some((k) => k.startsWith("security.workspace.trust")),
  false,
  "default settings must not override security.workspace.trust.*"
);
assert.equal(
  JSON.stringify(settings).includes("/home/jovyan"),
  false,
  "default settings must not globally trust /home/jovyan"
);
const excl = settings["files.exclude"] || {};
for (const hidden of ["**/.ipynb_checkpoints", "**/.cache", "**/.local", "**/.vscode-oss-shared"]) {
  assert.equal(excl[hidden], true, "expected " + hidden + " excluded");
}
for (const kept of [".gitignore", ".env", ".bashrc", ".profile", ".config", ".ssh"]) {
  assert.equal(
    Object.keys(excl).some((p) => p.includes(kept)),
    false,
    "must not hide " + kept
  );
}
'

# The tile's icon and the notices redistribution needs come with the release.
test -s /opt/code-server/src/browser/media/favicon.svg
test -s /opt/code-server/LICENSE
test -s /opt/code-server/ThirdPartyNotices.txt

# Unused bundled Copilot SDK native prebuilds must stay pruned.
! ls -d /opt/code-server/lib/vscode/node_modules/@*/copilot-sdk-linux-* >/dev/null 2>&1

# Nothing root-owned is writable by group or others, and the user can read it all.
if find /opt/code-server /usr/local/share/code-server /opt/scidesktop/code_server_ready.py /usr/local/bin/before-notebook.d/26-code-server /etc/scidesktop/home-defaults/.local/share/code-server/User/settings.json ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
