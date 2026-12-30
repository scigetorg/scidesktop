#!/usr/bin/env node
/**
 * Zero-dependency behavior tests for the generated jupyterlab-myst navigation.ts.
 * Uses Node's built-in stripTypeScriptTypes so it runs in checkout CI without npm installs.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import path from "node:path";

const srcDir = process.argv[2];
assert.ok(srcDir, "Expected patched jupyterlab-myst src directory");

function createHtmlId(identifier) {
  if (!identifier) return undefined;
  return identifier
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, "-")
    .replace(/^([0-9-])/, "id-$1")
    .replace(/-[-]+/g, "-")
    .replace(/(?:^[-]+)|(?:[-]+$)/g, "");
}

// Minimal event-target / DOM harness with capture + bubble + stopPropagation support
function makeEventBus() {
  const listeners = new Map();
  return {
    addEventListener(type, fn, opts) {
      const capture = typeof opts === "boolean" ? opts : Boolean(opts?.capture);
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push({ fn, capture });
    },
    removeEventListener(type, fn, opts) {
      const capture = typeof opts === "boolean" ? opts : Boolean(opts?.capture);
      const list = listeners.get(type);
      if (!list) return;
      listeners.set(type, list.filter((e) => !(e.fn === fn && e.capture === capture)));
    },
    fire(type, event, capturePhase) {
      const list = [...(listeners.get(type) || [])];
      for (const entry of list) {
        if (entry.capture === capturePhase) entry.fn(event);
      }
    },
  };
}

class FakeSignal {
  constructor() { this.slots = new Set(); }
  connect(fn) { this.slots.add(fn); }
  disconnect(fn) { this.slots.delete(fn); }
  emit(arg) { for (const fn of [...this.slots]) fn(arg); }
}

const resizeObservers = [];
class FakeResizeObserver {
  constructor(cb) { this.cb = cb; this.disconnected = false; resizeObservers.push(this); }
  observe() {}
  disconnect() { this.disconnected = true; }
  trigger() { if (!this.disconnected) this.cb([], this); }
}

const mutationObservers = [];
class FakeMutationObserver {
  constructor(cb) { this.cb = cb; this.disconnected = false; this.target = null; mutationObservers.push(this); }
  observe(target) { this.target = target; }
  disconnect() { this.disconnected = true; }
  trigger(records = []) { if (!this.disconnected) this.cb(records, this); }
}

let nextRafId = 1;
const rafQueue = new Map();
const fakeRaf = (cb) => { const id = nextRafId++; rafQueue.set(id, cb); return id; };
const fakeCancelRaf = (id) => { rafQueue.delete(id); };
async function flushMicrotasks() {
  for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r));
}
async function stepRaf() {
  await flushMicrotasks();
  const batch = [...rafQueue.entries()];
  rafQueue.clear();
  for (const [, cb] of batch) cb(0);
  await flushMicrotasks();
}
async function drainRaf(max = 80) {
  await flushMicrotasks();
  for (let i = 0; i < max && rafQueue.size > 0; i++) await stepRaf();
}

function makeFakeElement(tag, { id = "", djid = "", className = "" } = {}) {
  const bus = makeEventBus();
  const classes = new Set(className.split(/\s+/).filter(Boolean));
  const attrs = new Map();
  if (id) attrs.set("id", id);
  if (djid) attrs.set("data-jupyter-id", djid);
  const el = {
    nodeName: tag.toUpperCase(),
    id,
    dataset: {},
    style: {},
    children: [],
    parentElement: null,
    ownerDocument: null,
    isConnected: true,
    scrollTop: 0,
    clientHeight: 600,
    scrollHeight: 4000,
    _rect: { top: 106, bottom: 126, height: 20, width: 400 },
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
    },
    getAttribute: (k) => attrs.get(k) ?? null,
    hasAttribute: (k) => attrs.has(k),
    getBoundingClientRect() { return this._rect; },
    scrollIntoView() {},
    addEventListener: bus.addEventListener,
    removeEventListener: bus.removeEventListener,
    _bus: bus,
    appendChild(child) {
      child.parentElement = this;
      child.isConnected = this.isConnected;
      this.children.push(child);
      return child;
    },
    removeChild(child) {
      this.children = this.children.filter((c) => c !== child);
      child.parentElement = null;
      child.isConnected = false;
    },
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentElement;
      }
      return false;
    },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel === ".jp-Cell" && cur.classList.contains("jp-Cell")) return cur;
        cur = cur.parentElement;
      }
      return null;
    },
    querySelector(selector) {
      const mDjid = selector.match(/^\[data-jupyter-id="(.+)"\]$/);
      const mId = selector.match(/^\[id="(.+)"\]$/);
      const walk = (node) => {
        if (mDjid && node.getAttribute("data-jupyter-id") === mDjid[1]) return node;
        if (mId && node.getAttribute("id") === mId[1]) return node;
        if (selector === ".jp-WindowedPanel-viewport" && node.classList.contains("jp-WindowedPanel-viewport")) return node;
        if (selector === ".jp-WindowedPanel-inner" && node.classList.contains("jp-WindowedPanel-inner")) return node;
        for (const ch of node.children) {
          const found = walk(ch);
          if (found) return found;
        }
        return null;
      };
      return walk(this);
    },
  };
  return el;
}

const winBus = makeEventBus();
const docBus = makeEventBus();
const fakeWindow = {
  addEventListener: winBus.addEventListener,
  removeEventListener: winBus.removeEventListener,
  requestAnimationFrame: fakeRaf,
  cancelAnimationFrame: fakeCancelRaf,
  setTimeout: globalThis.setTimeout.bind(globalThis),
  clearTimeout: globalThis.clearTimeout.bind(globalThis),
  ResizeObserver: FakeResizeObserver,
  MutationObserver: FakeMutationObserver,
  history: { replaceState() {} },
};
const fakeDocument = {
  defaultView: fakeWindow,
  addEventListener: docBus.addEventListener,
  removeEventListener: docBus.removeEventListener,
  querySelector: () => null,
};

function dispatchKeyDown(key) {
  let stopped = false;
  const ev = { key, stopPropagation() { stopped = true; } };
  winBus.fire("keydown", ev, true);
  if (stopped) return;
  docBus.fire("keydown", ev, true);
  if (stopped) return;
  docBus.fire("keydown", ev, false);
  if (stopped) return;
  winBus.fire("keydown", ev, false);
}

// Compile navigation.ts via Node's native stripTypeScriptTypes and execute
const navSrc = fs.readFileSync(path.join(srcDir, "navigation.ts"), "utf8");
let stripped = stripTypeScriptTypes(navSrc);
const exportedNames = [];
stripped = stripped
  .replace(/^\s*import\s+\{\s*createHtmlId\s*\}\s+from\s+'myst-common';\s*$/m, "")
  .replace(/\bexport\s+(async\s+)?function\s+(\w+)/g, (_, asyncKw = "", name) => {
    exportedNames.push(name);
    return `${asyncKw}function ${name}`;
  });
stripped += `\nObject.assign(exports, { ${exportedNames.join(", ")} });\n`;

const nav = {};
new Function(
  "exports",
  "createHtmlId",
  "window",
  "document",
  "Element",
  "HTMLElement",
  "HTMLAnchorElement",
  "requestAnimationFrame",
  "cancelAnimationFrame",
  stripped
)(
  nav,
  createHtmlId,
  fakeWindow,
  fakeDocument,
  Object,
  Object,
  Object,
  fakeRaf,
  fakeCancelRaf
);

// 1. Heading ID & math extraction
assert.equal(nav.createJupyterHeaderId("1. Overview $E=mc^2$"), "1.-Overview-$E=mc^2$");
assert.equal(
  nav.extractJupyterHeadingText({
    type: "heading",
    children: [
      { type: "text", value: "1. Overview " },
      { type: "inlineMath", value: "E=mc^2" },
    ],
  }),
  "1. Overview $E=mc^2$"
);

// 2. Capture-phase keydown cancellation (beating Lumino document stopPropagation)
const panelNode = makeFakeElement("div", { className: "jp-NotebookPanel" });
const outer = makeFakeElement("div", { className: "jp-WindowedPanel-outer" });
outer._rect = { top: 100, bottom: 700, height: 600, width: 800 };
outer.ownerDocument = fakeDocument;
const inner = makeFakeElement("div", { className: "jp-WindowedPanel-inner" });
const viewport = makeFakeElement("div", { className: "jp-WindowedPanel-viewport" });
inner.appendChild(viewport);
outer.appendChild(inner);
panelNode.appendChild(outer);

const anchor = makeFakeElement("a");
anchor.ownerDocument = fakeDocument;
panelNode.appendChild(anchor);

const targetCellNode = makeFakeElement("div", { className: "jp-Cell" });
targetCellNode._rect = { top: 100, bottom: 260, height: 160, width: 800 };
const heading = makeFakeElement("h3", { id: "far-target", djid: "Far-Target" });
let headingScrolls = 0;
heading.scrollIntoView = () => {
  headingScrolls += 1;
  heading._rect = { top: 106, bottom: 126, height: 20, width: 400 };
};
targetCellNode.appendChild(heading);
viewport.appendChild(targetCellNode);

const decoyCellNode = makeFakeElement("div", { className: "jp-Cell" });
const fallbackCellNode = makeFakeElement("div", { className: "jp-Cell" });
const fallbackHeading = makeFakeElement("h3", { id: "fb-target", djid: "Fallback-Target" });
fallbackHeading.scrollIntoView = () => {
  fallbackHeading._rect = { top: 106, bottom: 126, height: 20, width: 400 };
};
fallbackCellNode.appendChild(fallbackHeading);
viewport.appendChild(fallbackCellNode);

const emptyCellNode = makeFakeElement("div", { className: "jp-Cell" });
emptyCellNode._rect = { top: 100, bottom: 260, height: 160, width: 800 };
const emptyAnchor = makeFakeElement("div", { id: "empty-anchor" });
emptyAnchor._rect = { top: 106, bottom: 106, height: 0, width: 400 };
let emptyScrolls = 0;
emptyAnchor.scrollIntoView = () => { emptyScrolls += 1; };
emptyCellNode.appendChild(emptyAnchor);
viewport.appendChild(emptyCellNode);

const scrollCalls = [];
const activeCellChanged = new FakeSignal();
const disposed = new FakeSignal();
const cells = [
  { node: targetCellNode, model: { type: "markdown", sharedModel: { getSource: () => "### Far Target" } }, isPlaceholder: () => false },
  { node: decoyCellNode, model: { type: "markdown", sharedModel: { getSource: () => '<a id="Fallback-Target"></a>' } }, isPlaceholder: () => false },
  { node: fallbackCellNode, model: { type: "markdown", sharedModel: { getSource: () => "Other text" } }, isPlaceholder: () => false },
  { node: emptyCellNode, model: { type: "markdown", sharedModel: { getSource: () => '<div id="empty-anchor"></div>' } }, isPlaceholder: () => false },
];

const fakePanel = {
  node: panelNode,
  disposed,
  content: {
    outerNode: outer,
    viewportNode: viewport,
    widgets: cells,
    activeCellChanged,
    viewModel: { scrollOffset: 0 },
    async scrollToItem(index, align, margin) {
      scrollCalls.push(index);
      if (index === 0 && !viewport.contains(targetCellNode)) viewport.appendChild(targetCellNode);
      if (index === 2 && !viewport.contains(fallbackCellNode)) viewport.appendChild(fallbackCellNode);
    },
  },
};

nav.registerNotebookTracker({ find: (pred) => (pred(fakePanel) ? fakePanel : undefined) });

// Simulate Lumino CommandRegistry calling stopPropagation() on document
const luminoHandler = (ev) => { if (ev.key === "j") ev.stopPropagation(); };
fakeDocument.addEventListener("keydown", luminoHandler);

await (async () => {
  async function runNav(fragment) {
    const p = nav.navigateToFragment(anchor, fragment);
    await drainRaf(100);
    return await p;
  }

  assert.equal(await runNav("#Far-Target"), true);
  const obs1 = resizeObservers.at(-1);
  assert.equal(obs1.disconnected, false);
  // Modifier key ignored
  dispatchKeyDown("Shift");
  assert.equal(obs1.disconnected, false);
  // Lumino-swallowed `j` still cancels watcher via capture phase
  dispatchKeyDown("j");
  assert.equal(obs1.disconnected, true, "capture keydown must cancel before document stopPropagation");

  // activeCellChanged cancels watcher
  assert.equal(await runNav("#Far-Target"), true);
  const obs2 = resizeObservers.at(-1);
  activeCellChanged.emit(null);
  assert.equal(obs2.disconnected, true, "activeCellChanged must stop watcher");

  // Panel-wide fallback remounts owning cell (index 2), NOT decoy cell (index 1)
  assert.equal(await runNav("#Fallback-Target"), true);
  const obsFb = resizeObservers.at(-1);
  viewport.removeChild(fallbackCellNode);
  fallbackHeading.isConnected = false;
  const callsBefore = scrollCalls.length;
  obsFb.trigger();
  await drainRaf();
  assert.equal(scrollCalls.length, callsBefore + 1);
  assert.equal(scrollCalls.at(-1), 2, "fallback eviction must remount owning cell index 2");
  disposed.emit(null);
  assert.equal(obsFb.disconnected, true, "panel.disposed must stop watcher");

  // In-flight remount scrollToItem cancelled by wheel clears WindowedList state
  let applyDeferred = null;
  const origScroll = fakePanel.content.scrollToItem;
  let deferOnce = false;
  fakePanel.content.scrollToItem = (idx, align, margin) => {
    if (idx === 0 && deferOnce) {
      deferOnce = false;
      fakePanel.content._scrollToItem = [idx, align, margin, undefined];
      fakePanel.content._scrollUpdateWasRequested = true;
      fakePanel.content.viewModel.scrollOffset = 1500;
      let res;
      const p = new Promise((r) => { res = r; });
      fakePanel.content._isScrolling = { resolve: () => res() };
      fakePanel.content._markProgrammaticScrollingDone = () => {
        fakePanel.content._isScrolling?.resolve();
        fakePanel.content._isScrolling = null;
      };
      applyDeferred = () => {
        if (fakePanel.content._scrollUpdateWasRequested) {
          outer.scrollTop = fakePanel.content.viewModel.scrollOffset;
          fakePanel.content._scrollUpdateWasRequested = false;
        }
      };
      return p;
    }
    return origScroll(idx, align, margin);
  };
  assert.equal(await runNav("#Far-Target"), true);
  const obsCancel = resizeObservers.at(-1);
  outer.scrollTop = 250;
  viewport.removeChild(targetCellNode);
  heading.isConnected = false;
  deferOnce = true;
  obsCancel.trigger();
  await stepRaf();
  assert.equal(fakePanel.content._scrollUpdateWasRequested, true);
  outer._bus.fire("wheel", {}, false);
  assert.equal(fakePanel.content._scrollToItem, null);
  assert.equal(fakePanel.content._scrollUpdateWasRequested, false);
  assert.equal(fakePanel.content.viewModel.scrollOffset, 250);
  applyDeferred();
  assert.equal(outer.scrollTop, 250);
  fakePanel.content.scrollToItem = origScroll;
  viewport.appendChild(targetCellNode);
  heading.isConnected = true;

  // JupyterLab's own scroll replaces ours, so the cell is not in the list yet:
  // rejected when it starts after ours, resolved without effect otherwise.
  for (const replaced of [() => Promise.reject(new Error("Scrolling to a new item is requested.")), async () => {}]) {
    viewport.removeChild(targetCellNode);
    heading.isConnected = false;
    let calls = 0;
    fakePanel.content.scrollToItem = async (idx, align, margin) => {
      if (++calls === 1) return replaced();
      await origScroll(idx, align, margin);
      heading.isConnected = true;
    };
    const scrollsBefore = headingScrolls;
    assert.equal(await runNav("#Far-Target"), true, "a replaced scroll must not lose the navigation");
    assert.equal(calls, 2);
    assert.equal(headingScrolls, scrollsBefore + 1);
    disposed.emit(null);
  }
  // It gives up when the cell never mounts, and stops when the user scrolls.
  viewport.removeChild(targetCellNode);
  heading.isConnected = false;
  let futile = 0;
  fakePanel.content.scrollToItem = async () => { futile += 1; };
  assert.equal(await runNav("#Far-Target"), false);
  assert.equal(futile, 3);
  futile = 0;
  const cancelled = nav.navigateToFragment(anchor, "#Far-Target");
  await stepRaf();
  outer._bus.fire("wheel", {}, false);
  await drainRaf(100);
  assert.equal(await cancelled, false);
  assert.equal(futile, 1, "no further scroll after the user takes over");
  fakePanel.content.scrollToItem = origScroll;
  viewport.appendChild(targetCellNode);
  heading.isConnected = true;

  // Zero-height empty block anchor inside visible cell aligns without looping
  assert.equal(await runNav("#empty-anchor"), true);
  assert.equal(emptyScrolls, 1);
  resizeObservers.at(-1).trigger();
  await drainRaf();
  assert.equal(emptyScrolls, 1);
  disposed.emit(null);
})();
