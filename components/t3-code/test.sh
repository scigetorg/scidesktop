#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user, with
# the Jupyter environment mounted at /opt/conda.
set -euo pipefail
python=/opt/conda/bin/python
lib=/opt/t3-code/lib
work="$(mktemp -d)"
server=""
taker=""
trap 'kill ${server} ${taker} 2>/dev/null || true; rm -rf "${work}"' EXIT

# The server is the pinned build, links against this OS, and is the `t3` a
# terminal finds.
version="$(sed -n 's/.*"t3-code": "\([^"]*\)".*/\1/p' /opt/scidesktop/manifest.d/t3-code.json)"
[ "$(readlink -f "$(command -v t3)")" = /opt/t3-code/app/t3 ]
[ "$(t3 --version)" = "t3 v${version}" ]
if ldd /opt/t3-code/app/t3 | grep "not found"; then exit 1; fi

# The headless Chrome that T3 downloads for its browser tools takes these
# libraries from the OS. T3 cannot install them: a session has no root. The
# linker cache lists the OS's own, not the copies in /opt/conda/lib.
os_libraries="$(ldconfig -p)"
missing=""
for library in \
  libasound.so.2 libatk-1.0.so.0 libatk-bridge-2.0.so.0 libatspi.so.0 libdbus-1.so.3 \
  libexpat.so.1 libgbm.so.1 libgio-2.0.so.0 libnspr4.so libnss3.so libnssutil3.so \
  libudev.so.1 libX11.so.6 libxcb.so.1 libXcomposite.so.1 libXdamage.so.1 libXext.so.6 \
  libXfixes.so.3 libxkbcommon.so.0 libXrandr.so.2; do
  grep -qF "	${library} (" <<<"${os_libraries}" || missing+=" ${library}"
done
if [ -n "${missing}" ]; then echo "T3's browser cannot start without:${missing}" >&2; exit 1; fi

# The base-path adapter still fits this client: every anchor it rewrites is
# in its bundle exactly once (rewrite_client raises otherwise), and nothing
# the page loads is left at the root of the origin.
PYTHONPATH="${lib}" "${python}" - <<'PYTHON'
import json, mimetypes, pathlib, re
import t3_code_proxy as proxy

prefix = "/user/someone/t3-code/"
client = pathlib.Path("/opt/t3-code/app/client")
assert "MIT License" in (client.parent / "LICENSE").read_text()
notices = json.loads((client / "third-party-licenses.json").read_text())["entries"]
assert notices and all(n["name"] and n["license"] and n["noticeText"] for n in notices), "incomplete client notices"
adapted = {}
for file in sorted(client.rglob("*")):
    if file.is_file():
        path = "/" + file.relative_to(client).as_posix()
        body = file.read_bytes()
        content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if proxy.rewrite_client(body, content_type, path, prefix) != body:
            adapted[path] = True
names = " ".join(adapted)
for bundle in ("main", "preload-helper", "ownerWindow"):
    assert re.search(rf"/assets/{bundle}-[\w-]+\.js", names), f"{bundle} bundle was not adapted: {names}"
shell = proxy.rewrite_client((client / "index.html").read_bytes(), "text/html; charset=utf-8", "/", prefix).decode()
local = re.findall(r'(?:src|href)="(/(?!/)[^"]*)"', shell)
assert local and all(url.startswith(prefix) for url in local), f"the page still loads from the root of the origin: {local}"
assert f"const prefix = \"{prefix}\"" in shell and 'crossorigin="use-credentials"' in shell
assert "<title>scigent.ai</title>" in shell and "T3 Code (Beta)" not in shell
assert f'<link rel="icon" type="image/svg+xml" href="{prefix}scigent.svg" />' in shell
assert "favicon.ico" not in shell and "apple-touch-icon" not in shell
assert f'<img id="boot-shell-logo" src="{prefix}scigent.svg" alt="scigent.ai" />' in shell
assert 'aria-label="scigent.ai splash screen"' in shell
assert "window.__t3CodeFormatTitle" in shell
# The web manifest is rewritten to match the scigent.ai identity and base path.
manifest = json.loads(proxy.rewrite_client(
    (client / "manifest.webmanifest").read_bytes(),
    "application/manifest+json",
    "/manifest.webmanifest",
    prefix,
).decode())
assert manifest["name"] == "scigent.ai" and manifest["short_name"] == "scigent.ai", manifest
assert manifest["id"] == prefix and manifest["start_url"] == prefix and manifest["scope"] == prefix, manifest
assert manifest["icons"] == [{
    "src": f"{prefix}scigent.svg",
    "sizes": "any",
    "type": "image/svg+xml",
    "purpose": "any",
}], manifest
# The sidebar-footer injection in t3_code_adapter.js depends on T3's footer slot
# and menu-button styling; fail at build time if a T3 update renames them.
client_js = b"".join(f.read_bytes() for f in sorted((client / "assets").glob("*.js")))
for anchor in (b"sidebar-footer", b"peer/menu-button"):
    assert anchor in client_js, f"T3 client bundle no longer contains {anchor.decode()!r}"
preview = b"<html><head></head><body>a file the user previews</body></html>"
assert proxy.rewrite_client(preview, "text/html", "/api/files/x.html", prefix) is preview
assert proxy.rewrite_client(preview, "text/html", "/x.html", prefix) is preview
# The iframe exception is restricted to the T3 application shell and the
# release's exact framing headers. Even a preview that resembles it is private.
from types import SimpleNamespace
from tornado.httputil import HTTPHeaders
proxy._prefix = lambda: prefix
shell_body = (client / "index.html").read_bytes()
deny = "frame-ancestors 'none'"
for path, payload, policy, allowed in (
    ("/", shell_body, deny, True),
    ("/api/files/x.html", shell_body, deny, False),
    ("/", preview, deny, False),
    ("/", shell_body, deny + "; default-src 'self'", False),
):
    response = SimpleNamespace(code=200, body=payload, headers=HTTPHeaders({
        "Content-Type": "text/html", "Content-Security-Policy": policy, "X-Frame-Options": "DENY",
    }))
    proxy.rewrite_response(response, path)
    assert response.headers.get_list("Content-Security-Policy") == ["frame-ancestors 'self'" if allowed else policy]
    assert response.headers.get_list("X-Frame-Options") == ["SAMEORIGIN" if allowed else "DENY"]

# The 503 starting page is served inside the JupyterLab iframe on cold start, so
# it must override T3's frame-ancestors 'none' while keeping API 503s untouched.
starting_csp = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
allowed_starting_csp = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'self'"
expected_starting = proxy.starting_page(prefix)
assert b"<title>scigent.ai</title>" in expected_starting
assert b"/user/someone/server-proxy/icon/t3-code" in expected_starting
assert b"T3 Code is starting." in expected_starting
for path, extra_headers, is_page in (
    ("/", {}, True),
    ("/settings", {"X-Frame-Options": "DENY"}, True),
    ("/api/auth/session", {"X-Frame-Options": "DENY"}, False),
):
    headers = HTTPHeaders({"content-security-policy": starting_csp, **extra_headers})
    response = SimpleNamespace(code=503, body=b"starting", headers=headers)
    proxy.rewrite_response(response, path)
    if is_page:
        assert response.body == expected_starting
        assert response.headers.get_list("Content-Security-Policy") == [allowed_starting_csp]
        assert response.headers.get_list("X-Frame-Options") == ["SAMEORIGIN"]
    else:
        assert response.body == b"starting"
        assert response.headers.get_list("Content-Security-Policy") == [starting_csp]
        assert response.headers.get_list("X-Frame-Options") == ["DENY"]

# The proxy serves scigent.svg under its own prefix with strict SVG headers on
# GET/HEAD (even if upstream answered 404 or 503), and leaves POST untouched.
icon_bytes = proxy.ICON.read_bytes()
for code in (200, 404, 503):
    resp = SimpleNamespace(code=code, reason="Not Found", body=b"upstream", headers=HTTPHeaders({
        "Content-Type": "text/html",
        "Access-Control-Allow-Origin": "*",
        "Set-Cookie": "t3_sid=leak",
        "ETag": '"old"',
    }))
    proxy.rewrite_response(resp, "/scigent.svg", SimpleNamespace(method="GET"))
    assert resp.code == 200 and resp.body == icon_bytes
    assert resp.headers.get("Content-Type") == "image/svg+xml; charset=utf-8"
    assert resp.headers.get("Content-Security-Policy") == "default-src 'none'; sandbox"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert "Access-Control-Allow-Origin" not in resp.headers and "Set-Cookie" not in resp.headers
    assert "ETag" not in resp.headers
head_resp = SimpleNamespace(code=404, reason="Not Found", body=b"", headers=HTTPHeaders())
proxy.rewrite_response(head_resp, "/scigent.svg", SimpleNamespace(method="HEAD"))
assert head_resp.code == 200 and head_resp.body == b""
post_resp = SimpleNamespace(code=405, reason="Method Not Allowed", body=b"no", headers=HTTPHeaders())
proxy.rewrite_response(post_resp, "/scigent.svg", SimpleNamespace(method="POST"))
assert post_resp.code == 405 and post_resp.body == b"no"
print(f"adapter fits the client: {len(adapted)} files adapted")
PYTHON

# The origin guard judges the request Jupyter Server is serving (its call
# context), whatever else is on the call stack, and without one the proxy's
# credential is not handed out.
mkdir -p "${work}/guard-home/.t3"
echo '{"token": "guard-test"}' > "${work}/guard-home/.t3/jupyter-proxy-session.json"
HOME="${work}/guard-home" PYTHONPATH="${lib}" "${python}" - <<'PYTHON'
import contextvars
import time
from types import SimpleNamespace

from jupyter_server.base.call_context import CallContext
from tornado.web import HTTPError, RequestHandler
import t3_code_proxy as proxy


class Handler(RequestHandler):
    def __init__(self, method, origin):
        self.request = SimpleNamespace(method=method, headers={"Origin": origin} if origin else {})
        self.token_authenticated = False
        self.port, self.state = 0, {"proc": SimpleNamespace(pid=None)}  # nothing listens there

    def check_origin(self):
        return self.request.headers["Origin"] == "https://session.example.org"

    def ask(self, serving):
        """Asks for the proxy's headers as this handler, while Jupyter Server serves `serving`."""
        def call():
            if serving is not None:
                CallContext.set(CallContext.JUPYTER_HANDLER, serving)
            return proxy.request_headers()
        return contextvars.Context().run(call)


own = Handler("POST", "https://session.example.org")
foreign = Handler("POST", "https://elsewhere.example.org")
own_headers = own.ask(own)
assert own_headers["Authorization"] == "Bearer guard-test"
assert own_headers["Cookie"] == "" and own_headers["X-XSRFToken"] == ""
for asking, serving, expected in ((own, foreign, HTTPError), (own, None, RuntimeError)):
    try:
        headers = asking.ask(serving)
    except expected:
        continue
    raise AssertionError(f"the proxy's credential was handed out: {headers}")

# A request that came in before T3 moved still goes to the port T3 has left.
proxy._moved = time.time() - 5
for age, refused in ((1, False), (10, True)):
    own.request.request_time = lambda: age
    own.request.headers["Upgrade"] = "websocket"
    try:
        own.ask(own)
        assert not refused, "a request was sent to the port T3 has left"
    except HTTPError as error:
        assert refused and error.status_code == 503, error
print("the origin guard follows the request being served")
PYTHON

# Only a listener that answers in T3's place counts as another process: T3 is
# not stopped for one on another address, or when /proc does not tell.
PYTHONPATH="${lib}" "${python}" - <<'PYTHON'
import asyncio, errno, os, socket, subprocess, sys, tempfile
import t3_code_proxy as proxy
from simpervisor import SupervisedProcess


def listen(address, port):
    listener = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((address, port))
    listener.listen()
    return listener


reservation = proxy.reserve_port()
port, me = reservation[0].getsockname()[1], os.getpid()
other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
assert proxy.port_owner(port, me) == "nobody"
elsewhere = listen("127.0.0.2", port)
assert proxy.port_owner(port, other.pid) == "nobody", "a listener on another address counts"
if len(reservation) == 2:
    for address in ("::1", "::"):
        try:
            listen(address, port)
        except OSError as error:
            assert error.errno == errno.EADDRINUSE, error
        else:
            raise AssertionError(f"{address} is free to take on T3's port")
with listen("127.0.0.1", port):
    assert proxy.port_owner(port, me) == "own"
    assert proxy.port_owner(port, other.pid) == "other"
    scandir = os.scandir
    os.scandir = lambda path: (_ for _ in ()).throw(PermissionError(path))
    assert proxy.port_owner(port, me) == "unknown"
    os.scandir = scandir
elsewhere.close()
with listen("0.0.0.0", port):
    assert proxy.port_owner(port, other.pid) == "other", "a wildcard listener is missed"
other.communicate(b"\n")
print("T3's port has one owner")


# A move ends and leaves no T3 behind: neither one that simpervisor is about to
# restart when it fails during the move, nor one that failed for good.
async def move(command, about_to_restart):
    process = SupervisedProcess("test", *command)
    await process.start()
    if about_to_restart:
        os.kill(process.pid, 9)
        await process.proc.wait()  # from before simpervisor's watcher waits, so back before it
    else:
        await asyncio.sleep(0.5)
    port = proxy._reservation[0].getsockname()[1]
    state = {"port": port, "proc": process}
    await proxy._move_server(state, process, seconds=-1)
    assert "proc" not in state and state["port"] == proxy._reservation[0].getsockname()[1] != port, state
    await asyncio.sleep(0.5)
    assert process.returncode is not None and not process.running, f"{command} was restarted after the move"


# A launch that fails during the move is the last one: another could be stopped
# while a command of its own writes T3's state.
async def move_no_restart():
    with tempfile.TemporaryDirectory() as tmp:
        launches, fail = os.path.join(tmp, "launches"), os.path.join(tmp, "fail")
        script = ('echo >> "$1"; [ "$(wc -l < "$1")" = 1 ] || exec sleep 60; '
                  'until [ -e "$2" ]; do sleep 0.02; done; exit 1')
        process = SupervisedProcess("test", "sh", "-c", script, "_", launches, fail)
        await process.start()
        while not os.path.exists(launches) or not os.path.getsize(launches):
            await asyncio.sleep(0.02)
        port = proxy._reservation[0].getsockname()[1]
        state = {"port": port, "proc": process}
        moving = asyncio.create_task(proxy._move_server(state, process, seconds=5))
        await asyncio.sleep(0.05)
        open(fail, "w").close()
        await moving
        assert "proc" not in state and state["port"] != port, state
        assert os.path.getsize(launches) == 1, "T3 was started again during the move"
        assert process.returncode == 1 and not process.running, process.returncode


# The move also ends when simpervisor could not start the program again.
async def move_unspawnable():
    with tempfile.TemporaryDirectory() as tmp:
        program = os.path.join(tmp, "sh")
        os.symlink("/bin/sh", program)
        process = SupervisedProcess("test", program, "-c", 'rm "$1"; exit 1', "_", program)
        await process.start()
        while not process._restart_process_future.done():
            await asyncio.sleep(0.02)
        assert isinstance(process._restart_process_future.exception(), FileNotFoundError)
        port = proxy._reservation[0].getsockname()[1]
        state = {"port": port, "proc": process}
        await proxy._move_server(state, process, seconds=1)
        assert "proc" not in state and state["port"] != port, state


async def moves():
    for command, about_to_restart in ((["sleep", "60"], True), (["sleep", "60"], False), (["true"], False)):
        await asyncio.wait_for(move(command, about_to_restart), 10)
    await asyncio.wait_for(move_no_restart(), 10)
    await asyncio.wait_for(move_unspawnable(), 10)


proxy._reservation = reservation
asyncio.run(moves())
print("a move leaves no T3 behind")
PYTHON

# Settings defaults fill gaps and never replace what the user set.
mkdir -p "${work}/defaults" "${work}/t3/userdata"
echo '{"a": 1, "nested": {"x": 1, "y": 2}}' > "${work}/defaults/10.json"
echo '{"a": 5, "nested": {"x": 7}, "mine": true}' > "${work}/t3/userdata/settings.json"
PYTHONPATH="${lib}" "${python}" - "${work}" <<'PYTHON'
import json, pathlib, sys
import t3_code_serve as serve

work = pathlib.Path(sys.argv[1])
serve.apply_settings_defaults(work / "t3", work / "defaults")
settings = json.loads((work / "t3/userdata/settings.json").read_text())
assert settings == {"a": 5, "nested": {"x": 7, "y": 2}, "mine": True}, settings

# Driver-aware providerInstances seeding: seeds fresh homes, migrates bundled
# Codex defaults in place to add setupMode: "existing", ignores T3's inert
# default-off bookkeeping, and preserves every user-owned configuration.
provider_defaults = work / "provider-defaults"
provider_defaults.mkdir()
(provider_defaults / "10-base.json").write_text(json.dumps({"enableProviderUpdateChecks": False}))
(provider_defaults / "20-agents.json").write_text(json.dumps({
    "providerInstances": {
        "codex": {
            "driver": "codex",
            "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
        },
        "opencode": {
            "driver": "opencode",
            "enabled": True,
            "config": {"binaryPath": "/opt/coding-agents/bin/opencode"},
        },
    }
}))

# 1. Fresh profile gets both seeds and is idempotent on repeat runs.
fresh = work / "fresh"
serve.apply_settings_defaults(fresh, provider_defaults)
fresh_file = fresh / "userdata/settings.json"
expected_fresh = {
    "enableProviderUpdateChecks": False,
    "providerInstances": {
        "codex": {
            "driver": "codex",
            "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
        },
        "opencode": {
            "driver": "opencode",
            "enabled": True,
            "config": {"binaryPath": "/opt/coding-agents/bin/opencode"},
        },
    },
}
assert json.loads(fresh_file.read_text()) == expected_fresh
mtime = fresh_file.stat().st_mtime_ns
serve.apply_settings_defaults(fresh, provider_defaults)
assert fresh_file.stat().st_mtime_ns == mtime

# 2. Earlier bundled Codex instance (with or without enabled: true) migrates in place.
for idx, extra in enumerate(({}, {"enabled": True})):
    mig = work / f"migrate-{idx}"
    (mig / "userdata").mkdir(parents=True)
    second = {"driver": "codex", "config": {"binaryPath": "/custom/codex"}}
    (mig / "userdata/settings.json").write_text(json.dumps({
        "providerInstances": {
            "codex": {"driver": "codex", "config": {"binaryPath": "/opt/coding-agents/bin/codex"}, **extra},
            "work": second,
        }
    }))
    serve.apply_settings_defaults(mig, provider_defaults)
    instances = json.loads((mig / "userdata/settings.json").read_text())["providerInstances"]
    assert instances["codex"] == {
        "driver": "codex",
        "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
        **extra,
    }, instances
    assert instances["work"] == second

# 3. Explicit setupMode, custom paths, disabled instances, and custom ids stay untouched.
for idx, (inst_id, envelope, extra_cfg) in enumerate((
    ("codex", {}, {"setupMode": "managed"}),
    ("codex", {}, {"homePath": "/custom/home"}),
    ("codex", {}, {"binaryPath": "/custom/codex"}),
    ("codex", {"enabled": False}, {}),
    ("work", {}, {}),
)):
    keep = work / f"keep-{idx}"
    (keep / "userdata").mkdir(parents=True)
    original = {
        "driver": "codex",
        "config": {"binaryPath": "/opt/coding-agents/bin/codex", **extra_cfg},
        **envelope,
    }
    (keep / "userdata/settings.json").write_text(json.dumps({"providerInstances": {inst_id: original}}))
    serve.apply_settings_defaults(keep, provider_defaults)
    instances = json.loads((keep / "userdata/settings.json").read_text())["providerInstances"]
    codex_instances = {k: v for k, v in instances.items() if v.get("driver") == "codex"}
    assert codex_instances == {inst_id: original}, codex_instances

# 4. Inert T3 bookkeeping (providers.opencode: {"enabled": false}) and legacy codex default allow seeding;
#    real user providers.<driver> entries block seeding.
inert = work / "inert"
(inert / "userdata").mkdir(parents=True)
(inert / "userdata/settings.json").write_text(json.dumps({
    "providers": {
        "opencode": {"enabled": False},
        "codex": {"binaryPath": "/opt/coding-agents/bin/codex"},
    }
}))
serve.apply_settings_defaults(inert, provider_defaults)
assert set(json.loads((inert / "userdata/settings.json").read_text())["providerInstances"]) == {"codex", "opencode"}

user_legacy = work / "user-legacy"
(user_legacy / "userdata").mkdir(parents=True)
(user_legacy / "userdata/settings.json").write_text(json.dumps({
    "providers": {
        "opencode": {"binaryPath": "/custom/opencode"},
        "codex": {"binaryPath": "/custom/codex"},
    }
}))
serve.apply_settings_defaults(user_legacy, provider_defaults)
assert "providerInstances" not in json.loads((user_legacy / "userdata/settings.json").read_text())

# 5. Malformed providerInstances still applies top-level defaults.
malformed = work / "malformed"
(malformed / "userdata").mkdir(parents=True)
(malformed / "userdata/settings.json").write_text(json.dumps({"providerInstances": []}))
serve.apply_settings_defaults(malformed, provider_defaults)
assert json.loads((malformed / "userdata/settings.json").read_text()) == {
    "providerInstances": [],
    "enableProviderUpdateChecks": False,
}

# 6. Retired Neurodesktop and old Antigravity image paths migrate in place while
#    preserving user flags, extra fields, custom paths, and existing files.
retired_defaults = work / "retired-defaults"
retired_defaults.mkdir()
(retired_defaults / "20-agents.json").write_text(json.dumps({
    "providerInstances": {
        "codex": {
            "driver": "codex",
            "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
        },
        "opencode": {
            "driver": "opencode",
            "enabled": True,
            "config": {"binaryPath": "/opt/coding-agents/bin/opencode"},
        },
        "claudeAgent": {
            "driver": "claudeAgent",
            "config": {"binaryPath": "/opt/coding-agents/bin/claude"},
        },
    }
}))
(retired_defaults / "30-antigravity.json").write_text(json.dumps({
    "providerInstances": {
        "antigravity": {"driver": "antigravity", "enabled": True, "config": {}},
    }
}))

neuro = work / "neurodesktop-home"
(neuro / "userdata").mkdir(parents=True)
neuro_file = neuro / "userdata/settings.json"
neuro_file.write_text(json.dumps({
    "providerInstances": {
        "codex": {
            "driver": "codex",
            "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/codex"},
        },
        "work": {
            "driver": "codex",
            "config": {
                "binaryPath": "/opt/neurodesktop/t3-provider-bin/codex",
                "homePath": "/custom/home",
            },
        },
        "claudeAgent": {
            "driver": "claudeAgent",
            "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/claude"},
        },
        "customClaude": {
            "driver": "claudeAgent",
            "config": {"binaryPath": "/custom/claude"},
        },
        "opencode": {
            "driver": "opencode",
            "enabled": False,
            "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/opencode"},
        },
        "antigravity": {
            "driver": "antigravity",
            "enabled": True,
            "config": {"binaryPath": "/opt/antigravity-acp/agy_acp_server.par"},
        },
    }
}))
serve.apply_settings_defaults(neuro, retired_defaults)
neuro_instances = json.loads(neuro_file.read_text())["providerInstances"]
assert neuro_instances == {
    "codex": {
        "driver": "codex",
        "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
    },
    "work": {
        "driver": "codex",
        "config": {"binaryPath": "/opt/coding-agents/bin/codex", "homePath": "/custom/home"},
    },
    "claudeAgent": {
        "driver": "claudeAgent",
        "config": {"binaryPath": "/opt/coding-agents/bin/claude"},
    },
    "customClaude": {
        "driver": "claudeAgent",
        "config": {"binaryPath": "/custom/claude"},
    },
    "opencode": {
        "driver": "opencode",
        "enabled": False,
        "config": {"binaryPath": "/opt/coding-agents/bin/opencode"},
    },
    "antigravity": {
        "driver": "antigravity",
        "enabled": True,
        "config": {},
    },
}, neuro_instances
neuro_mtime = neuro_file.stat().st_mtime_ns
serve.apply_settings_defaults(neuro, retired_defaults)
assert neuro_file.stat().st_mtime_ns == neuro_mtime

