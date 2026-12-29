"""T3 Code behind the notebook server.

Jupyter Server Proxy starts T3 on the first request (t3_code_serve.py), checks
the notebook server's login on every request and forwards it to T3 on
loopback. This module is the proxy entry and its two hooks:

- `request_headers` adds T3's own credential, so the browser never holds one.
  A request that changes something gets it only when it comes from the
  session's own pages or from a client that sent the notebook server's token.
- `rewrite_response` adapts T3's web client, which has no base-path option
  and addresses everything from the root of the origin, to the session's URL.

The rewrite is tied to the pinned client: each anchor below must occur exactly
once in its bundle. The component's test runs it over the installed client, so
a T3 release that moves an anchor fails the build, not a session.
"""

import asyncio
import atexit
import errno
import html
import json
import logging
import os
import re
import select
import signal
import socket
import sys
import time
from pathlib import Path

ROUTE = "t3-code"
BRAND_NAME = "scigent.ai"
ICON_ROUTE = "/scigent.svg"
LIB = Path(__file__).resolve().parent
SERVE = LIB / "t3_code_serve.py"
ADAPTER = LIB / "t3_code_adapter.js"
ICON = LIB / "scigent.svg"
SESSION_FILE = "jupyter-proxy-session.json"
# A component that sets up T3 Connect for this session names its page here,
# relative to the session's URL (the t3-connect component does). Without it
# T3's own Connect button is hidden: it signs in through t3.codes, which
# accepts T3's own origins only.
CONNECT_PATH = Path("/etc/scidesktop/t3-code/connect-path")


def brand_icon_url(prefix):
    """The scigent.ai SVG icon URL under this proxy prefix."""
    return prefix + ICON_ROUTE.lstrip("/")


def server_proxy_icon_url(prefix):
    """The notebook server's icon URL for this proxy entry, available before T3 starts."""
    suffix = f"{ROUTE}/"
    base = prefix[:-len(suffix)] if prefix.endswith(suffix) else "/"
    return base + f"server-proxy/icon/{ROUTE}"


# T3 accepts connections a moment before it can serve, and answers 503 until
# then. The proxy takes any answer for readiness, so the first page can be one.
def starting_page(prefix=f"/{ROUTE}/"):
    """HTML served with HTTP 503 while T3 Code starts, branded for scigent.ai."""
    icon = html.escape(server_proxy_icon_url(prefix), quote=True)
    return (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "<meta charset=\"utf-8\">\n"
        "<meta http-equiv=\"refresh\" content=\"1\">\n"
        f"<title>{BRAND_NAME}</title>\n"
        f"<link rel=\"icon\" type=\"image/svg+xml\" href=\"{icon}\">\n"
        "<style>"
        "body{font:1rem/1.5 system-ui,sans-serif;margin:0;min-height:100vh;"
        "display:flex;align-items:center;justify-content:center;"
        "background:#fff;color:#1b1b1b}"
        "@media(prefers-color-scheme:dark){body{background:#111827;color:#e5e7eb}}"
        ".card{display:flex;align-items:center;gap:.75rem;padding:1.25rem 1.5rem}"
        "img{width:32px;height:32px;display:block}"
        "strong{display:block;font-size:1.05rem}"
        "span{font-size:.9rem;opacity:.75}"
        "</style>\n"
        "<body><div class=\"card\">"
        f"<img src=\"{icon}\" alt=\"{BRAND_NAME}\">"
        f"<div><strong>{BRAND_NAME}</strong><span>T3 Code is starting.</span></div>"
        "</div></body>\n"
        "</html>\n"
    ).encode("utf-8")


STARTING_PAGE = starting_page()

ROUTER_ANCHOR = "context:{},defaultPreload:`intent`"
PRELOAD_ANCHOR = "return`/`+e"
FILE_URL_ANCHOR = "try{return new URL(t,e).toString()}catch{return null}"
# Match through the link destination so a renamed URL argument fails the build.
EXTERNAL_POPUP = (
    "let n=window.open(``,`_blank`);if(!n)throw Error(t(D(`Unable to open link.`)));"
    "n.opener=null;let r=n.document.createElement(`a`);r.href=e,r.rel=`noreferrer`,n.document.body.append(r),r.click()"
)


def base_dir(environ=os.environ):
    """T3's data directory: T3CODE_HOME, or ~/.t3 as T3 itself defaults to."""
    return Path(environ.get("T3CODE_HOME") or Path.home() / ".t3").expanduser()


