#!/usr/bin/env node
/**
 * Unit tests for components/selkies/mac-clipboard-shim.js.
 *
 * Exercises every macOS copy/paste edge case without needing a browser:
 *  - Mac Cmd+V -> hidden textarea focus -> paste event -> force-send -> Shift+Insert
 *  - Modifier balancing: MetaLeft held as XK_Alt_L / XK_Control_L / XK_Super_L
 *    is released around Shift+Insert and re-pressed only if still in _keyDownList
 *  - Repeated identical text paste after PRIMARY was stolen (force === true)
 *  - Two rapid Cmd+V presses (preserves savedFocus, serializes sends)
 *  - Image-only paste -> binary send with force=true -> self-contained Ctrl+V;
 *    early Meta release during async arrayBuffer() does not re-press Meta
 *  - Mixed text + image precedence (non-empty text wins; whitespace + image -> image)
 *  - Pending remote-to-local write (hasPendingServerWrite() === true) preserves
 *    newer remote text without reading stale local clipboard
 *  - Send skip / failure (e.g. clipboardSkipNotConnected) injects NO keys
 *  - Blur / reset() in flight injects NO keys and restores focus safely
 *  - Visible editable input/textarea (e.g. sidebar clipboard box) is untouched
 *  - Non-Mac platforms and iPadOS (MacIntel + maxTouchPoints > 1) are no-ops
 *  - Cmd+Shift+V and real Control+V are untouched
 *  - Dvorak (key:'v', code:'Period') and non-Latin (key:'м', code:'KeyV') match
 *  - Intercepted KeyV keyup is swallowed cleanly
 */
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SHIM_PATH = path.resolve(__dirname, "../components/selkies/mac-clipboard-shim.js");

