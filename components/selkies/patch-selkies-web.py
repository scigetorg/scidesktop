#!/usr/bin/env python3
"""Patch Selkies 2.2.1's web client and X11 clipboard monitor for scidesktop.

1. Full-bleed HiDPI displays wider than 4080 physical pixels:
   In selkies 2.2.1's web client (selkies-core.js), HiDPI mode multiplies CSS
   viewport dimensions by window.devicePixelRatio and then independently clamps
   each axis to 4080 px (H.264/WebCodecs ceiling). On a 5K Retina or ultrawide
   HiDPI display (e.g. 2560x1327 CSS @ 2x = 5120x2654), clamping width to 4080
   while leaving height at 2654 shrinks the canvas CSS width to 2040px and
   centers it with black pillarbox bars on both sides. Cap the stream density
   proportionally to min(dpr, 4080/vw, 4080/vh) instead.

2. Reliable macOS copy/paste (Cmd+V into terminals and GUI apps across Safari,
   Firefox, and Chrome):
   - Installs mac-clipboard-shim.js into selkies_web/ and loads it from
     index.html before selkies-core.js.
   - Adds minimal hooks in selkies-core.js's shared fn() clipboard interceptor
     and allows explicit force-sends through bi() (WebRTC) and vc() (WebSocket).
   - Extends selkies/input_handler.py's _X11ClipboardMonitor with
     offer_primary() so an explicit Cmd+V whose text echoes CLIPBOARD leaves
     CLIPBOARD's owner untouched (preserving rich HTML / file-manager cuts)
     while re-claiming PRIMARY for Shift+Insert in VTE terminals.
"""
import pathlib
import shutil
import selkies

SELKIES_DIR = pathlib.Path(selkies.__file__).parent
WEB_DIR = SELKIES_DIR / "selkies_web"
CORE_JS = WEB_DIR / "selkies-core.js"
INDEX_HTML = WEB_DIR / "index.html"
INPUT_HANDLER_PY = SELKIES_DIR / "input_handler.py"
SHIM_SRC = pathlib.Path(__file__).resolve().parent / "mac-clipboard-shim.js"
SHIM_DST = WEB_DIR / "mac-clipboard-shim.js"

DENSITY_MARKER = "__scidesktopCapDensity"
CLIPBOARD_JS_MARKER = "__scidesktopMacClipboard"
INDEX_MARKER = "mac-clipboard-shim.js"
INPUT_HANDLER_MARKER = "def offer_primary("

HELPER = (
    "function __scidesktopCapDensity(d){"
    "let el=document.querySelector(`.video-container`),"
    "rect=el?el.getBoundingClientRect():null,"
    "w=rect&&rect.width>0?rect.width:(document.body?document.body.offsetWidth:window.innerWidth),"
    "h=rect&&rect.height>0?rect.height:(document.body?document.body.offsetHeight:window.innerHeight);"
    "if(w>0&&h>0){"
    "let cap=Math.floor(Math.min(4080/Math.ceil(w),4080/Math.ceil(h))*1e6)/1e6;"
    "if(cap>0&&cap<d)return cap;"
    "}"
    "return d;"
    "}"
)

