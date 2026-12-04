"""macOS clipboard shim and X11 PRIMARY/CLIPBOARD handling in components/selkies."""
import pytest
from harness.probes import http
from harness.session import Session

BASE_URL = "/user/selkies-clip/"


@pytest.fixture(scope="module")
def selkies_clip_session(ref):
    s = Session(ref, shm_size="2g", base_url=BASE_URL, env={"JUPYTERHUB_SERVICE_PREFIX": BASE_URL})
    try:
        yield s.run(timeout=120)
    finally:
        s.remove()


def test_selkies_serves_mac_clipboard_shim(selkies_clip_session):
    code, html = http(selkies_clip_session, "/desktop/", "-L", timeout=60, user=None)
    assert code == "200" and "mac-clipboard-shim.js" in html, f"/desktop/: HTTP {code}: {html[:300]}"
    code, js = http(selkies_clip_session, "/desktop/mac-clipboard-shim.js", "-L", timeout=30, user=None)
    assert code == "200" and "__scidesktopMacClipboard" in js, (
        f"/desktop/mac-clipboard-shim.js: HTTP {code}: {js[:300]}"
    )


def test_selkies_x11_offer_primary_preserves_clipboard_owner(selkies_clip_session):
    """offer_primary() re-claims PRIMARY after terminal highlighting steals it,
    without taking CLIPBOARD away from its existing owner (e.g. Thunar cut or
    remote browser copy)."""
    code, _ = http(selkies_clip_session, "/desktop/", "-L", timeout=60, user=None)
    assert code == "200"

    probe = selkies_clip_session.exec(
        "/opt/selkies/bin/python", "-c",
        r"""
import os, sys, threading, time
import selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, display
from Xlib.protocol import event as xevent
from selkies.input_handler import _X11ClipboardMonitor

os.environ["DISPLAY"] = ":20"

def read_selection(sel_name):
    d = display.Display(":20")
    try:
        win = d.screen().root.create_window(0, 0, 1, 1, 0, d.screen().root_depth,
                                            window_class=X.InputOutput,
                                            event_mask=X.PropertyChangeMask)
        sel = d.get_atom(sel_name)
        utf8 = d.get_atom("UTF8_STRING")
        prop = d.get_atom("TEST_READ_CLIP")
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

class ForeignOwner:
    def __init__(self, sel_name, text):
        self._d = display.Display(":20")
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
        assert self._d.get_selection_owner(self._sel).id == self._win.id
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

def wait_selection(sel_name, expected, timeout=3.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = read_selection(sel_name)
        if last == expected:
            return last
        time.sleep(0.02)
    raise AssertionError(f"{sel_name}: expected {expected!r}, got {last!r}")

mon = _X11ClipboardMonitor(":20")
foreign_prim = None
foreign_clip = None
try:
    # 1. Full offer sets both CLIPBOARD and PRIMARY
    assert mon.offer([("text/plain", "alpha")]), "offer() failed"
    assert wait_selection("CLIPBOARD", "alpha") == "alpha"
    assert wait_selection("PRIMARY", "alpha") == "alpha"

    # 2. Terminal selection steals PRIMARY ("beta"); CLIPBOARD must remain "alpha"
    foreign_prim = ForeignOwner("PRIMARY", "beta")
    assert wait_selection("PRIMARY", "beta") == "beta"
    assert wait_selection("CLIPBOARD", "alpha") == "alpha"

    # 3. offer_primary("alpha") re-claims PRIMARY without disturbing CLIPBOARD
    assert mon.offer_primary("alpha"), "offer_primary() failed"
    assert wait_selection("PRIMARY", "alpha") == "alpha"
    assert wait_selection("CLIPBOARD", "alpha") == "alpha"

    # 4. Foreign app owns CLIPBOARD ("gamma"); offer_primary("gamma") claims PRIMARY
    #    while leaving the foreign app as CLIPBOARD owner (preserving rich flavours/cuts)
    foreign_clip = ForeignOwner("CLIPBOARD", "gamma")
    assert wait_selection("CLIPBOARD", "gamma") == "gamma"
    assert mon.offer_primary("gamma"), "offer_primary() failed with foreign CLIPBOARD"
    assert wait_selection("PRIMARY", "gamma") == "gamma"
    assert wait_selection("CLIPBOARD", "gamma") == "gamma"
    chk = display.Display(":20")
    try:
        assert chk.get_selection_owner(chk.get_atom("CLIPBOARD")).id == foreign_clip.win_id
    finally:
        chk.close()
    print("OK selkies X11 PRIMARY/CLIPBOARD")
finally:
    if foreign_prim:
        foreign_prim.close()
    if foreign_clip:
        foreign_clip.close()
    mon.close()
""",
        user=None,
    )
    assert probe.returncode == 0 and "OK selkies X11 PRIMARY/CLIPBOARD" in probe.stdout, (
        f"selkies clipboard probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"
    )


