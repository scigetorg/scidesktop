#!/usr/bin/env python3
"""Checks T3 Code the way its user reaches it: through the notebook server,
under a nested URL. Called by the t3-code component's build test and by its
tests/.

    t3-code-check.py <base url> <token>

Runs with Jupyter's Python, which has the websocket client. No request goes
to a model provider and none carries a provider credential.
"""

import json
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import websocket

BASE, TOKEN = sys.argv[1:3]
PREFIX = urlsplit(BASE).path + "t3-code/"
T3 = BASE + "t3-code/"
FAILED = 0


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


opener = build_opener(NoRedirect)


def fetch(url, authenticated=True, data=None, headers=None, method=None):
    """(status, headers, body); a refusal is an answer, not an error."""
    headers = {**({"Authorization": f"token {TOKEN}"} if authenticated else {}), **(headers or {})}
    try:
        with opener.open(Request(url, data=data, headers=headers, method=method), timeout=150) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def check(passed, message, detail=""):
    global FAILED
    if passed:
        print(f"  ok    {message}")
    else:
        FAILED += 1
        print(f"  FAIL  {message}{': ' + str(detail)[:300] if detail != '' else ''}")
    return passed


def finish():
    sys.exit(1 if FAILED else 0)


# The tile JupyterLab's launcher draws.
status, _, body = fetch(BASE + "server-proxy/servers-info")
tiles = {entry["name"]: entry for entry in json.loads(body)["server_processes"]} if status == 200 else {}
tile = tiles.get("t3-code", {})
check(tile.get("launcher_entry", {}).get("title") == "scigent.ai" and tile["launcher_entry"]["enabled"]
      and tile.get("launcher_entry", {}).get("category") == "Scidesktop"
      and tile.get("new_browser_tab") is False,
      "the launcher has a scigent.ai tile that opens in JupyterLab", tile or status)
status, headers, launcher_icon = fetch(BASE + "server-proxy/icon/t3-code")
check(status == 200 and b"<svg" in launcher_icon and b'viewBox="0 0 24 24"' in launcher_icon
      and b"jp-icon3" not in launcher_icon,
      "the tile's scigent.ai brand icon is served", status)

# The notebook server's login comes first, for pages, API calls, icons and sockets.
for path in ("", "api/auth/session", "assets/x.js", "scigent.svg"):
    status, _, _ = fetch(T3 + path, authenticated=False)
    check(status in (302, 403), f"t3-code/{path} needs the notebook server's login", status)
status, _, _ = fetch(T3 + "api/auth/websocket-ticket", authenticated=False, data=b"")
check(status in (302, 403), "a POST needs the notebook server's login", status)
try:
    websocket.create_connection(T3.replace("http", "ws", 1) + "ws", timeout=20).close()
    check(False, "a WebSocket needs the notebook server's login", "it connected")
except websocket.WebSocketBadStatusException as error:
    check(error.status_code in (302, 403), "a WebSocket needs the notebook server's login", error.status_code)

# The first request starts T3. T3 answers 503 for a moment before it can
# serve; a browser then gets a page that reloads itself inside the JupyterLab
# iframe, so the 503 response itself must allow same-origin framing.
started = time.monotonic()
status, headers, body = fetch(T3)
starting_503_checked = False
starting_503_ok = True
starting_503_detail = ""
while status == 503 and time.monotonic() - started < 120:
    csp_values = headers.get_all("Content-Security-Policy") or []
    xfo_values = headers.get_all("X-Frame-Options") or []
    starting_503_checked = True
    if (csp_values != ["default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'self'"]
            or xfo_values != ["SAMEORIGIN"]):
        starting_503_ok = False
        starting_503_detail = f"CSP={csp_values} XFO={xfo_values}"
        break
    if (b"<title>scigent.ai</title>" not in body
            or f'href="{urlsplit(BASE).path}server-proxy/icon/t3-code"'.encode() not in body):
        starting_503_ok = False
        starting_503_detail = f"missing scigent.ai branding in starting page: {body[:200]}"
        break
    if b"T3 Code is starting" not in body or headers.get("Retry-After") != "1":
        break
    time.sleep(0.5)
    status, headers, body = fetch(T3)
