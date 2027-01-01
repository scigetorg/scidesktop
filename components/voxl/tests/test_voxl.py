"""voxl desktop streaming (components/voxl) behind the Desktop (voxl) tile."""
from urllib.parse import urlsplit

import pytest
from harness.probes import http
from harness.session import Session

BASE_URL = "/user/voxl-smoke/"


@pytest.fixture(scope="module")
def voxl_session(ref):
    s = Session(ref, shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        yield s.run(timeout=120)
    finally:
        s.remove()


def _refused(code, target):
    return code in ("401", "403") or (
        code == "302" and urlsplit(target)[:3] == ("http", "127.0.0.1:8888", f"{BASE_URL}login"))


def test_voxl_tile_and_icon(voxl_session):
    code, body = http(voxl_session, "/server-proxy/servers-info", user=None)
    assert code == "200" and '"name": "desktop-voxl"' in body, f"servers-info: HTTP {code}: {body[-500:]}"
    code, body = http(voxl_session, "/server-proxy/icon/desktop-voxl", user=None)
    assert code == "200" and "<svg" in body, f"voxl icon: HTTP {code}: {body[:200]}"


def test_voxl_requires_login(voxl_session):
    answer = voxl_session.exec(
        "curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
        f"http://127.0.0.1:8888{BASE_URL}desktop-voxl/", user=None,
    ).stdout.split()
    assert _refused(*(answer + ["", ""])[:2]), f"unauthenticated /desktop-voxl/: HTTP {' '.join(answer)}"


def test_voxl_serves_web_client_with_private_shm_and_bearer_auth(voxl_session):
    code, body = http(voxl_session, "/desktop-voxl/", "-L", timeout=60, user=None)
    assert code == "200" and "<html" in body.lower(), f"/desktop-voxl/: HTTP {code}: {body[:300]}"
    code, js = http(voxl_session, "/desktop-voxl/client.js", "-L", timeout=30, user=None)
    assert code == "200" and "__scidesktopVoxlMacPaste" in js, (
        f"/desktop-voxl/client.js missing Mac clipboard patch: HTTP {code}"
    )

    # Verify /opt/voxl/bin/voxl and /opt/voxl/libexec/Xvfb are actually running
    # via /proc/<pid>/exe (never fooled by a matching shell command line), that
    # Xvfb's SysV shm framebuffer is mode 0600 with <=2 attachments, and that a
    # direct request to voxl's loopback port without the Bearer token gets 401.
    probe = voxl_session.exec(
        "/opt/conda/bin/python", "-c",
        r"""
import ctypes, glob, os, subprocess, urllib.request, urllib.error

voxl_pids, xvfb_pids = [], []
for p in glob.glob("/proc/[0-9]*"):
    try:
        exe = os.readlink(os.path.join(p, "exe"))
    except OSError:
        continue
    pid = int(os.path.basename(p))
    if exe == "/opt/voxl/bin/voxl":
        voxl_pids.append(pid)
    elif exe == "/opt/voxl/libexec/Xvfb":
        xvfb_pids.append(pid)

assert voxl_pids, "no running /opt/voxl/bin/voxl process"
assert xvfb_pids, "no running /opt/voxl/libexec/Xvfb process"

# Extract --port from voxl's cmdline and verify direct unauthenticated request -> 401.
argv = open(f"/proc/{voxl_pids[0]}/cmdline", "rb").read().decode().split("\x00")
assert argv[argv.index("--title") + 1] == "SciDesktop (voxl)"
port = None
for i, arg in enumerate(argv):
    if arg == "--port" and i + 1 < len(argv):
        port = int(argv[i + 1])
    elif arg.startswith("--port="):
        port = int(arg.split("=", 1)[1])
assert port, "could not parse voxl port"
try:
    urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5)
    raise AssertionError("direct loopback request without Bearer token unexpectedly succeeded")
except urllib.error.HTTPError as exc:
    assert exc.code == 401, f"expected 401 on direct loopback without Bearer token, got {exc.code}"

# Verify Xvfb's SysV shm framebuffer is 0600 and attached only by Xvfb (+ voxl).
found_shm = False
with open("/proc/sysvipc/shm") as f:
    for line in f.readlines()[1:]:
        parts = line.split()
        perms, cpid, nattch = int(parts[2], 8), int(parts[4]), int(parts[6])
        if cpid in xvfb_pids:
            found_shm = True
            assert (perms & 0o777) == 0o600, f"expected shm mode 0600, got {oct(perms)}"
            assert 1 <= nattch <= 2, f"unexpected shm nattch={nattch}"
assert found_shm, f"no SysV shm segment found for Xvfb PIDs {xvfb_pids}"
# Verify VOXL_PASSWORD is stripped from Xvfb's environment and -noreset is set.
xvfb_env = open(f"/proc/{xvfb_pids[0]}/environ", "rb").read().decode("utf-8", "replace").split("\x00")
assert not any(item.startswith("VOXL_PASSWORD=") for item in xvfb_env), "VOXL_PASSWORD leaked into Xvfb environ"
xvfb_argv = open(f"/proc/{xvfb_pids[0]}/cmdline", "rb").read().decode("utf-8", "replace").split("\x00")
assert "-noreset" in xvfb_argv, f"Xvfb missing -noreset: {xvfb_argv}"

# Verify xrdb resources and #182230 root window color survived Xvfb startup.
voxl_env_raw = open(f"/proc/{voxl_pids[0]}/environ", "rb").read().decode("utf-8", "replace").split("\x00")
voxl_env = dict(item.split("=", 1) for item in voxl_env_raw if "=" in item)
disp = voxl_env["DISPLAY"]
xenv = {**os.environ, "DISPLAY": disp, "XAUTHORITY": voxl_env["XAUTHORITY"]}
xrdb_out = subprocess.check_output(["xrdb", "-query"], env=xenv, text=True)
resources = {
    k.strip(): v.strip()
    for line in xrdb_out.splitlines() if ":" in line
    for k, v in [line.split(":", 1)]
}
assert resources.get("Xcursor.size") == "24", f"Xcursor.size missing in xrdb: {xrdb_out!r}"
assert resources.get("Xft.dpi") == "96", f"Xft.dpi missing in xrdb: {xrdb_out!r}"

os.environ["DISPLAY"] = disp
os.environ["XAUTHORITY"] = voxl_env["XAUTHORITY"]
x11 = ctypes.CDLL("libX11.so.6")
x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
x11.XDefaultScreen.restype = ctypes.c_int
x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
x11.XRootWindow.restype = ctypes.c_ulong
x11.XGetImage.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
]
x11.XGetImage.restype = ctypes.c_void_p
x11.XGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
x11.XGetPixel.restype = ctypes.c_ulong
x11.XDestroyImage.argtypes = [ctypes.c_void_p]
x11.XDestroyImage.restype = ctypes.c_int
x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
dpy = x11.XOpenDisplay(disp.encode("utf-8"))
assert dpy, f"XOpenDisplay({disp}) failed"
try:
    root = x11.XRootWindow(dpy, x11.XDefaultScreen(dpy))
    img = x11.XGetImage(dpy, root, 10, 10, 1, 1, ctypes.c_ulong(-1), 2)
    assert img, "XGetImage failed"
    try:
        pixel = x11.XGetPixel(img, 0, 0) & 0xFFFFFF
    finally:
        x11.XDestroyImage(img)
    assert pixel == 0x182230, f"expected root pixel #182230, got #{pixel:06x}"
finally:
    x11.XCloseDisplay(dpy)
print(f"OK voxl={voxl_pids} xvfb={xvfb_pids} port={port} disp={disp}")
""",
        user=None,
    )
    assert probe.returncode == 0 and probe.stdout.strip().startswith("OK "), \
        f"voxl runtime probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"


def test_voxl_websocket_clipboard_sets_primary_and_preserves_clipboard(voxl_session):
    """End-to-end: a WebSocket `c,<text>` command into voxl populates BOTH
    X11 CLIPBOARD and PRIMARY; stealing PRIMARY leaves CLIPBOARD intact; a
    repeat `c,<text>` re-claims PRIMARY."""
    code, _ = http(voxl_session, "/desktop-voxl/", "-L", timeout=60, user=None)
    assert code == "200"

    probe = voxl_session.exec(
        "/opt/selkies/bin/python", "-c",
        r"""
import asyncio, glob, os, sys, threading, time
import aiohttp
import selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, display
from Xlib.protocol import event as xevent

# Locate the running /opt/voxl/bin/voxl process, its port, Bearer token, DISPLAY, and XAUTHORITY.
voxl_pid = None
for p in glob.glob("/proc/[0-9]*"):
    try:
        if os.readlink(os.path.join(p, "exe")) == "/opt/voxl/bin/voxl":
            voxl_pid = int(os.path.basename(p))
            break
    except OSError:
        continue
assert voxl_pid is not None, "no running /opt/voxl/bin/voxl"

argv = open(f"/proc/{voxl_pid}/cmdline", "rb").read().decode().split("\x00")
port = None
for i, arg in enumerate(argv):
    if arg == "--port" and i + 1 < len(argv):
        port = int(argv[i + 1])
    elif arg.startswith("--port="):
        port = int(arg.split("=", 1)[1])
assert port, f"could not parse port from {argv}"

env_raw = open(f"/proc/{voxl_pid}/environ", "rb").read().decode("utf-8", "replace").split("\x00")
env = dict(item.split("=", 1) for item in env_raw if "=" in item)
token = env["VOXL_PASSWORD"]
disp = env["DISPLAY"]
os.environ["DISPLAY"] = disp
os.environ["XAUTHORITY"] = env["XAUTHORITY"]

def read_selection(sel_name):
    d = display.Display(disp)
    try:
        win = d.screen().root.create_window(0, 0, 1, 1, 0, d.screen().root_depth,
                                            window_class=X.InputOutput,
                                            event_mask=X.PropertyChangeMask)
        sel = d.get_atom(sel_name)
        utf8 = d.get_atom("UTF8_STRING")
        prop = d.get_atom("VOXL_TEST_READ")
        win.convert_selection(sel, utf8, prop, X.CurrentTime)
        d.flush()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if d.pending_events():
                ev = d.next_event()
                if ev.type == X.SelectionNotify:
                    if ev.property == X.NONE:
                        return None
                    p = win.get_full_property(prop, X.AnyPropertyType)
                    if p is None:
                        return None
                    v = p.value
                    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else str(v)
            time.sleep(0.01)
        return None
    finally:
        d.close()

def wait_selection(sel_name, expected, timeout=3.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = read_selection(sel_name)
        if last == expected:
            return last
        time.sleep(0.02)
    raise AssertionError(f"{sel_name}: expected {expected!r}, got {last!r}")

class ForeignOwner:
    def __init__(self, sel_name, text):
        self._d = display.Display(disp)
        self._win = self._d.screen().root.create_window(0, 0, 1, 1, 0, self._d.screen().root_depth,
                                                        window_class=X.InputOutput)
        self._sel = self._d.get_atom(sel_name)
        self._utf8 = self._d.get_atom("UTF8_STRING")
        self._targets = self._d.get_atom("TARGETS")
        self._atom = self._d.get_atom("ATOM")
        self._payload = text.encode("utf-8")
        self._stop = False
        self._win.set_selection_owner(self._sel, X.CurrentTime)
        self._d.flush()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    @property
    def win_id(self):
        return self._win.id

    def _run(self):
        while not self._stop:
            while self._d.pending_events():
                ev = self._d.next_event()
                if ev.type == X.SelectionRequest:
                    prop = ev.property if ev.property != X.NONE else ev.target
                    granted = X.NONE
                    if ev.target == self._targets:
                        ev.requestor.change_property(prop, self._atom, 32, [self._targets, self._utf8])
                        granted = prop
                    elif ev.target == self._utf8:
                        ev.requestor.change_property(prop, ev.target, 8, self._payload)
                        granted = prop
                    notify = xevent.SelectionNotify(
                        time=ev.time, requestor=ev.requestor, selection=ev.selection,
                        target=ev.target, property=granted)
                    ev.requestor.send_event(notify)
                    self._d.flush()
            time.sleep(0.01)

    def close(self):
        self._stop = True
        self._t.join(timeout=1.0)
        self._d.close()

async def main():
    fp = None
    fc = None
    try:
        async with aiohttp.ClientSession() as sess:
            async with sess.ws_connect(
                f"http://127.0.0.1:{port}/ws",
                headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                # 1. Send text clipboard from client -> must populate BOTH CLIPBOARD and PRIMARY
                await ws.send_str("c,voxl-mac-paste")
                assert wait_selection("CLIPBOARD", "voxl-mac-paste") == "voxl-mac-paste"
                assert wait_selection("PRIMARY", "voxl-mac-paste") == "voxl-mac-paste"

                # 2. Foreign client steals PRIMARY ("stale-primary"); CLIPBOARD must stay "voxl-mac-paste"
                fp = ForeignOwner("PRIMARY", "stale-primary")
                assert wait_selection("PRIMARY", "stale-primary") == "stale-primary"
                assert wait_selection("CLIPBOARD", "voxl-mac-paste") == "voxl-mac-paste"

                # 3. Repeat paste of identical text re-claims PRIMARY
                await ws.send_str("c,voxl-mac-paste")
                assert wait_selection("PRIMARY", "voxl-mac-paste") == "voxl-mac-paste"
                assert wait_selection("CLIPBOARD", "voxl-mac-paste") == "voxl-mac-paste"

                # 4. Foreign client owns CLIPBOARD ("foreign-rich") -> voxl sees it via XFixes;
                #    echoing "foreign-rich" re-claims PRIMARY without taking CLIPBOARD away.
                fc = ForeignOwner("CLIPBOARD", "foreign-rich")
                assert wait_selection("CLIPBOARD", "foreign-rich") == "foreign-rich"
                # Wait until voxl's XFixes monitor publishes the remote copy over WS.
                deadline = time.monotonic() + 3.0
                got_clip = False
                while time.monotonic() < deadline and not got_clip:
                    msg = await ws.receive(timeout=max(0.1, deadline - time.monotonic()))
                    if msg.type == aiohttp.WSMsgType.TEXT and '"foreign-rich"' in msg.data:
                        got_clip = True
                assert got_clip, "voxl did not publish foreign CLIPBOARD over WS"
                await ws.send_str("c,foreign-rich")
                assert wait_selection("PRIMARY", "foreign-rich") == "foreign-rich"
                chk = display.Display(disp)
                try:
                    assert chk.get_selection_owner(chk.get_atom("CLIPBOARD")).id == fc.win_id
                finally:
                    chk.close()
                print("OK voxl WS CLIPBOARD/PRIMARY")
    finally:
        if fp is not None:
            fp.close()
        if fc is not None:
            fc.close()

asyncio.run(main())
""",
        user=None,
    )
    assert probe.returncode == 0 and "OK voxl WS CLIPBOARD/PRIMARY" in probe.stdout, (
        f"voxl clipboard probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"
    )