def test_selkies_write_clipboard_echo_reclaims_primary(selkies_clip_session):
    """Exercise Selkies' actual patched WebRTCInput.write_clipboard() echo
    branch: pushing text that echoes CLIPBOARD re-claims PRIMARY while leaving
    the existing CLIPBOARD owner untouched."""
    code, _ = http(selkies_clip_session, "/desktop/", "-L", timeout=60, user=None)
    assert code == "200"

    probe = selkies_clip_session.exec(
        "/opt/selkies/bin/python", "-c",
        r"""
import asyncio, os, sys, threading, time
import selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, display
from Xlib.protocol import event as xevent
from selkies.input_handler import WebRTCInput

os.environ["DISPLAY"] = ":20"

def read_selection(sel_name):
    d = display.Display(":20")
    try:
        win = d.screen().root.create_window(0, 0, 1, 1, 0, d.screen().root_depth,
                                            window_class=X.InputOutput,
                                            event_mask=X.PropertyChangeMask)
        sel = d.get_atom(sel_name)
        utf8 = d.get_atom("UTF8_STRING")
        prop = d.get_atom("TEST_WC_READ")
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
        self._d = display.Display(":20")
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
    inp = WebRTCInput(None, enable_clipboard="true", is_wayland=False)
    foreign_prim = None
    foreign_clip = None
    try:
        # 1. Push "alpha" through write_clipboard() -> sets CLIPBOARD + PRIMARY
        assert await inp.write_clipboard("alpha")
        assert wait_selection("CLIPBOARD", "alpha") == "alpha"
        assert wait_selection("PRIMARY", "alpha") == "alpha"

        # 2. Foreign owner steals PRIMARY ("beta"); pushing "alpha" again hits
        #    _echoes_session_clipboard and must re-claim PRIMARY via offer_primary()
        foreign_prim = ForeignOwner("PRIMARY", "beta")
        assert wait_selection("PRIMARY", "beta") == "beta"
        assert await inp.write_clipboard("alpha")
        assert wait_selection("PRIMARY", "alpha") == "alpha"
        assert wait_selection("CLIPBOARD", "alpha") == "alpha"

        # 3. Foreign owner owns CLIPBOARD ("gamma") as session baseline; echoing
        #    "gamma" through write_clipboard() re-claims PRIMARY while leaving the
        #    foreign owner in charge of CLIPBOARD.
        foreign_clip = ForeignOwner("CLIPBOARD", "gamma")
        assert wait_selection("CLIPBOARD", "gamma") == "gamma"
        inp._clipboard_last_bytes = b"gamma"
        inp._clipboard_last_mime = "text/plain"
        assert await inp.write_clipboard("gamma")
        assert wait_selection("PRIMARY", "gamma") == "gamma"
        chk = display.Display(":20")
        try:
            assert chk.get_selection_owner(chk.get_atom("CLIPBOARD")).id == foreign_clip.win_id
        finally:
            chk.close()
        print("OK selkies write_clipboard echo path")
    finally:
        if foreign_prim:
            foreign_prim.close()
        if foreign_clip:
            foreign_clip.close()
        if inp._x11_clipboard_monitor is not None:
            inp._x11_clipboard_monitor.close()

asyncio.run(main())
""",
        user=None,
    )
    assert probe.returncode == 0 and "OK selkies write_clipboard echo path" in probe.stdout, (
        f"selkies write_clipboard echo probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"
    )