neuro_legacy = work / "neurodesktop-legacy-providers"
(neuro_legacy / "userdata").mkdir(parents=True)
neuro_legacy_file = neuro_legacy / "userdata/settings.json"
neuro_legacy_file.write_text(json.dumps({
    "providers": {
        "codex": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/codex"},
        "claudeAgent": {
            "binaryPath": "/opt/neurodesktop/t3-provider-bin/claude",
            "enabled": False,
        },
        "opencode": {"enabled": False},
        "antigravity": {
            "binaryPath": "/opt/antigravity-acp/agy_acp_server.par",
            "enabled": False,
        },
    }
}))
serve.apply_settings_defaults(neuro_legacy, retired_defaults)
neuro_legacy_data = json.loads(neuro_legacy_file.read_text())
assert neuro_legacy_data["providers"]["claudeAgent"] == {
    "binaryPath": "/opt/coding-agents/bin/claude",
    "enabled": False,
}, neuro_legacy_data
assert neuro_legacy_data["providers"]["antigravity"] == {"enabled": False}, neuro_legacy_data
assert neuro_legacy_data["providerInstances"]["codex"] == {
    "driver": "codex",
    "config": {"binaryPath": "/opt/coding-agents/bin/codex", "setupMode": "existing"},
}, neuro_legacy_data
assert neuro_legacy_data["providerInstances"]["antigravity"] == {
    "driver": "antigravity",
    "enabled": False,
    "config": {},
}, neuro_legacy_data
assert "claudeAgent" not in neuro_legacy_data["providerInstances"], neuro_legacy_data
assert "opencode" in neuro_legacy_data["providerInstances"], neuro_legacy_data
neuro_legacy_mtime = neuro_legacy_file.stat().st_mtime_ns
serve.apply_settings_defaults(neuro_legacy, retired_defaults)
assert neuro_legacy_file.stat().st_mtime_ns == neuro_legacy_mtime
assert json.loads(neuro_legacy_file.read_text())["providerInstances"]["antigravity"] == {
    "driver": "antigravity",
    "enabled": False,
    "config": {},
}