function makeDom({ platform = "MacIntel", userAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)", maxTouchPoints = 0 } = {}) {
  const winListeners = new Map();
  const docListeners = new Map();
  const elementsById = new Map();

  function addListener(map, type, fn) {
    if (!map.has(type)) map.set(type, []);
    map.get(type).push(fn);
  }
  function removeListener(map, type, fn) {
    const list = map.get(type);
    if (!list) return;
    const idx = list.indexOf(fn);
    if (idx !== -1) list.splice(idx, 1);
  }
  function dispatch(map, type, ev) {
    for (const fn of [...(map.get(type) || [])]) fn(ev);
  }

  class FakeElement {
    constructor(tagName, { id = "", rect = { width: 100, height: 24, left: 10, top: 10, right: 110, bottom: 34 } } = {}) {
      this.tagName = tagName.toUpperCase();
      this.id = id;
      this.value = "";
      this.tabIndex = 0;
      this.style = { cssText: "" };
      this.attrs = {};
      this.isConnected = false;
      this.isContentEditable = false;
      this._rect = rect;
      this._listeners = new Map();
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getBoundingClientRect() { return this._rect; }
    addEventListener(type, fn) { addListener(this._listeners, type, fn); }
    removeEventListener(type, fn) { removeListener(this._listeners, type, fn); }
    dispatchEvent(type, ev) { dispatch(this._listeners, type, ev); }
    focus() { document.activeElement = this; }
    blur() { if (document.activeElement === this) document.activeElement = document.body; }
  }

  const body = new FakeElement("body", { rect: { width: 1280, height: 800, left: 0, top: 0, right: 1280, bottom: 800 } });
  body.isConnected = true;
  body.appendChild = (el) => {
    el.isConnected = true;
    if (el.id) elementsById.set(el.id, el);
    return el;
  };

  const overlayInput = new FakeElement("input", { id: "overlayInput", rect: { width: 1280, height: 800, left: 0, top: 0, right: 1280, bottom: 800 } });
  body.appendChild(overlayInput);

  const document = {
    body,
    documentElement: { clientWidth: 1280, clientHeight: 800, appendChild: body.appendChild },
    activeElement: overlayInput,
    hidden: false,
    createElement(tag) { return new FakeElement(tag); },
    getElementById(id) { return elementsById.get(id) || null; },
    addEventListener(type, fn) { addListener(docListeners, type, fn); },
    removeEventListener(type, fn) { removeListener(docListeners, type, fn); },
    _emit(type, ev) { dispatch(docListeners, type, ev); },
  };

  const window = {
    innerWidth: 1280,
    innerHeight: 800,
    webrtcInput: null,
    addEventListener(type, fn) { addListener(winListeners, type, fn); },
    removeEventListener(type, fn) { removeListener(winListeners, type, fn); },
    _emit(type, ev) { dispatch(winListeners, type, ev); },
  };

  const navigator = { platform, userAgent, maxTouchPoints };

  return { window, document, navigator, overlayInput, FakeElement };
}

function loadShim(env) {
  globalThis.window = env.window;
  globalThis.document = env.document;
  Object.defineProperty(globalThis, "navigator", { value: env.navigator, configurable: true, writable: true });
  const req = createRequire(import.meta.url);
  delete req.cache[SHIM_PATH];
  return req(SHIM_PATH);
}

function makeKeyEvent(overrides = {}) {
  let prevented = false;
  let stopped = false;
  return {
    type: "keydown",
    key: "v",
    code: "KeyV",
    metaKey: true,
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    repeat: false,
    isComposing: false,
    target: null,
    preventDefault() { prevented = true; },
    stopImmediatePropagation() { stopped = true; },
    get prevented() { return prevented; },
    get stopped() { return stopped; },
    ...overrides,
  };
}

function makePasteEvent({ text = "", html = "", imageBytes = null, imageMime = "image/png" } = {}) {
  let prevented = false;
  let stopped = false;
  const items = [];
  if (imageBytes) {
    items.push({
      kind: "file",
      type: imageMime,
      getAsFile() {
        return {
          type: imageMime,
          async arrayBuffer() { return imageBytes.buffer.slice(imageBytes.byteOffset, imageBytes.byteOffset + imageBytes.byteLength); },
        };
      },
    });
  }
  return {
    clipboardData: {
      getData(mime) {
        if (mime === "text/plain") return text;
        if (mime === "text/html") return html;
        return "";
      },
      items,
    },
    preventDefault() { prevented = true; },
    stopPropagation() { stopped = true; },
    get prevented() { return prevented; },
    get stopped() { return stopped; },
  };
}

function makeMockInput(keyDownList = {}) {
  const sent = [];
  return {
    _keyDownList: { ...keyDownList },
    _attached: true,
    isInputAttached() { return this._attached; },
    send(msg) { sent.push(msg); },
    sent,
  };
}

function makeCtx(overrides = {}) {
  const sends = [];
  const noted = [];
  return {
    sends,
    noted,
    clipboardSync: {
      lastText: "",
      lastBlob: null,
      lastMime: "text/plain",
      async localSig(payload, mime) { return `${mime}:${typeof payload === "string" ? payload : payload.byteLength}`; },
      noteLocal(sig) { noted.push(sig); return true; },
    },
    async sendClipboardData(payload, mime, cb, force) {
      sends.push({ payload, mime, force });
    },
    canSync: () => true,
    canRead: () => true,
    binaryEnabled: () => true,
    getDeferredWriteLanding: () => null,
    hasPendingServerWrite: () => false,
    ...overrides,
  };
}

const flush = () => new Promise((r) => setTimeout(r, 15));

let passed = 0;
async function test(name, fn) {
  await fn();
  passed += 1;
  console.log(`PASS: ${name}`);
}

// 1. Platform detection: Mac vs Linux/Windows vs iPadOS
await test("platform detection matches macOS and excludes Linux/Windows/iPadOS", async () => {
  const mac = loadShim(makeDom({ platform: "MacIntel", maxTouchPoints: 0 }));
  assert.equal(mac.isMac, true);

  const ipad = loadShim(makeDom({ platform: "MacIntel", maxTouchPoints: 5 }));
  assert.equal(ipad.isMac, false);

  const linux = loadShim(makeDom({ platform: "Linux x86_64", userAgent: "Mozilla/5.0 (X11; Linux x86_64)" }));
  assert.equal(linux.isMac, false);

  const win = loadShim(makeDom({ platform: "Win32", userAgent: "Mozilla/5.0 (Windows NT 10.0)" }));
  assert.equal(win.isMac, false);
});

// 2. Basic Mac Cmd+V -> focus hidden textarea -> force-send -> Shift+Insert -> restore MetaLeft (XK_Alt_L) & focus
await test("Mac Cmd+V captures native paste, force-sends text, balances MetaLeft(XK_Alt_L), and injects Shift+Insert", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 }); // Selkies sends XK_Alt_L on MetaLeft down
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  const ev = makeKeyEvent({ target: env.overlayInput });
  assert.equal(shim.onKeyEvent(ev, ctx), true);
  assert.equal(ev.stopped, true);
  assert.equal(ev.prevented, false, "must NOT preventDefault so browser delivers native paste");

  const ta = env.document.getElementById(shim.pasteTargetId);
  assert.ok(ta, "hidden paste textarea created");
  assert.equal(env.document.activeElement, ta, "hidden textarea focused");

  const pev = makePasteEvent({ text: "hello world" });
  ta.dispatchEvent("paste", pev);
  assert.equal(pev.prevented, true);
  assert.equal(pev.stopped, true);
  assert.equal(env.document.activeElement, env.overlayInput, "focus restored to overlayInput");

  await flush();
  assert.deepEqual(ctx.sends, [{ payload: "hello world", mime: "text/plain", force: true }]);
  assert.deepEqual(wi.sent, [
    "ku,65513", // release held MetaLeft (XK_Alt_L)
    "kd,65505", // XK_Shift_L
    "kd,65379", // XK_Insert
    "ku,65379",
    "ku,65505",
    "kd,65513", // restore MetaLeft since still in _keyDownList (Cmd+V then Cmd+A works!)
  ]);
  assert.equal(wi._keyDownList.MetaLeft, 65513, "_keyDownList not mutated");

  // Matching KeyV keyup is swallowed cleanly
  const ku = makeKeyEvent({ type: "keyup", target: env.overlayInput });
  assert.equal(shim.onKeyEvent(ku, ctx), true);
  assert.equal(ku.stopped, true);
  assert.equal(ku.prevented, true);
});