def test_selkies_shift_insert_pastes_into_xfce4_terminal(selkies_clip_session):
    """End-to-end: after PRIMARY is stolen, offer_primary() + Shift+Insert
    pastes the expected text into a real xfce4-terminal."""
    code, _ = http(selkies_clip_session, "/desktop/", "-L", timeout=60, user=None)
    assert code == "200"

    probe = selkies_clip_session.exec(
        "/opt/selkies/bin/python", "-c",
        r"""
import os, subprocess, sys, threading, time
import selkies
sys.path.insert(0, os.path.dirname(selkies.__file__))
from Xlib import X, XK, display
from Xlib.ext import xtest
from Xlib.protocol import event as xevent
from selkies.input_handler import _X11ClipboardMonitor

os.environ["DISPLAY"] = ":20"
out_path = "/tmp/selkies-mac-paste-test.txt"
if os.path.exists(out_path):
    os.unlink(out_path)

d = display.Display(":20")
mon = _X11ClipboardMonitor(":20")
term = None
foreign_d = None
stop_foreign = False
try:
    # 1. Start a real xfce4-terminal that captures one line of input
    term = subprocess.Popen(
        ["xfce4-terminal", "--disable-server", "--title=PasteTest",
         "-e", f"bash -c 'read -r line; printf \"%s\" \"$line\" > {out_path}'"],
        env={**os.environ, "DISPLAY": ":20"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    net_active = d.get_atom("_NET_ACTIVE_WINDOW")
    net_clients = d.get_atom("_NET_CLIENT_LIST")
    wm_name = d.get_atom("_NET_WM_NAME")
    target_win = None
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline and target_win is None:
        prop = d.screen().root.get_full_property(net_clients, X.AnyPropertyType)
        for wid in (prop.value if prop else []):
            w = d.create_resource_object("window", wid)
            try:
                nm = w.get_full_property(wm_name, X.AnyPropertyType)
                s = nm.value.decode("utf-8", "replace") if nm and isinstance(nm.value, bytes) else ""
                if "PasteTest" in s:
                    target_win = w
                    break
            except Exception:
                pass
        time.sleep(0.1)
    assert target_win is not None, "xfce4-terminal window did not appear"
    target_win.set_input_focus(X.RevertToParent, X.CurrentTime)
    d.flush()
    time.sleep(0.4)

    # 2. Offer text, then steal PRIMARY with wrong text, then re-claim via offer_primary()
    assert mon.offer([("text/plain", "hello-from-mac")])
    foreign_d = display.Display(":20")
    fwin = foreign_d.screen().root.create_window(0, 0, 1, 1, 0, foreign_d.screen().root_depth,
                                                 window_class=X.InputOutput)
    fwin.set_selection_owner(foreign_d.get_atom("PRIMARY"), X.CurrentTime)
    foreign_d.flush()
    time.sleep(0.05)

    assert mon.offer_primary("hello-from-mac")
    time.sleep(0.05)

    # 3. Synthesize Shift+Insert + Return via XTEST (matching mac-clipboard-shim.js)
    shift_kc = d.keysym_to_keycode(XK.XK_Shift_L)
    ins_kc = d.keysym_to_keycode(XK.XK_Insert)
    ret_kc = d.keysym_to_keycode(XK.XK_Return)
    assert shift_kc and ins_kc and ret_kc
    xtest.fake_input(d, X.KeyPress, shift_kc)
    xtest.fake_input(d, X.KeyPress, ins_kc)
    xtest.fake_input(d, X.KeyRelease, ins_kc)
    xtest.fake_input(d, X.KeyRelease, shift_kc)
    d.sync()
    time.sleep(0.2)
    xtest.fake_input(d, X.KeyPress, ret_kc)
    xtest.fake_input(d, X.KeyRelease, ret_kc)
    d.sync()

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and not os.path.exists(out_path):
        time.sleep(0.1)
    assert os.path.exists(out_path), "xfce4-terminal did not write pasted output"
    got = open(out_path).read()
    assert got == "hello-from-mac", f"expected 'hello-from-mac', got {got!r}"
    print("OK xfce4-terminal Shift+Insert pasted:", got)
finally:
    if term is not None:
        term.terminate()
        try:
            term.wait(timeout=3)
        except Exception:
            term.kill()
    if foreign_d is not None:
        foreign_d.close()
    mon.close()
    d.close()
""",
        user=None,
    )
    assert probe.returncode == 0 and "OK xfce4-terminal Shift+Insert pasted: hello-from-mac" in probe.stdout, (
        f"xfce4-terminal paste probe failed: rc={probe.returncode} out={probe.stdout} err={probe.stderr}"
    )