bad_driver = work / "bad-driver"
(bad_driver / "userdata").mkdir(parents=True)
(bad_driver / "userdata/settings.json").write_text(json.dumps({
    "providerInstances": {
        "bad_list": {"driver": ["codex"], "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/codex"}},
        "bad_obj": {"driver": {"name": "codex"}, "config": {"binaryPath": "/opt/neurodesktop/t3-provider-bin/codex"}},
    }
}))
serve.apply_settings_defaults(bad_driver, retired_defaults)
bad_instances = json.loads((bad_driver / "userdata/settings.json").read_text())["providerInstances"]
assert bad_instances["bad_list"]["driver"] == ["codex"]
assert bad_instances["bad_obj"]["driver"] == {"name": "codex"}
assert bad_instances["codex"]["config"]["binaryPath"] == "/opt/coding-agents/bin/codex"

existing_bin = work / "existing-retired-codex"
existing_bin.write_text("#!/bin/sh\n")
keep_existing = work / "keep-existing-retired"
(keep_existing / "userdata").mkdir(parents=True)
(keep_existing / "userdata/settings.json").write_text(json.dumps({
    "providerInstances": {
        "codex": {"driver": "codex", "config": {"binaryPath": str(existing_bin)}},
    }
}))
saved_retired = serve.RETIRED_PROVIDER_PATHS["codex"]
try:
    serve.RETIRED_PROVIDER_PATHS["codex"] = (str(existing_bin),)
    serve.apply_settings_defaults(keep_existing, retired_defaults)