def _replace_once(text, anchor, replacement, what):
    if text.count(anchor) != 1:
        raise ValueError(f"T3 Code's {what} changed; update the base-path adapter in {__file__}")
    return text.replace(anchor, replacement)


def _brand_shell(text, prefix):
    """Apply scigent.ai title, favicon, and splash branding to T3's HTML shell."""
    icon_href = html.escape(brand_icon_url(prefix), quote=True)
    icon_tag = f'<link rel="icon" type="image/svg+xml" href="{icon_href}" />'
    text, title_count = re.subn(
        r"<title>[^<]*</title>",
        lambda _: f"<title>{BRAND_NAME}</title>",
        text,
        count=1,
    )
    if title_count != 1:
        raise ValueError(f"T3 Code's page title changed; update the branding adapter in {__file__}")
    # Replace upstream icon links with the scigent.ai SVG icon so browser tabs
    # stay consistent with the JupyterLab launcher tile.
    text = re.sub(r'\s*<link\b[^>]*\brel="apple-touch-icon"[^>]*>', "", text)
    text, icon_count = re.subn(
        r'<link\b[^>]*\brel="(?:shortcut )?icon"[^>]*>',
        lambda _: icon_tag,
        text,
        count=1,
    )
    if icon_count == 0:
        text = _replace_once(text, "<head>", "<head>" + icon_tag, "page head")
    else:
        first_end = text.find(icon_tag) + len(icon_tag)
        text = text[:first_end] + re.sub(
            r'\s*<link\b[^>]*\brel="(?:shortcut )?icon"[^>]*>',
            "",
            text[first_end:],
        )
    text = re.sub(
        r'(<div\b[^>]*\bid="boot-shell-card"[^>]*\baria-label=")[^"]*(")',
        lambda m: f"{m[1]}{BRAND_NAME} splash screen{m[2]}",
        text,
        count=1,
    )
    text = re.sub(
        r'<img\b[^>]*\bid="boot-shell-logo"[^>]*>',
        lambda _: f'<img id="boot-shell-logo" src="{icon_href}" alt="{BRAND_NAME}" />',
        text,
        count=1,
    )
    return text


def rewrite_client(body, content_type, path, prefix):
    """One response of T3's web client, adapted to live under `prefix`.

    Only the application shell, its web manifest, its script bundles and its
    stylesheets are changed. API payloads and files the user previews pass
    through as sent.
    """
    if path == "/manifest.webmanifest":
        try:
            manifest = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return body
        if not isinstance(manifest, dict):
            return body
        manifest.update({
            "id": prefix,
            "name": BRAND_NAME,
            "short_name": BRAND_NAME,
            "start_url": prefix,
            "scope": prefix,
            "icons": [
                {
                    "src": brand_icon_url(prefix),
                    "sizes": "any",
                    "type": "image/svg+xml",
                    "purpose": "any",
                }
            ],
        })
        return json.dumps(manifest).encode("utf-8")
    if path.startswith("/assets/") and path.endswith(".js"):
        text = body.decode("utf-8")
        if re.fullmatch(r"/assets/main-[\w-]+\.js", path):
            text = _replace_once(text, ROUTER_ANCHOR,
                                 "basepath:" + json.dumps(prefix[:-1]) + "," + ROUTER_ANCHOR, "router")
        if re.fullmatch(r"/assets/preload-helper-[\w-]+\.js", path):
            text = _replace_once(text, PRELOAD_ANCHOR, "return" + json.dumps(prefix) + "+e", "asset loader")
        if re.fullmatch(r"/assets/ownerWindow-[\w-]+\.js", path):
            text = _replace_once(
                text, FILE_URL_ANCHOR,
                "try{return window.__t3CodeTarget(new URL(t,e).toString()).url}catch{return null}",
                "file URL resolver")
            # T3's openExternal(e) opens a blank tab before navigating it.
            text = _replace_once(
                text, EXTERNAL_POPUP, EXTERNAL_POPUP.replace("window.open", "window.__t3CodePopupHost(e).open"),
                "external link popup")
        # Worker and WASM files are named by absolute URL even where script
        # imports are relative.
        text = re.sub(r'(["\'`])/assets/', lambda m: m[1] + prefix + "assets/", text)
        return text.encode()
    if content_type.split(";", 1)[0].strip() == "text/html" and not path.startswith(("/api/", "/assets/")):
        text = body.decode("utf-8")
        # Only the application shell gets the adapter. An HTML file the user
        # previews does not.
        if '<div id="root">' not in text or 'id="boot-shell"' not in text:
            return body
        text = re.sub(r'((?:src|href)=")/(?!/)', lambda m: m[1] + prefix, text)
        # A manifest is fetched without cookies unless asked, and the notebook
        # server answers nothing without them.
        text = re.sub(
            r'<link\b[^>]*\brel="manifest"[^>]*>',
            lambda m: re.sub(r'\s+crossorigin(?:="[^"]*")?', "", m[0])
            .replace("<link", '<link crossorigin="use-credentials"', 1),
            text)
        text = _brand_shell(text, prefix)
        adapter = (ADAPTER.read_text()
                   .replace("__T3_CODE_PREFIX__", json.dumps(prefix).replace("<", "\\u003c"))
                   .replace("__T3_CODE_CONNECT__", json.dumps(connect_url(prefix)).replace("<", "\\u003c")))
        return _replace_once(text, "<head>", "<head><script>" + adapter + "</script>", "page shell").encode()
    if path.startswith("/assets/") and path.endswith(".css"):
        return re.sub(rb"url\(/(?!/)", b"url(" + prefix.encode(), body)
    return body