// 3. Repeated identical text paste after PRIMARY was stolen still forces send
await test("repeated identical text paste still calls sendClipboardData with force=true", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65507 }); // XK_Control_L after earlier chord
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  for (let i = 0; i < 2; i++) {
    assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
    const ta = env.document.getElementById(shim.pasteTargetId);
    ta.dispatchEvent("paste", makePasteEvent({ text: "same-text" }));
    await flush();
  }
  assert.equal(ctx.sends.length, 2);
  assert.equal(ctx.sends[0].force, true);
  assert.equal(ctx.sends[1].force, true);
  assert.equal(wi.sent.filter((m) => m === "kd,65379").length, 2);
});

// 4. Two rapid Cmd+V presses preserve savedFocus and don't break
await test("two rapid Cmd+V presses keep savedFocus pointing to overlayInput", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  // First Cmd+V focuses textarea, before paste arrives a second Cmd+V arrives
  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  const ta = env.document.getElementById(shim.pasteTargetId);
  assert.equal(env.document.activeElement, ta);

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: ta }), ctx), true);
  assert.equal(env.document.activeElement, ta);

  ta.dispatchEvent("paste", makePasteEvent({ text: "second" }));
  assert.equal(env.document.activeElement, env.overlayInput, "savedFocus still restored to overlayInput");
  await flush();
  assert.deepEqual(ctx.sends, [{ payload: "second", mime: "text/plain", force: true }]);
});