finally:
    serve.RETIRED_PROVIDER_PATHS["codex"] = saved_retired
assert json.loads((keep_existing / "userdata/settings.json").read_text())["providerInstances"]["codex"] == {
    "driver": "codex",
    "config": {"binaryPath": str(existing_bin)},
}
print("settings defaults merge and provider seeding")
PYTHON
for file in /etc/scidesktop/t3-code/settings.d/*.json; do "${python}" -m json.tool "${file}" >/dev/null; done

# A notebook server with this component's configuration, under a nested URL
# as JupyterHub serves it. T3 starts on the first request.
export HOME="${work}/home"
mkdir -p "${HOME}"
base=/user/t3-test/
port=18888
# Jupyter's MCP server takes a free port too, not its fixed 3001: two servers
# that start together both find 3001 free, and the one that then fails to
# bind it exits.
"${python}" -m jupyter server --no-browser --ip=127.0.0.1 --port="${port}" --ServerApp.port_retries=0 \
    --MCPExtensionApp.mcp_port=0 \
    --ServerApp.base_url="${base}" --IdentityProvider.token=t3-test --ServerApp.root_dir="${HOME}" \
    '--ServerApp.tornado_settings={"headers":{"Content-Security-Policy":"frame-ancestors '\''none'\''; report-uri /hub/security/csp-report"}}' \
    >"${work}/jupyter.log" 2>&1 &
server=$!
ready=0
deadline=$((SECONDS + 180))
while [ "${SECONDS}" -lt "${deadline}" ]; do
    if ! kill -0 "${server}" 2>/dev/null; then
        echo "jupyter server exited before becoming ready" >&2
        break
    fi
    if curl -fsS --max-time 5 -o /dev/null "http://127.0.0.1:${port}${base}api/status?token=t3-test" 2>/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [ "${ready}" -ne 1 ]; then
    echo "jupyter server did not become ready within 180s" >&2
    { grep -v "Skipped non-installed" "${work}/jupyter.log" || true; } | tail -n 60 >&2
    exit 1
fi
# Another process wants T3's port while T3 prepares its start, and its 404 would
# pass for T3's answer. It cannot have the port as a free one. When it insists
# on that very port it gets it, but no request, and T3 starts on another.
"${python}" - >"${work}/port-taker.log" 2>&1 <<'PYTHON' &
import errno, http.server, pathlib, re, time


class NotFound(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        print("credential received" if self.headers["Authorization"] else "readiness probe", flush=True)
        self.send_error(404)

    def log_message(self, *_):
        pass


class Taker(http.server.ThreadingHTTPServer):
    allow_reuse_address = False  # as a port the kernel picks: never one in use


class InsistentTaker(Taker):
    allow_reuse_address = True


print("ready", flush=True)
deadline = time.monotonic() + 120
while time.monotonic() < deadline:
    for process in pathlib.Path("/proc").glob("[0-9]*/cmdline"):
        try:
            start = re.search(rb"t3_code_serve\.py\0(\d+)", process.read_bytes())
        except OSError:
            continue
        if start:
            address = ("127.0.0.1", int(start[1]))
            try:
                Taker(address, NotFound)
                raise SystemExit("T3's port was free to take")
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
            print("T3's port is reserved", flush=True)
            taker = InsistentTaker(address, NotFound)
            print("took T3's port", flush=True)
            taker.serve_forever()
    time.sleep(0.01)