def connect_url(prefix, connect_path=CONNECT_PATH):
    """The address of the session's T3 Connect page, or None when the image has none."""
    try:
        path = connect_path.read_text().strip()
    except OSError:
        return None
    if not re.fullmatch(r"[a-z0-9-]+/", path):
        return None
    return prefix[: -len(ROUTE) - 1] + path


def _prefix():
    from jupyter_server.serverapp import ServerApp
    from jupyter_server.utils import url_path_join

    return url_path_join(ServerApp.instance().base_url, ROUTE) + "/"


STARTING_HEADERS = {
    "Content-Type": "text/html; charset=utf-8",
    "Retry-After": "1",
    "Cache-Control": "no-store",
    # T3's 503 readiness page sends frame-ancestors 'none'; allow only
    # Jupyter on this origin to frame the starting page and load its same-origin
    # brand icon so its meta refresh runs inside the scigent.ai iframe.
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'self'",
    "X-Frame-Options": "SAMEORIGIN",
}

ICON_HEADERS = {
    "Content-Type": "image/svg+xml; charset=utf-8",
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
}


def _is_page(path):
    """Whether a browser shows the answer to this path of T3's."""
    return path != ICON_ROUTE and not path.startswith(("/api/", "/assets/", "/.well-known/"))


def rewrite_response(response, path, request=None):
    """Jupyter Server Proxy's rewrite_response hook."""
    # T3 answers one user behind the notebook server's login: nothing of it is
    # for other origins, and its own cookies would be set for the whole host.
    for header in ("Access-Control-Allow-Origin", "Set-Cookie"):
        if header in response.headers:
            del response.headers[header]
    path = path.split("?", 1)[0]
    method = getattr(request, "method", None)
    if path == ICON_ROUTE and method in (None, "GET", "HEAD") and response.code in (200, 404, 503):
        response.code = 200
        if hasattr(response, "reason"):
            response.reason = "OK"
        response.body = b"" if method == "HEAD" else ICON.read_bytes()
        for header in ("ETag", "Last-Modified", "Retry-After"):
            if header in response.headers:
                del response.headers[header]
        for header, value in ICON_HEADERS.items():
            response.headers[header] = value
        return
    if response.code == 503 and _is_page(path):
        response.body = starting_page(_prefix())
        for header, value in STARTING_HEADERS.items():
            response.headers[header] = value
        return
    # A HEAD request's answer has the headers of a file and none of its text.
    if response.code != 200 or not response.body:
        return
    content_type = response.headers.get("Content-Type", "")
    body = rewrite_client(response.body, content_type, path, _prefix())
    if body is not response.body:
        # T3 denies framing by default. Allow only Jupyter on this origin to
        # embed the adapted app shell. Leave previews and other policies alone.
        if (content_type.split(";", 1)[0].strip() == "text/html"
                and body != response.body
                and response.headers.get("Content-Security-Policy") == "frame-ancestors 'none'"
                and response.headers.get("X-Frame-Options") == "DENY"):
            response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.body = body
        # The adapted file depends on this module as well as on T3's build, so
        # T3's validators and its one-year lifetime no longer describe it. The
        # notebook server adds an ETag of what it sends; the browser asks again
        # each time and gets 304 while that is unchanged.
        response.headers["Cache-Control"] = "no-cache"
        for header in ("ETag", "Last-Modified"):
            if header in response.headers:
                del response.headers[header]