DENSITY_PATCHES = [
    (
        "Rt",
        "function Rt({useCssScaling:e,localScale:t,manual:n,displayId:r,layouts:i,shared:a,wayland:o}){"
        "let s=window.devicePixelRatio||1,c=e&&!n?s/(Number.isFinite(t)&&t>0?t:1):s;"
        "if(o||a||n||!r||r===`primary`)return c;"
        "let l=Number(i&&i.primary&&i.primary.scale);"
        "return!(l>0)||l>=c?c:Math.round(l*100)/100}",
        HELPER
        + "function Rt({useCssScaling:e,localScale:t,manual:n,displayId:r,layouts:i,shared:a,wayland:o}){"
        "let s=window.devicePixelRatio||1,c=e&&!n?s/(Number.isFinite(t)&&t>0?t:1):s;"
        "if(!n&&!a)c=__scidesktopCapDensity(c);"
        "if(o||a||n||!r||r===`primary`)return c;"
        "let l=Number(i&&i.primary&&i.primary.scale);"
        "return!(l>0)||l>=c?c:Math.round(l*100)/100}",
    ),
    (
        "Vt",
        "function Vt(){let e=window.devicePixelRatio||1;return H(Math.round(e*4)*24)}",
        "function Vt(){let e=__scidesktopCapDensity(window.devicePixelRatio||1);return H(Math.round(e*4)*24)}",
    ),
    (
        "ws_handleResize",
        "let a=4080;n*i>a&&(n=Math.floor(a/i),n=Q(n)),r*i>a&&(r=Math.floor(a/i),r=Q(r)),"
        "n<=0||r<=0?console.warn(`handleResizeUI: Calculated invalid dimensions (${n}x${r}). Skipping resize send.`):"
        "(fs(),window.streamResolutionDiverged=!1,rs(n,r),os(n,r))",
        "let a=4080;(n*i>a||r*i>a)&&(i=Math.min(i,Math.floor(Math.min(a/Math.max(n,1),a/Math.max(r,1))*1e6)/1e6),"
        "Xt=i,e&&e.setStreamDensity&&e.setStreamDensity(i)),"
        "un(`window resize`)&&Qo(`window resize`),"
        "n<=0||r<=0?console.warn(`handleResizeUI: Calculated invalid dimensions (${n}x${r}). Skipping resize send.`):"
        "(fs(),window.streamResolutionDiverged=!1,rs(n,r),os(n,r))",
    ),
    (
        "webrtc_Or",
        "re[0]*e>4080&&(re[0]=Math.floor(4080/e)),re[1]*e>4080&&(re[1]=Math.floor(4080/e)),Cr(re[0],re[1]),G(re[0],re[1])",
        "(re[0]*e>4080||re[1]*e>4080)&&(e=Math.min(e,Math.floor(Math.min(4080/Math.max(re[0],1),4080/Math.max(re[1],1))*1e6)/1e6),"
        "z=e,A&&A.setStreamDensity&&A.setStreamDensity(e)),"
        "_r(`window resize`)&&gr(),Cr(re[0],re[1]),G(re[0],re[1])",
    ),
]