PYTHON
taker=$!
for _ in {1..100}; do
    if grep -qx ready "${work}/port-taker.log"; then break; fi
    sleep 0.1
done
grep -qx ready "${work}/port-taker.log"
# Requests that come in together wait for the same start, and for the move.
seq 15 | xargs -P 15 -I{} curl -s --max-time 60 -o /dev/null -w '%{http_code}\n' \
    -H "Authorization: token t3-test" "http://127.0.0.1:${port}${base}t3-code/" >"${work}/together.log"
if grep -vxE '200|503' "${work}/together.log"; then
    echo "requests sent together while T3's port was taken got the answers above" >&2
    exit 1
fi
"${python}" /tmp/t3-code-check.py "http://127.0.0.1:${port}${base}" t3-test \
    || { cat "${work}/port-taker.log"; grep -v "Skipped non-installed" "${work}/jupyter.log" | tail -n 60; exit 1; }
kill "${taker}"
wait "${taker}" || true
taker=""
for line in "T3's port is reserved" "took T3's port" "readiness probe"; do
    grep -qx "${line}" "${work}/port-taker.log" || { cat "${work}/port-taker.log" >&2; exit 1; }
done
if grep -x "credential received" "${work}/port-taker.log"; then exit 1; fi
if grep "CalledProcessError" "${work}/jupyter.log"; then
    echo "T3 was started again while its last start was still writing its state" >&2
    exit 1