if starting_503_checked:
    check(starting_503_ok,
          "the 503 starting page allows only the notebook origin to frame it",
          starting_503_detail)
shell = body.decode(errors="replace")
if not check(status == 200 and '<div id="root">' in shell, "T3 Code starts and serves its page", f"{status} {shell}"):
    finish()
print(f"        (first answer after {time.monotonic() - started:.1f} s)")
check("window.__t3CodeTarget" in shell and "window.__t3CodeFormatTitle" in shell
      and f"const prefix = {json.dumps(PREFIX)}" in shell,
      "the page carries the adapter for this session's path")
check("<title>scigent.ai</title>" in shell and "T3 Code (Beta)" not in shell
      and f'<link rel="icon" type="image/svg+xml" href="{PREFIX}scigent.svg" />' in shell
      and f'<img id="boot-shell-logo" src="{PREFIX}scigent.svg" alt="scigent.ai" />' in shell,
      "the page shell uses scigent.ai title, favicon, and splash branding")
status, icon_headers, tab_icon = fetch(T3 + "scigent.svg")
check(status == 200 and tab_icon == launcher_icon
      and "image/svg+xml" in icon_headers.get("Content-Type", "")
      and icon_headers.get("Content-Security-Policy") == "default-src 'none'; sandbox"
      and icon_headers.get("X-Content-Type-Options") == "nosniff",
      "the tab icon matches the launcher icon with strict SVG headers",
      f"{status} {icon_headers.get('Content-Type')} {icon_headers.get('Content-Security-Policy')}")
status, _, head_icon = fetch(T3 + "scigent.svg", method="HEAD")
check(status == 200 and head_icon == b"", "a HEAD request for the tab icon is answered", status)
check((headers.get_all("Content-Security-Policy") or []) == ["frame-ancestors 'self'"]
      and (headers.get_all("X-Frame-Options") or []) == ["SAMEORIGIN"],
      "only the notebook origin can frame the T3 shell",
      f"CSP={headers.get_all('Content-Security-Policy')} XFO={headers.get_all('X-Frame-Options')}")
local = re.findall(r'(?:src|href)="(/(?!/)[^"]*)"', shell)
check(local and all(url.startswith(PREFIX) for url in local),
      "everything the page loads is under the session's path", local)
entry = re.search(r'src="(' + re.escape(PREFIX) + r'assets/index-[\w-]+\.js)"', shell)
if not check(entry is not None, "the page loads its entry script from the session's path"):
    finish()

origin = BASE[: len(BASE) - len(urlsplit(BASE).path)]
status, headers, body = fetch(origin + entry[1])
script = body.decode(errors="replace")
check(status == 200 and "javascript" in headers.get("Content-Type", ""),
      "the entry script loads", status)
loader = re.search(r"preload-helper-[\w-]+\.js", script)
if check(loader is not None, "the entry script names the preload helper"):
    status, headers, body = fetch(T3 + "assets/" + loader[0])
    check(status == 200 and f"return{json.dumps(PREFIX)}+e".encode() in body,
          "the helper preloads from the session's path", status)
main = re.search(r"main-[\w-]+\.js", script)
if check(main is not None, "the entry script names the application bundle"):
    status, headers, body = fetch(T3 + "assets/" + main[0])
    check(status == 200 and f"basepath:{json.dumps(PREFIX[:-1])},".encode() in body,
          "the application's router is based at the session's path", status)
    check(headers.get("Cache-Control") == "no-cache",
          "the browser revalidates an adapted bundle", headers.get("Cache-Control"))
    status, _, body = fetch(T3 + "assets/" + main[0], method="HEAD")
    check(status == 200 and body == b"", "a HEAD request for an adapted bundle is answered", status)