// 5. Image paste injects self-contained Ctrl+V and handles early Meta release
await test("image paste sends binary with force=true, uses Ctrl+V, and does not re-press released Meta", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);

  let releaseSend;
  const ctx = makeCtx({
    async sendClipboardData(payload, mime, cb, force) {
      ctx.sends.push({ payload, mime, force });
      await new Promise((r) => { releaseSend = r; });
    },
  });

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  const ta = env.document.getElementById(shim.pasteTargetId);
  const png = new Uint8Array([137, 80, 78, 71]);
  ta.dispatchEvent("paste", makePasteEvent({ text: "   ", imageBytes: png, imageMime: "image/png" }));

  // Wait for arrayBuffer() to enter sendClipboardData, then user releases Cmd before send finishes
  await flush();
  delete wi._keyDownList.MetaLeft;
  releaseSend();
  await flush();

  assert.equal(ctx.sends.length, 1);
  assert.equal(ctx.sends[0].mime, "image/png");
  assert.equal(ctx.sends[0].force, true);
  assert.deepEqual(wi.sent, [
    "kd,65507", // XK_Control_L
    "kd,118",   // XK_v
    "ku,118",
    "ku,65507",
  ], "no ku/kd for already-released MetaLeft");
});

// 6. Mixed text + image precedence: non-empty text wins
await test("mixed text + image paste prefers plain text", async () => {
  const env = makeDom();
  const wi = makeMockInput({});
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  const ta = env.document.getElementById(shim.pasteTargetId);
  ta.dispatchEvent("paste", makePasteEvent({ text: "caption", imageBytes: new Uint8Array([1, 2, 3]) }));
  await flush();

  assert.deepEqual(ctx.sends, [{ payload: "caption", mime: "text/plain", force: true }]);
  assert.deepEqual(wi.sent, ["kd,65505", "kd,65379", "ku,65379", "ku,65505"]);
});

// 7. Pending remote-to-local copy wins over stale local clipboard
await test("hasPendingServerWrite() preserves remote lastText instead of overwriting with stale local text", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx({
    hasPendingServerWrite: () => true,
  });
  ctx.clipboardSync.lastText = "fresh-remote-copy";

  const ev = makeKeyEvent({ target: env.overlayInput });
  assert.equal(shim.onKeyEvent(ev, ctx), true);
  assert.equal(ev.prevented, true);
  assert.equal(ev.stopped, true);
  assert.equal(env.document.activeElement, env.overlayInput, "does not focus hidden textarea");

  await flush();
  assert.deepEqual(ctx.sends, [{ payload: "fresh-remote-copy", mime: "text/plain", force: true }]);
  assert.deepEqual(wi.sent, ["ku,65513", "kd,65505", "kd,65379", "ku,65379", "ku,65505", "kd,65513"]);
});

// 8. Send failure/skip does NOT inject keys
await test("clipboardSkipNotConnected prevents key injection", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx({
    async sendClipboardData(_p, _m, cb) {
      cb("not connected", "clipboardSkipNotConnected");
    },
  });

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "x" }));
  await flush();
  assert.deepEqual(wi.sent, []);
});

// 9. Blur / reset in flight aborts key injection
await test("blur in flight aborts key injection", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  let finishSend;
  const ctx = makeCtx({
    async sendClipboardData() {
      await new Promise((r) => { finishSend = r; });
    },
  });

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "late" }));
  await flush();
  env.window._emit("blur", {});
  finishSend();
  await flush();
  assert.deepEqual(wi.sent, []);
});

// 10. Visible sidebar textarea, Cmd+Shift+V, Control+V are untouched; Dvorak & non-Latin match
await test("visible inputs, Cmd+Shift+V, and Control+V are untouched; Dvorak and non-Latin V match", async () => {
  const env = makeDom();
  const wi = makeMockInput({});
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  const sidebarTa = new env.FakeElement("textarea", { id: "sidebarClip" });
  env.document.body.appendChild(sidebarTa);
  sidebarTa.focus();
  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: sidebarTa }), ctx), false);

  env.overlayInput.focus();
  assert.equal(shim.onKeyEvent(makeKeyEvent({ shiftKey: true, target: env.overlayInput }), ctx), false);
  assert.equal(shim.onKeyEvent(makeKeyEvent({ metaKey: false, ctrlKey: true, target: env.overlayInput }), ctx), false);

  // Dvorak Cmd+V: key === 'v', code === 'Period'
  assert.equal(shim.onKeyEvent(makeKeyEvent({ key: "v", code: "Period", target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "dvorak" }));
  await flush();

  // Cyrillic Cmd+V: key === 'м', code === 'KeyV'
  assert.equal(shim.onKeyEvent(makeKeyEvent({ key: "м", code: "KeyV", target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "cyrillic" }));
  await flush();

  assert.deepEqual(ctx.sends.map((s) => s.payload), ["dvorak", "cyrillic"]);
});