_token = (None, "")


def _session_token():
    """The bearer token t3_code_serve.py issued when it started T3."""
    global _token
    file = base_dir() / SESSION_FILE
    try:
        stat = file.stat()
        stamp = (str(file), stat.st_ino, stat.st_mtime_ns)
        if _token[0] != stamp:
            _token = (stamp, json.loads(file.read_text())["token"])
    except (OSError, ValueError, KeyError):
        return ""
    return _token[1]


SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _proxy_handler():
    """The request handler that is asking for these headers.

    Jupyter Server Proxy calls the hook from the handler but passes it only
    the port and base URL. Jupyter Server records the handler of the request
    it is serving in its call context when that handler's prepare() runs,
    which is before the proxy asks for headers.
    """
    from jupyter_server.base.call_context import CallContext

    handler = CallContext.get(CallContext.JUPYTER_HANDLER)
    if handler is None:
        raise RuntimeError("t3-code: no request handler is asking for the proxy's headers")
    return handler


def require_own_origin(handler):
    """Refuse a request that changes something unless the session sent it.

    Jupyter Server Proxy leaves the cross-site check to the proxied
    application, and T3 would accept the credential added below from any
    page. A browser logged in to the notebook server sends its cookie with
    requests another site makes, so such a request must name the session's
    own origin (or one the server is configured to allow), as Jupyter requires
    of a WebSocket. A client that sent the server's token is not a browser
    acting for another site.
    """
    from tornado.web import HTTPError

    request = handler.request
    if request.method in SAFE_METHODS or handler.token_authenticated:
        return
    if request.headers.get("Origin") is None or not handler.check_origin():
        raise HTTPError(403, "T3 Code accepts changes from this session's own pages only")


def request_headers():
    """Jupyter Server Proxy's request_headers_override hook.

    The notebook server has checked its own login by now. Its cookies and
    token end here: T3 gets the session issued for this proxy instead.
    """
    handler = _proxy_handler()
    require_own_origin(handler)
    require_own_server(handler)
    token = _session_token()
    return {
        "Authorization": f"Bearer {token}" if token else "",
        "Cookie": "",
        "X-XSRFToken": "",
        # The rewrite needs the bodies as written.
        "Accept-Encoding": "identity",
    }


TICKET = re.compile(r"(wsTicket=)[^&\s\"']+")


def redact_tickets():
    """Keep T3's WebSocket tickets out of the notebook server's log.

    T3's client puts a short-lived ticket in the WebSocket's URL, and the
    proxy logs the URLs it connects to. Every log record passes through the
    record factory, whichever logger and handler it is for.
    """
    make = logging.getLogRecordFactory()
    if getattr(make, "redacts_t3_tickets", False):
        return

    def record_factory(*args, **kwargs):
        record = make(*args, **kwargs)
        try:
            message = record.getMessage()
        except Exception:
            return record
        if "wsTicket=" in message:
            record.msg, record.args = TICKET.sub(r"\1[redacted]", message), None
        return record

    record_factory.redacts_t3_tickets = True
    logging.setLogRecordFactory(record_factory)


def _proc_state_and_ppid(pid):
    """Return `(state, ppid)` from `/proc/<pid>/stat`, or `(None, None)`."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        return fields[0], int(fields[1])
    except (OSError, IndexError, ValueError):
        return None, None


def _matches_t3_serve(pid, target_base, executable):
    """True when `pid` is a `t3 serve` process for `target_base`."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    if len(argv) < 4 or argv[0] != executable or argv[1] != b"serve":
        return False
    return any(
        argv[i] == b"--base-dir" and argv[i + 1] == target_base
        for i in range(2, len(argv) - 1)
    )