fi
echo "T3 Code moved away from a taken port"

# T3 listens on loopback only, keeps its state in the home, and holds the
# proxy's credential where only the user can read it.
t3_pid="$(sed -n 's/.*"pid":\([0-9]*\).*/\1/p' "${HOME}/.t3/userdata/server-runtime.json")"
[ "$(readlink "/proc/${t3_pid}/exe")" = /opt/t3-code/app/t3 ]
t3_port="$(sed -n 's/.*"port":\([0-9]*\).*/\1/p' "${HOME}/.t3/userdata/server-runtime.json")"
grep -q '"host":"127.0.0.1"' "${HOME}/.t3/userdata/server-runtime.json"
[ "$(stat -c %a "${HOME}/.t3")" = 700 ]
[ "$(stat -c %a "${HOME}/.t3/jupyter-proxy-session.json")" = 600 ]
grep -q '"enableProviderUpdateChecks": true' "${HOME}/.t3/userdata/settings.json"
# The pairing token T3 prints at start is not in the notebook server's log.
if grep -qE 'Pairing URL|pair#token' "${work}/jupyter.log"; then
    echo "T3's pairing token reached the notebook server's log" >&2
    exit 1
fi

# Nor are the tickets T3's client puts in its WebSocket URLs.
if grep -q 'wsTicket=[^[]' "${work}/jupyter.log"; then
    echo "a T3 WebSocket ticket reached the notebook server's log" >&2
    exit 1