CLIPBOARD_JS_PATCHES = [
    (
        "fn_d",
        "function d(){let e=document.activeElement;return!(!e||e.id===`overlayInput`||e.tagName!==`INPUT`&&e.tagName!==`TEXTAREA`&&e.tagName!==`SELECT`&&!e.isContentEditable)}",
        "function d(){let e=document.activeElement;return!(!e||e.id===`overlayInput`||e.id===`scidesktopMacPasteTarget`||e.tagName!==`INPUT`&&e.tagName!==`TEXTAREA`&&e.tagName!==`SELECT`&&!e.isContentEditable)}",
    ),
    (
        "fn_sig",
        "function fn({isChromium:e,clipboardSync:t,sendClipboardData:n,canSync:r,canRead:i,canWrite:a,binaryEnabled:o,getSendInFlight:s,getDeferredWriteLanding:c,hasPendingServerWrite:l,readLocalClipboard:u}){",
        "function fn({isChromium:e,clipboardSync:t,sendClipboardData:n,canSync:r,canRead:i,canWrite:a,binaryEnabled:o,getSendInFlight:s,getDeferredWriteLanding:c,hasPendingServerWrite:l,readLocalClipboard:u}){"
        "let __sc_cs=t,__sc_send=n,__sc_sync=r,__sc_read=i,__sc_bin=o,__sc_land=c,__sc_pend=l;",
    ),
    (
        "fn_v",
        "function v(t){if(t.__selkiesClipReplay)return;let n=p&&t.type===`keyup`&&" "t" "e.includes(t.code);",
        "function v(t){if(t.__selkiesClipReplay)return;"
        "if(window.__scidesktopMacClipboard&&window.__scidesktopMacClipboard.onKeyEvent(t,"
        "{clipboardSync:__sc_cs,sendClipboardData:__sc_send,canSync:__sc_sync,canRead:__sc_read,"
        "binaryEnabled:__sc_bin,getDeferredWriteLanding:__sc_land,hasPendingServerWrite:__sc_pend}))return;"
        "let n=p&&t.type===`keyup`&&" "t" "e.includes(t.code);",
    ),
    (
        "fn_re",
        "function re(e){if(h=performance.now(),!r()||!i()||d()||(e.preventDefault(),l&&l()))return;",
        "function re(e){if(e&&e.target&&e.target.id===`scidesktopMacPasteTarget`)return;if(h=performance.now(),!r()||!i()||d()||(e.preventDefault(),l&&l()))return;",
    ),
    (
        "fn_ae",
        "function ae(){window.removeEventListener(`keydown`,v,!0),window.removeEventListener(`keyup`,v,!0),e||(window.removeEventListener(`keydown`,ne,!0),window.removeEventListener(`paste`,re,!0))}",
        "function ae(){window.__scidesktopMacClipboard&&window.__scidesktopMacClipboard.reset(),window.removeEventListener(`keydown`,v,!0),window.removeEventListener(`keyup`,v,!0),e||(window.removeEventListener(`keydown`,ne,!0),window.removeEventListener(`paste`,re,!0))}",
    ),
    (
        "bi_force",
        "async function bi(e,t=`text/plain`,n=null){let r=(e,t)=>{n&&n(e,t)};if(e==null){r(`nothing to send`,`clipboardSkipNoImage`);return}if(ee!==`enabled`||window.clipboard_enabled===void 0){r(`the session has not reported its clipboard policy yet`,`clipboardSkipNotConnected`);return}if(!window.clipboard_enabled){r(`the server has the clipboard turned off`,`clipboardSkipDisabled`);return}if(!" "t" "e){r(`the client-to-session clipboard is turned off`,`clipboardSkipInDisabled`);return}if(!k||!k.dataChannelOpen()){r(`not connected`,`clipboardSkipNotConnected`);return}let i=e instanceof ArrayBuffer||e instanceof Uint8Array,a;i?a=e instanceof Uint8Array?e:new Uint8Array(e):(a=new TextEncoder().encode(e),t=`text/plain`);let o=e;if(i)try{let{byteLength:e,hash:t}=await vt.hashBytes(a.slice().buffer);o=Wt(e,t)}catch{}if(!wt.shouldSend(o,t))",
        "async function bi(e,t=`text/plain`,n=null,f=!1){let r=(e,t)=>{n&&n(e,t)};if(e==null){r(`nothing to send`,`clipboardSkipNoImage`);return}if(ee!==`enabled`||window.clipboard_enabled===void 0){r(`the session has not reported its clipboard policy yet`,`clipboardSkipNotConnected`);return}if(!window.clipboard_enabled){r(`the server has the clipboard turned off`,`clipboardSkipDisabled`);return}if(!" "t" "e){r(`the client-to-session clipboard is turned off`,`clipboardSkipInDisabled`);return}if(!k||!k.dataChannelOpen()){r(`not connected`,`clipboardSkipNotConnected`);return}let i=e instanceof ArrayBuffer||e instanceof Uint8Array,a;i?a=e instanceof Uint8Array?e:new Uint8Array(e):(a=new TextEncoder().encode(e),t=`text/plain`);let o=e;if(i)try{let{byteLength:e,hash:t}=await vt.hashBytes(a.slice().buffer);o=Wt(e,t)}catch{}if(!f&&!wt.shouldSend(o,t))",
    ),
    (
        "vc_force",
        "async function vc(e,t=`text/plain`,n=null){let r=(e,t)=>{n&&n(e,t)};if(window.clipboard_enabled===void 0){r(`the session has not reported its clipboard policy yet`,`clipboardSkipNotConnected`);return}if(!window.clipboard_enabled){r(`the server has the clipboard turned off`,`clipboardSkipDisabled`);return}if(!_n){r(`the client-to-session clipboard is turned off`,`clipboardSkipInDisabled`);return}if(!u||u.readyState!==WebSocket.OPEN){console.warn(`Cannot send clipboard data: WebSocket is not open.`),r(`not connected`,`clipboardSkipNotConnected`);return}let i=e instanceof ArrayBuffer||e instanceof Uint8Array,a;i?a=new Uint8Array(e):(a=new TextEncoder().encode(e),t=`text/plain`);let o=e;if(i)try{let{byteLength:e,hash:t}=await Un.hashBytes(a.slice().buffer);o=Wt(e,t)}catch{}if(!qn.shouldSend(o,t))",
        "async function vc(e,t=`text/plain`,n=null,f=!1){let r=(e,t)=>{n&&n(e,t)};if(window.clipboard_enabled===void 0){r(`the session has not reported its clipboard policy yet`,`clipboardSkipNotConnected`);return}if(!window.clipboard_enabled){r(`the server has the clipboard turned off`,`clipboardSkipDisabled`);return}if(!_n){r(`the client-to-session clipboard is turned off`,`clipboardSkipInDisabled`);return}if(!u||u.readyState!==WebSocket.OPEN){console.warn(`Cannot send clipboard data: WebSocket is not open.`),r(`not connected`,`clipboardSkipNotConnected`);return}let i=e instanceof ArrayBuffer||e instanceof Uint8Array,a;i?a=new Uint8Array(e):(a=new TextEncoder().encode(e),t=`text/plain`);let o=e;if(i)try{let{byteLength:e,hash:t}=await Un.hashBytes(a.slice().buffer);o=Wt(e,t)}catch{}if(!f&&!qn.shouldSend(o,t))",
    ),
    (
        "webrtc_fn_send",
        "hi=fn({isChromium:Ct,clipboardSync:wt,sendClipboardData:(e,t)=>bi(e,t),",
        "hi=fn({isChromium:Ct,clipboardSync:wt,sendClipboardData:(e,t,n,r)=>bi(e,t,n,r),",
    ),
    (
        "ws_fn_send",
        "fn({isChromium:Kn,clipboardSync:qn,sendClipboardData:(e,t)=>vc(e,t),",
        "fn({isChromium:Kn,clipboardSync:qn,sendClipboardData:(e,t,n,r)=>vc(e,t,n,r),",
    ),
]