def _open_own_t3_children(base, executable=b"/opt/t3-code/app/t3"):
    """Pin direct child `t3 serve` processes of this process for `base`.

    Only children whose PPID is `os.getpid()` are matched, so another process
    loading this config (such as `jupyter server --show-config`) never signals
    a live T3 server started by the notebook server. Where supported, each
    child is pinned with `os.pidfd_open` before re-verifying `/proc` so a
    recycled PID cannot be signaled.
    """
    my_pid = os.getpid()
    target = str(base).encode()
    if isinstance(executable, str):
        executable = executable.encode()
    pinned = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        state, ppid = _proc_state_and_ppid(pid)
        if ppid != my_pid or state in (None, "Z"):
            continue
        pidfd = None
        if hasattr(os, "pidfd_open"):
            try:
                pidfd = os.pidfd_open(pid, 0)
            except OSError as error:
                if error.errno not in (errno.ENOSYS, errno.EPERM):
                    continue
        # Re-verify after pinning the pidfd so a PID recycled before pidfd_open
        # is discarded immediately.
        state, ppid = _proc_state_and_ppid(pid)
        if ppid != my_pid or state in (None, "Z") or not _matches_t3_serve(pid, target, executable):
            if pidfd is not None:
                os.close(pidfd)
            continue
        pinned.append((pid, pidfd))
    return pinned


def stop_server(seconds=20, base=None, executable=b"/opt/t3-code/app/t3"):
    """Stop this process's child T3 Code server and wait for it to close its state.

    Registered with atexit by jupyter_server_config.d/t3-code.py: simpervisor
    forwards SIGTERM without waiting, and the container ends as soon as the
    notebook server exits. Waiting here keeps T3 from being SIGKILLed while
    stopping child provider servers (such as opencode serve) and checkpointing
    its SQLite WAL.
    """
    pinned = _open_own_t3_children(base_dir() if base is None else base, executable=executable)
    if not pinned:
        return
    try:
        for pid, pidfd in pinned:
            try:
                if pidfd is not None and hasattr(signal, "pidfd_send_signal"):
                    signal.pidfd_send_signal(pidfd, signal.SIGTERM)
                else:
                    os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        deadline = time.monotonic() + seconds
        pidfd_list = [fd for _, fd in pinned if fd is not None]
        fallback_pids = [pid for pid, fd in pinned if fd is None]
        while (pidfd_list or fallback_pids) and time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            if pidfd_list:
                timeout = min(remaining, 0.1) if fallback_pids else remaining
                ready, _, _ = select.select(pidfd_list, [], [], timeout)
                if ready:
                    ready_set = set(ready)
                    pidfd_list = [fd for fd in pidfd_list if fd not in ready_set]
            elif fallback_pids:
                time.sleep(min(remaining, 0.1))
            if fallback_pids:
                fallback_pids = [
                    pid for pid in fallback_pids
                    if _proc_state_and_ppid(pid)[0] not in (None, "Z")
                ]
    finally:
        for _, pidfd in pinned:
            if pidfd is not None:
                try:
                    os.close(pidfd)
                except OSError:
                    pass


def reserve_port():
    """A free loopback port for T3, as the sockets to keep open.

    T3 listens seconds after the proxy has chosen its port, and the proxy takes
    any answer from `localhost` there for T3's. Sockets that are bound but do
    not listen keep the kernel from giving the port to another process, and
    refuse connections. T3 can still listen on 127.0.0.1: like the socket held
    there, it sets SO_REUSEADDR. So can a process that asks for this very port;
    require_own_server() handles that. Nothing can listen on ::1.
    """
    while True:
        ipv4 = socket.socket()
        ipv4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ipv4.bind(("127.0.0.1", 0))
        ipv6 = None
        try:
            ipv6 = socket.socket(socket.AF_INET6)
            ipv6.bind(("::1", ipv4.getsockname()[1]))
            return ipv4, ipv6
        except OSError as error:
            if ipv6 is not None:
                ipv6.close()
            if error.errno != errno.EADDRINUSE:  # No IPv6 here.
                return (ipv4,)
            ipv4.close()


_reservation = ()
_verified = None
_move = None
_moved = 0

# The addresses in /proc/net/tcp and tcp6 whose listener answers on 127.0.0.1:
# itself, 0.0.0.0, :: and ::ffff:127.0.0.1, as little-endian words.
_ANSWERS_LOOPBACK = ("0100007F", "0" * 8, "0" * 32, "0" * 16 + "FFFF0000" + "0100007F")


def _listeners(port):
    """The inodes of the sockets that answer on 127.0.0.1:`port`."""
    inodes = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:  # No IPv6 here.
            continue
        for line in lines:
            fields = line.split()
            address, _, number = fields[1].rpartition(":")
            if fields[3] == "0A" and int(number, 16) == port and address in _ANSWERS_LOOPBACK:
                inodes.add(fields[9])
    return inodes