fi

# Running a separate Jupyter CLI command that loads this config while T3 is live
# must not signal or stop the active T3 server.
"${python}" -m jupyter server --show-config >/dev/null 2>&1
if [ ! -e "/proc/${t3_pid}" ] || [ ! -s "${HOME}/.t3/userdata/server-runtime.json" ]; then
    echo "jupyter server --show-config stopped the live T3 Code server (PID ${t3_pid})" >&2
    exit 1
fi
echo "separate jupyter CLI process left live T3 Code untouched"

# stop_server() waits for a slow direct child of this process and leaves an
# unrelated process with the same --base-dir untouched (e.g. a sibling
# `jupyter server --show-config` exiting while T3 is live).
PYTHONPATH="${lib}" "${python}" - "${work}" <<'PYTHON'
import json, os, pathlib, signal, subprocess, sys, time
import t3_code_proxy as proxy

work = pathlib.Path(sys.argv[1])
base = work / "stop-base"
base.mkdir()
serve_script = work / "serve"
serve_script.write_text(
    "import pathlib, signal, sys, time\n"
    "marker = pathlib.Path(sys.argv[-1])\n"
    "ready = pathlib.Path(sys.argv[-2])\n"
    "done = False\n"
    "def on_term(*_):\n"
    "    global done\n"
    "    time.sleep(0.4)\n"
    "    marker.write_text('CLEAN')\n"
    "    done = True\n"
    "signal.signal(signal.SIGTERM, on_term)\n"
    "ready.write_text('READY')\n"
    "while not done:\n"
    "    time.sleep(0.05)\n"
)