INDEX_PATCHES = [
    (
        "index_shim_script",
        '<script type="module" src="selkies-core.js"></script>',
        '<script src="mac-clipboard-shim.js"></script><script type="module" src="selkies-core.js"></script>',
    ),
]

INPUT_HANDLER_PATCHES = [
    (
        "x11_monitor_init_primary",
        "        self._own_offers: list = []\n"
        "        self._pending_own = None\n"
        "        self._own_done = threading.Event()\n"
        "        self._own_ok = False\n"
        "        self._own_clipboard = False\n",
        "        self._own_offers: list = []\n"
        "        self._own_primary_offers: list = []\n"
        "        self._pending_own = None\n"
        "        self._own_done = threading.Event()\n"
        "        self._own_ok = False\n"
        "        self._pending_primary_own = None\n"
        "        self._primary_own_done = threading.Event()\n"
        "        self._primary_own_ok = False\n"
        "        self._own_clipboard = False\n",
    ),
    (
        "x11_monitor_event_loop_primary",
        "                own = self._pending_own\n"
        "                if own is not None:\n"
        "                    self._pending_own = None\n"
        "                    self._take_ownership(own)\n",
        "                own = self._pending_own\n"
        "                if own is not None:\n"
        "                    self._pending_own = None\n"
        "                    self._take_ownership(own)\n"
        "                pown = self._pending_primary_own\n"
        "                if pown is not None:\n"
        "                    self._pending_primary_own = None\n"
        "                    self._take_primary_ownership(pown)\n",
    ),
    (
        "x11_monitor_selection_clear",
        "        elif ev.type == X.SelectionClear:\n"
        "            if ev.atom == self._clipboard:\n"
        "                self._own_clipboard = False\n"
        "            try:\n"
        "                owners = (self._d.get_selection_owner(self._clipboard),\n"
        "                          self._d.get_selection_owner(self._primary))\n"
        "                if any(getattr(o, 'id', o) == self._win.id for o in owners):\n"
        "                    return\n"
        "            except Exception:\n"
        "                pass\n"
        "            self._own_offers = []\n",
        "        elif ev.type == X.SelectionClear:\n"
        "            try:\n"
        "                clip_owner = self._d.get_selection_owner(self._clipboard)\n"
        "                prim_owner = self._d.get_selection_owner(self._primary)\n"
        "                owns_clip = getattr(clip_owner, 'id', clip_owner) == self._win.id\n"
        "                owns_prim = getattr(prim_owner, 'id', prim_owner) == self._win.id\n"
        "            except Exception:\n"
        "                owns_clip = False\n"
        "                owns_prim = False\n"
        "            self._own_clipboard = owns_clip\n"
        "            if not owns_clip:\n"
        "                self._own_offers = []\n"
        "            if not owns_prim:\n"
        "                self._own_primary_offers = []\n",
    ),
    (
        "x11_monitor_take_ownership",
        "    def _take_ownership(self, offers: list) -> None:\n"
        "        \"\"\"On the event thread: stage the offers and claim CLIPBOARD + PRIMARY.\"\"\"\n"
        "        try:\n"
        "            self._own_offers = offers\n"
        "            self._win.set_selection_owner(self._clipboard, X.CurrentTime)\n"
        "            self._win.set_selection_owner(self._primary, X.CurrentTime)\n"
        "            self._d.flush()\n"
        "            owner = self._d.get_selection_owner(self._clipboard)\n"
        "            self._own_ok = (getattr(owner, 'id', owner) == self._win.id)\n"
        "        except Exception:\n"
        "            self._own_ok = False\n"
        "        self._own_clipboard = self._own_ok\n"
        "        self._own_done.set()\n",
        "    def _take_ownership(self, offers: list) -> None:\n"
        "        \"\"\"On the event thread: stage the offers and claim CLIPBOARD + PRIMARY.\"\"\"\n"
        "        try:\n"
        "            self._own_offers = offers\n"
        "            self._own_primary_offers = offers\n"
        "            self._win.set_selection_owner(self._clipboard, X.CurrentTime)\n"
        "            self._win.set_selection_owner(self._primary, X.CurrentTime)\n"
        "            self._d.flush()\n"
        "            owner = self._d.get_selection_owner(self._clipboard)\n"
        "            self._own_ok = (getattr(owner, 'id', owner) == self._win.id)\n"
        "        except Exception:\n"
        "            self._own_ok = False\n"
        "        self._own_clipboard = self._own_ok\n"
        "        self._own_done.set()\n"
        "\n"
        "    def _take_primary_ownership(self, offers: list) -> None:\n"
        "        \"\"\"On the event thread: claim PRIMARY only without disturbing CLIPBOARD.\"\"\"\n"
        "        try:\n"
        "            self._own_primary_offers = offers\n"
        "            self._win.set_selection_owner(self._primary, X.CurrentTime)\n"
        "            self._d.flush()\n"
        "            owner = self._d.get_selection_owner(self._primary)\n"
        "            self._primary_own_ok = (getattr(owner, 'id', owner) == self._win.id)\n"
        "        except Exception:\n"
        "            self._primary_own_ok = False\n"
        "        self._primary_own_done.set()\n",
    ),
    (
        "x11_monitor_serve_selection",
        "            requestor = ev.requestor\n"
        "            offers = self._own_offers\n",
        "            requestor = ev.requestor\n"
        "            offers = self._own_primary_offers if ev.selection == self._primary else self._own_offers\n",
    ),
    (
        "x11_monitor_offer_primary",
        "            return self._own_ok\n"
        "\n"
        "    async def wait_change(self, timeout: float) -> bool:\n",
        "            return self._own_ok\n"
        "\n"
        "    def offer_primary(self, text: Union[str, bytes]) -> bool:\n"
        "        \"\"\"Blocking (call via executor): claim PRIMARY only for plain text.\"\"\"\n"
        "        if not text:\n"
        "            return False\n"
        "        payload = text if isinstance(text, bytes) else text.encode('utf-8')\n"
        "        offers = [(atom, payload) for atom in self._text_alias_atoms]\n"
        "        self._abort_read.set()\n"
        "        with self._read_lock:\n"
        "            self._abort_read.clear()\n"
        "            self._primary_own_done.clear()\n"
        "            self._primary_own_ok = False\n"
        "            self._pending_primary_own = offers\n"
        "            os.write(self._cmd_w, b'p')\n"
        "            if not self._primary_own_done.wait(self._READ_TIMEOUT_S):\n"
        "                self._pending_primary_own = None\n"
        "                return False\n"
        "            return self._primary_own_ok\n"
        "\n"
        "    async def wait_change(self, timeout: float) -> bool:\n",
    ),
    (
        "write_clipboard_echo_primary",
        "        if self._echoes_session_clipboard(data, mime_type, flavours):\n"
        "            logger_webrtc_input.debug(\"A client sent back what the session clipboard holds; left to its owner.\")\n"
        "            return True\n",
        "        if self._echoes_session_clipboard(data, mime_type, flavours):\n"
        "            logger_webrtc_input.debug(\"A client sent back what the session clipboard holds; left to its owner.\")\n"
        "            if not self.is_wayland:\n"
        "                echo_text = (next((p for m, p in flavours if m == 'text/plain'), None)\n"
        "                             if flavours else (data if mime_type == 'text/plain' else None))\n"
        "                if echo_text:\n"
        "                    monitor = await self._ensure_x11_clipboard_monitor_async()\n"
        "                    if monitor is not None:\n"
        "                        try:\n"
        "                            await asyncio.get_running_loop().run_in_executor(\n"
        "                                None, monitor.offer_primary, echo_text)\n"
        "                        except Exception as e:\n"
        "                            logger_webrtc_input.warning(f\"X11 PRIMARY re-claim failed: {e}\")\n"
        "            return True\n",
    ),
]


def apply_patches(path: pathlib.Path, marker: str, patches: list[tuple[str, str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    if marker in text:
        return
    for name, old, new in patches:
        count = text.count(old)
        if count != 1:
            raise SystemExit(
                f"patch-selkies-web: anchor {name!r} matched {count} times in {path} (expected 1)"
            )
        text = text.replace(old, new, 1)
    if marker not in text:
        raise SystemExit(f"patch-selkies-web: expected marker {marker!r} missing after patching {path}")
    path.write_text(text, encoding="utf-8")


def main() -> None:
    if not SHIM_SRC.is_file():
        raise SystemExit(f"patch-selkies-web: missing {SHIM_SRC}")
    apply_patches(CORE_JS, DENSITY_MARKER, DENSITY_PATCHES)
    apply_patches(CORE_JS, CLIPBOARD_JS_MARKER, CLIPBOARD_JS_PATCHES)
    shutil.copyfile(SHIM_SRC, SHIM_DST)
    apply_patches(INDEX_HTML, INDEX_MARKER, INDEX_PATCHES)
    apply_patches(INPUT_HANDLER_PY, INPUT_HANDLER_MARKER, INPUT_HANDLER_PATCHES)


if __name__ == "__main__":
    main()