// 11. Pending remote image is NOT overwritten by older cached lastText (Sol Blocker 1)
await test("pending remote image (lastMime=image/png) injects Ctrl+V without force-sending older lastText", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx({ hasPendingServerWrite: () => true });
  ctx.clipboardSync.lastText = "older-remote-text";
  ctx.clipboardSync.lastBlob = new Uint8Array([137, 80, 78, 71]);
  ctx.clipboardSync.lastMime = "image/png";

  const ev = makeKeyEvent({ target: env.overlayInput });
  assert.equal(shim.onKeyEvent(ev, ctx), true);
  await flush();

  assert.deepEqual(ctx.sends, [], "must NOT overwrite newer remote image with older text");
  assert.deepEqual(wi.sent, ["ku,65513", "kd,65507", "kd,118", "ku,118", "ku,65507", "kd,65513"]);
});

// 12. Rich HTML + plain text sends Selkies flavours envelope (Opus S2)
await test("rich HTML + plain text sends application/x-selkies-clipboard-flavours with force=true", async () => {
  const env = makeDom();
  const wi = makeMockInput({});
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  const ctx = makeCtx();

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent(
    "paste",
    makePasteEvent({ text: "hello", html: "<b>hello</b>" }),
  );
  await flush();

  assert.equal(ctx.sends.length, 1);
  assert.equal(ctx.sends[0].mime, "application/x-selkies-clipboard-flavours");
  assert.equal(ctx.sends[0].force, true);
  const decoded = JSON.parse(new TextDecoder().decode(ctx.sends[0].payload));
  assert.deepEqual(decoded, { "text/html": "<b>hello</b>", "text/plain": "hello" });
  assert.deepEqual(wi.sent, ["kd,65505", "kd,65379", "ku,65379", "ku,65505"]);
});

// 13. Moving focus to a local visible input during async send aborts key injection (Sol P2)
await test("moving focus to a local editable input during async send aborts key injection", async () => {
  const env = makeDom();
  const wi = makeMockInput({ MetaLeft: 65513 });
  env.window.webrtcInput = wi;
  const shim = loadShim(env);
  let finishSend;
  const ctx = makeCtx({
    async sendClipboardData() {
      await new Promise((r) => { finishSend = r; });
    },
  });

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "abc" }));
  await flush();

  const localInput = new env.FakeElement("input", { id: "localSearch" });
  env.document.body.appendChild(localInput);
  localInput.focus();
  finishSend();
  await flush();
  assert.deepEqual(wi.sent, []);
});

// 14. Replacing window.webrtcInput during async send (reconnect) aborts key injection (Sol P2)
await test("replacing window.webrtcInput during async send aborts key injection", async () => {
  const env = makeDom();
  const wi1 = makeMockInput({ MetaLeft: 65513 });
  const wi2 = makeMockInput({});
  env.window.webrtcInput = wi1;
  const shim = loadShim(env);
  let finishSend;
  const ctx = makeCtx({
    async sendClipboardData() {
      await new Promise((r) => { finishSend = r; });
    },
  });

  assert.equal(shim.onKeyEvent(makeKeyEvent({ target: env.overlayInput }), ctx), true);
  env.document.getElementById(shim.pasteTargetId).dispatchEvent("paste", makePasteEvent({ text: "abc" }));
  await flush();

  env.window.webrtcInput = wi2;
  finishSend();
  await flush();
  assert.deepEqual(wi1.sent, []);
  assert.deepEqual(wi2.sent, []);
});

console.log(`\nAll ${passed} mac-clipboard-shim unit tests passed.`);