def _sockets(pid):
    """The inodes of the sockets process `pid` has open; None if that is not known."""
    inodes = set()
    try:
        for fd in os.scandir(f"/proc/{pid}/fd"):
            try:
                target = os.readlink(fd.path)
            except FileNotFoundError:  # Closed since.
                continue
            if target.startswith("socket:["):
                inodes.add(target[8:-1])
    except FileNotFoundError:  # The process has ended.
        return set()
    except OSError:
        return None
    return inodes


def port_owner(port, pid):
    """Who listens on 127.0.0.1:`port`: "nobody", "own" for `pid`, "other" or "unknown"."""
    listeners = _listeners(port)
    if not listeners:
        return "nobody"
    sockets = _sockets(pid)
    if sockets is None:
        return "unknown"
    if listeners <= sockets:
        return "own"
    # A listener that is gone by now was a process that has just ended.
    return "other" if (listeners - sockets) & _listeners(port) else "nobody"


async def _move_server(state, process, seconds=150):
    """Give the proxy a new port, where the next request starts T3.

    The T3 stopped here never had its port, so it has served nobody. It is
    stopped once t3_code_serve.py has become T3: until then a command of its
    own can be writing T3's state, and would outlive it. Those commands have
    ended after two minutes.
    """
    global _reservation, _move, _moved

    base = str(base_dir()).encode()
    try:
        # simpervisor restarts a T3 that failed, unless this is set. A start
        # clears it and holds the lock, so no launch begins after this one.
        async with process._proc_lock:
            process._killed = True
        deadline = time.monotonic() + seconds
        # simpervisor's watcher ends once it has reaped that launch.
        while not process._restart_process_future.done():
            if (time.monotonic() > deadline
                    or _matches_t3_serve(process.pid, base, b"/opt/t3-code/app/t3")):
                try:
                    process.proc.send_signal(signal.SIGKILL)
                except ProcessLookupError:  # It has just ended.
                    pass
            await asyncio.sleep(0.05)
        taken, _reservation = _reservation, reserve_port()
        for held in taken:
            held.close()
        state["port"] = _reservation[0].getsockname()[1]
        del state["proc"]
        _moved = time.time()
    finally:
        _move = None


def require_own_server(handler):
    """Send nothing to a process other than T3 that listens on T3's port.

    T3 moves to another port, and the browser gets the page that tries again.
    Nothing can take the port from a T3 that listens there, so one that did is
    not checked again while it runs.
    """
    global _verified, _move
    from tornado.web import Finish, HTTPError

    # The proxy took the port for this request when it came in. One that waited
    # while T3 moved would go to the port T3 has left.
    waited = _moved and time.time() - handler.request.request_time() <= _moved
    if _move is None and not waited:
        process = handler.state.get("proc")
        if process is not None:
            pid = process.pid
            if pid is not None and pid == _verified and _proc_state_and_ppid(pid)[0] not in (None, "Z"):
                return
            owner = port_owner(handler.port, pid)
            if owner != "other":
                _verified = pid if owner == "own" else None
                return
            handler.log.warning("t3-code: another process listens on port %s; T3 Code moves to a new one",
                                handler.port)
            _move = asyncio.ensure_future(_move_server(handler.state, process))
    # An exception closes a WebSocket, which is open by now; its client retries.
    if (handler.request.headers.get("Upgrade", "").lower() == "websocket"
            or not _is_page("/" + handler.request.path.removeprefix(_prefix()))):
        raise HTTPError(503, "T3 Code is starting")
    handler.set_status(503)
    for header, value in STARTING_HEADERS.items():
        handler.set_header(header, value)
    raise Finish(starting_page(_prefix()))


def server_entry():
    """The `c.ServerProxy.servers` entry: T3 Code at <session URL>/t3-code/."""
    global _reservation
    if not _reservation:
        _reservation = reserve_port()
        atexit.register(lambda: [held.close() for held in _reservation])
    return {
        "port": _reservation[0].getsockname()[1],
        "command": [sys.executable, str(SERVE), "{port}"],
        "timeout": 120,
        "request_headers_override": request_headers,
        "rewrite_response": rewrite_response,
        "new_browser_tab": False,
        "launcher_entry": {
            "enabled": True,
            "title": BRAND_NAME,
            "icon_path": str(ICON),
            "category": "Scidesktop",
        },
    }