own_ready, own_done = work / "own.ready", work / "own.done"
other_ready, other_done = work / "other.ready", work / "other.done"
own_cmd = [sys.executable, "serve", "--base-dir", str(base), str(own_ready), str(own_done)]
other_cmd = [sys.executable, "serve", "--base-dir", str(base), str(other_ready), str(other_done)]

own = subprocess.Popen(own_cmd, cwd=work)
# Spawn the unrelated process through an intermediate parent that exits so its
# PPID is not os.getpid(), simulating a live T3 owned by another Jupyter process.
launcher = subprocess.run(
    [sys.executable, "-c",
     "import json, subprocess, sys; p = subprocess.Popen(json.loads(sys.argv[1]), cwd=sys.argv[2], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid)",
     json.dumps(other_cmd), str(work)],
    check=True, capture_output=True, text=True,
)
other_pid = int(launcher.stdout.strip())
try:
    for r in (own_ready, other_ready):
        for _ in range(100):
            if r.exists():
                break
            time.sleep(0.05)
        assert r.exists(), f"{r} did not start"

    started = time.monotonic()
    proxy.stop_server(seconds=5, base=base, executable=sys.executable.encode())
    elapsed = time.monotonic() - started
    assert own_done.read_text() == "CLEAN", "stop_server returned before direct child finished cleanup"
    assert elapsed >= 0.35, f"stop_server did not wait for slow child ({elapsed:.2f}s)"
    assert own.wait(timeout=1) == 0
    # Unrelated process with the same --base-dir must still be running.
    os.kill(other_pid, 0)
    assert not other_done.exists(), "stop_server signaled an unrelated process with the same --base-dir"
    print(f"stop_server waited {elapsed:.2f}s for own child and spared unrelated same-base process")
finally:
    if own.poll() is None:
        own.kill()
        own.wait()
    try:
        os.kill(other_pid, signal.SIGKILL)
    except OSError:
        pass
PYTHON

# When the notebook server stops, Jupyter waits for T3 to finish exiting and
# close its database before exiting itself (no post-exit grace period needed).
kill -TERM "${server}"
wait "${server}" || true
server=""
if [ -e "/proc/${t3_pid}" ]; then
    echo "T3 Code (PID ${t3_pid}, port ${t3_port}) outlived the notebook server" >&2
    exit 1
fi
if [ -e "${HOME}/.t3/userdata/server-runtime.json" ] || [ -e "${HOME}/.t3/userdata/statev2.sqlite-wal" ]; then
    echo "T3 Code did not shut down cleanly" >&2
    ls -la "${HOME}/.t3/userdata" >&2
    exit 1
fi
echo "T3 Code stopped with the notebook server"

# Nothing root-owned is writable by group or others, and the user can read it all.
if find /opt/t3-code /etc/scidesktop/t3-code /etc/scidesktop/jupyter_server_config.d/t3-code.py \
        ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