status, headers, body = fetch(T3 + "manifest.webmanifest")
manifest = json.loads(body) if status == 200 else {}
check(status == 200
      and manifest.get("name") == "scigent.ai"
      and manifest.get("short_name") == "scigent.ai"
      and manifest.get("id") == PREFIX
      and manifest.get("start_url") == PREFIX
      and manifest.get("scope") == PREFIX
      and manifest.get("icons") == [{
          "src": PREFIX + "scigent.svg",
          "sizes": "any",
          "type": "image/svg+xml",
          "purpose": "any",
      }],
      "the web manifest is branded for scigent.ai under the session's path", manifest or status)

# The proxy signs in to T3; the browser holds no T3 credential.
status, headers, body = fetch(T3 + "api/auth/session")
session = json.loads(body) if status == 200 else {}
check(session.get("authenticated") is True and session.get("sessionMethod") == "bearer-access-token",
      "T3 accepts the proxy's own session", body[:200])
cookies = [cookie.split("=", 1)[0] for cookie in headers.get_all("Set-Cookie") or []]
check(not any(name.startswith("t3_") for name in cookies) and headers.get("Access-Control-Allow-Origin") is None,
      "T3 sets no cookie and offers nothing to other origins",
      f"{cookies} {headers.get('Access-Control-Allow-Origin')}")

status, _, body = fetch(T3 + ".well-known/t3/environment")
environment = json.loads(body) if status == 200 else {}
check(bool(environment.get("serverVersion")), f"T3 Code {environment.get('serverVersion')} answers", status)

# A browser logged in to the notebook server sends its cookie with requests
# other sites make. Those must not reach T3 with the proxy's credential.
status, headers, _ = fetch(BASE + "lab?token=" + TOKEN, authenticated=False)
cookie = "; ".join(value.split(";", 1)[0] for value in headers.get_all("Set-Cookie") or [])
ticket = T3 + "api/auth/websocket-ticket"
own = BASE[: len(BASE) - len(urlsplit(BASE).path)]
status, _, _ = fetch(T3 + "api/auth/session", authenticated=False, headers={"Cookie": cookie})
check(status == 200, "the browser's cookie is the notebook server's login for T3 Code", status)
status, _, body = fetch(ticket, authenticated=False, data=b"", headers={"Cookie": cookie, "Origin": own})
check(status == 200 and b"ticket" in body, "a POST from the session's own page reaches T3", f"{status} {body[:200]}")
for origin in ("https://elsewhere.example.org", None):
    sent = {"Cookie": cookie, **({"Origin": origin} if origin else {})}
    status, _, body = fetch(ticket, authenticated=False, data=b"", headers=sent)
    check(status == 403 and b"ticket" not in body,
          f"a POST with the browser's cookie from {origin or 'no stated origin'} is refused", f"{status} {body[:200]}")
try:
    websocket.create_connection(T3.replace("http", "ws", 1) + "ws", timeout=20, cookie=cookie,
                                origin="https://elsewhere.example.org").close()
    check(False, "a WebSocket from another origin is refused", "it connected")
except websocket.WebSocketBadStatusException as error:
    check(error.status_code in (403, 404), "a WebSocket from another origin is refused", error.status_code)

status, _, body = fetch(T3 + "api/auth/websocket-ticket", data=b"")
if check(status == 200, "T3 issues a WebSocket ticket", f"{status} {body[:200]}"):
    url = (T3.replace("http", "ws", 1) + "ws?wsTicket=" + json.loads(body)["ticket"]
           + f"&orchestrationProtocol={environment.get('orchestrationProtocolVersion')}")
    try:
        socket = websocket.create_connection(url, header=[f"Authorization: token {TOKEN}"], timeout=30)
        # The notebook server accepts the socket before it has reached T3,
        # and closes it if T3 refuses. A socket still open and silent after
        # three seconds is one T3 holds.
        socket.settimeout(3)
        try:
            closed = socket.recv() is None
        except websocket.WebSocketTimeoutException:
            closed = False
        except websocket.WebSocketConnectionClosedException:
            closed = True
        check(not closed, "a WebSocket reaches T3 through the notebook server", "T3 closed it")
        socket.close()
    except (OSError, websocket.WebSocketException) as error:
        check(False, "a WebSocket reaches T3 through the notebook server", error)

finish()
