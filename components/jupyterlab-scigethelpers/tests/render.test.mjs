#!/usr/bin/env node
/**
 * Zero-dependency DOM unit tests for components/jupyterlab-scigethelpers/labextension/lib/render.js.
 *
 * Verifies:
 * - ~42 build slugs are collapsed under a default-closed <details> section with a concise badge in the primary summary
 * - Raw numeric container UID (and explicit uid/gid + runtime metadata) are tucked into collapsible Diagnostics
 * - Inline command hints (e.g. `scigethelpers check`) render as <code> elements with zero literal backticks
 * - Expand/collapse toggle state is preserved across re-renders
 * - Existing citations, kernels, and CLI Copy actions remain intact
 * - All rendering is strictly XSS-safe (never touches innerHTML/outerHTML/insertAdjacentHTML)
 */
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const RENDER_PATH = path.resolve(__dirname, "../labextension/lib/render.js");

class FakeTextNode {
  constructor(value) {
    this.nodeType = 3;
    this._text = String(value);
    this.parentNode = null;
  }
  get textContent() {
    return this._text;
  }
  set textContent(v) {
    this._text = String(v);
  }
}

class FakeElement {
  constructor(tagName) {
    this.nodeType = 1;
    this.tagName = tagName.toUpperCase();
    this.className = "";
    this.type = "";
    this.hidden = false;
    this.open = false;
    this.childNodes = [];
    this.parentNode = null;
    this._attrs = new Map();
    this._listeners = new Map();
  }

  get firstChild() {
    return this.childNodes[0] || null;
  }

  get textContent() {
    return this.childNodes.map((c) => c.textContent).join("");
  }

  set textContent(v) {
    this.childNodes = [];
    const str = String(v);
    if (str.length > 0) {
      this.appendChild(new FakeTextNode(str));
    }
  }

  get innerHTML() {
    throw new Error("innerHTML access is forbidden for XSS safety");
  }
  set innerHTML(_v) {
    throw new Error("innerHTML assignment is forbidden for XSS safety");
  }
  get outerHTML() {
    throw new Error("outerHTML access is forbidden for XSS safety");
  }
  set outerHTML(_v) {
    throw new Error("outerHTML assignment is forbidden for XSS safety");
  }
  insertAdjacentHTML() {
    throw new Error("insertAdjacentHTML is forbidden for XSS safety");
  }

  setAttribute(k, v) {
    this._attrs.set(k, String(v));
  }
  getAttribute(k) {
    return this._attrs.has(k) ? this._attrs.get(k) : null;
  }

  appendChild(child) {
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }

  removeChild(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx !== -1) {
      this.childNodes.splice(idx, 1);
      child.parentNode = null;
    }
    return child;
  }

  addEventListener(type, fn) {
    if (!this._listeners.has(type)) {
      this._listeners.set(type, []);
    }
    this._listeners.get(type).push(fn);
  }

  dispatchEvent(type, ev = {}) {
    for (const fn of [...(this._listeners.get(type) || [])]) {
      fn(ev);
    }
  }

  click() {
    this.dispatchEvent("click", {});
  }
}

function installFakeDom() {
  globalThis.document = {
    createElement(tag) {
      return new FakeElement(tag);
    },
    createTextNode(text) {
      return new FakeTextNode(text);
    },
  };
}

function walkElements(root, predicate, out = []) {
  for (const child of root.childNodes || []) {
    if (child.nodeType === 1) {
      if (predicate(child)) {
        out.push(child);
      }
      walkElements(child, predicate, out);
    }
  }
  return out;
}

function findOne(root, predicate, label) {
  const matches = walkElements(root, predicate);
  assert.equal(matches.length, 1, `expected exactly 1 ${label}, found ${matches.length}`);
  return matches[0];
}

function dlEntries(dl) {
  const rows = [];
  const children = dl.childNodes.filter((n) => n.nodeType === 1);
  for (let i = 0; i < children.length; i += 2) {
    assert.equal(children[i].tagName, "DT");
    assert.equal(children[i + 1].tagName, "DD");
    rows.push([children[i].textContent, children[i + 1].textContent, children[i + 1]]);
  }
  return rows;
}

installFakeDom();
const mod = await import(pathToFileURL(RENDER_PATH).href);

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log(`PASS: ${name}`);
}

const SLUGS_42 = Array.from({ length: 42 }, (_, i) => `component-slug-${String(i + 1).padStart(2, "0")}`);

test("42 build slugs collapse by default with concise summary badge in primary view", () => {
  const container = document.createElement("div");
  mod.renderEnvironment(container, {
    info: {
      user: "1000",
      home: "/home/jovyan",
      cpus: "4",
      memory: "16.0 GiB",
      home_disk: { free_gib: 80.5, total_gib: 100.0 },
      gpu: { probed: false },
      cvmfs: { mode: "external", configured_repos: ["neurodesk.ardc.edu.au"], probed: false },
      components: SLUGS_42,
    },
  });

  // Primary <dl> is a direct child of container.
  const primaryDl = container.childNodes.find((n) => n.tagName === "DL");
  assert.ok(primaryDl, "primary <dl> must exist");
  const primaryText = primaryDl.textContent;
  assert.match(primaryText, /42 installed/, "primary view shows concise count");
  for (const slug of SLUGS_42) {
    assert.equal(primaryText.includes(slug), false, `primary view must not dump raw slug ${slug}`);
  }

  // Collapsible components <details> is collapsed by default and contains all 42 slugs.
  const compDetails = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "components",
    "components details section"
  );
  assert.equal(compDetails.open, false, "components details must be collapsed by default");
  const summary = findOne(compDetails, (el) => el.tagName === "SUMMARY", "components summary");
  assert.match(summary.textContent, /Installed components/);
  assert.match(summary.textContent, /42/);

  const slugCodes = walkElements(compDetails, (el) => el.tagName === "CODE");
  assert.deepEqual(
    slugCodes.map((el) => el.textContent),
    SLUGS_42
  );
});

test("raw numeric container UID is hidden from primary summary and placed in collapsible diagnostics", () => {
  const container = document.createElement("div");
  mod.renderEnvironment(container, {
    info: {
      user: " 1000420000 ",
      home: "/home/jovyan",
      cpus: "8",
      memory: "32.0 GiB",
      gpu: { probed: true, state: "absent", devices: [] },
      cvmfs: { mode: "external", configured_repos: ["neurodesk.ardc.edu.au"], probed: false },
      components: SLUGS_42,
    },
  });

  const primaryDl = container.childNodes.find((n) => n.tagName === "DL");
  const primaryRows = dlEntries(primaryDl);
  const primaryLabels = primaryRows.map(([k]) => k);
  assert.equal(primaryLabels.includes("User"), false, "numeric UID must not appear as primary User row");
  assert.equal(primaryDl.textContent.includes("1000420000"), false, "primary summary must not expose raw numeric UID");
  assert.equal(primaryLabels.includes("Home"), true, "Home row remains visible in primary summary");

  const diagDetails = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "diagnostics",
    "diagnostics details section"
  );
  assert.equal(diagDetails.open, false, "diagnostics details must be collapsed by default");
  const diagDl = findOne(diagDetails, (el) => el.tagName === "DL", "diagnostics dl");
  const diagMap = new Map(dlEntries(diagDl).map(([k, v]) => [k, v]));
  assert.equal(diagMap.get("Container UID"), "1000420000");
  assert.equal(diagMap.get("Home path"), "/home/jovyan");
  assert.equal(diagMap.get("CVMFS mode"), "external");
  assert.equal(diagMap.get("CVMFS repos"), "neurodesk.ardc.edu.au");
  assert.equal(diagMap.get("Image manifests"), "42 component(s)");
});

test("named user stays visible in primary summary while explicit uid/gid go to diagnostics", () => {
  const container = document.createElement("div");
  mod.renderEnvironment(container, {
    info: {
      user: "alice1001",
      uid: 1001,
      gid: 100,
      home: "/home/alice",
      cpus: "2",
      memory: "8.0 GiB",
      gpu: { probed: true, state: "ok", devices: ["GPU 0: NVIDIA L4"] },
      cvmfs: { mode: "disabled", configured_repos: [], probed: false },
      components: ["jupyter-env", "sciget"],
    },
  });

  const primaryDl = container.childNodes.find((n) => n.tagName === "DL");
  const primaryMap = new Map(dlEntries(primaryDl).map(([k, v]) => [k, v]));
  assert.equal(primaryMap.get("User"), "alice1001");
  assert.equal(primaryMap.get("Home"), "/home/alice");
  assert.equal(primaryMap.get("GPU"), "GPU 0: NVIDIA L4");
  assert.equal(primaryMap.get("CVMFS"), "Disabled");
  assert.equal(primaryMap.has("Container UID"), false);
  assert.equal(primaryMap.has("Container GID"), false);

  const diagDetails = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "diagnostics",
    "diagnostics details"
  );
  const diagMap = new Map(
    dlEntries(findOne(diagDetails, (el) => el.tagName === "DL", "diag dl")).map(([k, v]) => [k, v])
  );
  assert.equal(diagMap.get("Container UID"), "1001");
  assert.equal(diagMap.get("Container GID"), "100");
  assert.equal(diagMap.get("Runtime user"), "alice1001");
});

test("toggle callbacks update and preserve expanded state across re-renders", () => {
  const container = document.createElement("div");
  const state = { componentsExpanded: false, diagnosticsExpanded: false };
  const info = {
    user: "1000",
    home: "/home/jovyan",
    cpus: "4",
    memory: "8.0 GiB",
    gpu: { probed: false },
    cvmfs: { mode: "external", configured_repos: [], probed: false },
    components: ["a", "b", "c"],
  };
  const onToggle = (section, isOpen) => {
    if (section === "components") state.componentsExpanded = isOpen;
    if (section === "diagnostics") state.diagnosticsExpanded = isOpen;
  };

  mod.renderEnvironment(container, { info, state, onToggle });
  const compDetails = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "components",
    "components details"
  );
  assert.equal(compDetails.open, false);

  compDetails.open = true;
  compDetails.dispatchEvent("toggle");

  // Re-render (e.g. after Probe GPU & CVMFS) preserves expanded state.
  mod.renderEnvironment(container, { info, state, onToggle });
  const compDetailsAfter = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "components",
    "components details after rerender"
  );
  const diagDetailsAfter = findOne(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "diagnostics",
    "diagnostics details after rerender"
  );
  assert.equal(compDetailsAfter.open, true);
  assert.equal(diagDetailsAfter.open, false);
});

test("empty components renders unknown without empty components accordion", () => {
  const container = document.createElement("div");
  mod.renderEnvironment(container, {
    info: {
      cpus: "2",
      memory: "4.0 GiB",
      components: [],
    },
  });
  const primaryDl = container.childNodes.find((n) => n.tagName === "DL");
  const primaryMap = new Map(dlEntries(primaryDl).map(([k, v]) => [k, v]));
  assert.equal(primaryMap.get("Components"), "unknown");
  const compDetails = walkElements(
    container,
    (el) => el.tagName === "DETAILS" && el.getAttribute("data-section") === "components"
  );
  assert.equal(compDetails.length, 0);
});

test("renderChecks default hint uses <code> elements without literal backticks", () => {
  const container = document.createElement("div");
  mod.renderChecks(container, null);

  assert.equal(container.textContent.includes("`"), false, "rendered check hint must not contain literal backticks");
  const codes = walkElements(container, (el) => el.tagName === "CODE");
  assert.deepEqual(codes.map(code => code.textContent), ["scigethelpers check"]);
});

test("renderChecks formats inline backtick commands and distinguishes PASS/WARN/FAIL/SKIP badges", () => {
  const container = document.createElement("div");
  mod.renderChecks(container, {
    checks: [
      { name: "cvmfs", status: "PASS", detail: "mounted; inspect with `cvmfs_config stat`" },
      { name: "limits", status: "WARN", detail: "low inotify watches (8192 < 65536)" },
      { name: "gpu", status: "SKIP", detail: "no NVIDIA GPU visible" },
      { name: "t3", status: "FAIL", detail: "run `scigethelpers check t3` or `scigethelpers info`" },
    ],
  });

  assert.equal(container.textContent.includes("`"), false, "check details must render backticks as <code>");
  const codes = walkElements(container, (el) => el.tagName === "CODE");
  assert.deepEqual(
    codes.map((el) => el.textContent),
    ["cvmfs_config stat", "scigethelpers check t3", "scigethelpers info"]
  );
  const badges = walkElements(container, (el) => el.className.includes("jp-ScigetHelpers-badge"));
  assert.deepEqual(
    badges.map((el) => [el.textContent, el.className]),
    [
      ["PASS", "jp-ScigetHelpers-badge jp-ScigetHelpers-badge-pass"],
      ["WARN", "jp-ScigetHelpers-badge jp-ScigetHelpers-badge-warn"],
      ["SKIP", "jp-ScigetHelpers-badge jp-ScigetHelpers-badge-skip"],
      ["FAIL", "jp-ScigetHelpers-badge jp-ScigetHelpers-badge-fail"],
    ]
  );
});

test("appendTextWithInlineCode handles edge cases and blocks XSS without innerHTML", () => {
  const p = document.createElement("p");
  mod.appendTextWithInlineCode(
    p,
    "Try `<img src=x onerror=alert(1)>` and <script>alert(2)</script> plus `unterminated"
  );
  const codes = walkElements(p, (el) => el.tagName === "CODE");
  assert.equal(codes.length, 1);
  assert.equal(codes[0].textContent, "<img src=x onerror=alert(1)>");
  assert.equal(walkElements(p, (el) => el.tagName === "IMG" || el.tagName === "SCRIPT").length, 0);
  assert.equal(
    p.textContent,
    "Try <img src=x onerror=alert(1)> and <script>alert(2)</script> plus `unterminated"
  );

  // Hostile slugs and UID values stay inert text.
  const envBox = document.createElement("div");
  mod.renderEnvironment(envBox, {
    info: {
      user: "<svg onload=alert(1)>",
      uid: "1000",
      home: "/home/<script>x</script>",
      components: ["<img src=x onerror=alert(1)>"],
      cvmfs: { mode: "external", configured_repos: [], probed: false },
    },
  });
  assert.equal(
    walkElements(envBox, (el) => ["IMG", "SCRIPT", "SVG"].includes(el.tagName)).length,
    0
  );
});

test("citation links follow whether the latest output is inside the Jupyter root", () => {
  const citeBox = document.createElement("div");
  const openBtn = document.createElement("button");
  openBtn.hidden = true;
  mod.renderCitations(citeBox, {
    cite: {
      load_count: 12,
      unique_tools: Array.from({ length: 10 }, (_, i) => ({ name: `tool${i}`, version: "1.0" })),
      citations_exists: true,
      citations_path: "/home/jovyan/CITATIONS.md",
      citations_mtime: "2026-12-29",
      relative_path: "CITATIONS.md",
    },
    citeMessage: "Generated.",
    citeError: false,
    openCiteBtn: openBtn,
  });
  assert.equal(openBtn.hidden, false);
  assert.match(citeBox.textContent, /12 module load\(s\) across 10 unique tool version\(s\)/);
  assert.match(citeBox.textContent, /… and 2 more/);
  const citeCodes = walkElements(citeBox, (el) => el.tagName === "CODE");
  assert.equal(citeCodes[0].textContent, "/home/jovyan/CITATIONS.md");

  mod.renderCitations(citeBox, {
    cite: { citations_exists: true, citations_path: "/other/CITATIONS.md", relative_path: null },
    openCiteBtn: openBtn,
  });
  assert.equal(openBtn.hidden, true);
  assert.match(citeBox.textContent, /outside Jupyter root_dir/);
  assert.doesNotMatch(citeBox.textContent, /\/home\/jovyan|Generated\./);
});

test("kernel status distinguishes missing projects and each button copies its own visible command", () => {
  const kernelBox = document.createElement("div");
  const copied = [];
  mod.renderKernels(kernelBox, {
    containerKernels: [{ name: "k1", display_name: "FSL", module: "fsl/6.0", available: true }],
    uvKernels: [{ name: "u1", display_name: "Proj", project: "/home/jovyan/p", available: false }],
    onCopy: (cmd, btn) => copied.push([cmd, btn]),
  });
  const kernels = walkElements(kernelBox, (el) => el.tagName === "LI");
  assert.match(kernels[0].textContent, /^CONTAINER\s*FSL \(fsl\/6\.0\)$/);
  assert.match(kernels[1].textContent, /^MISSING\s*Proj \(\/home\/jovyan\/p\)$/);
  const commands = walkElements(kernelBox, (el) => el.tagName === "CODE");
  assert.deepEqual(commands.map((el) => el.textContent), [
    "scigethelpers kernel add <module/version>",
    "scigethelpers uv init <project-folder>",
    "scigethelpers agent preflight",
    "scigethelpers --help",
  ]);
  for (const code of commands.reverse()) {
    const btn = findOne(code.parentNode, (el) => el.tagName === "BUTTON", "copy button");
    btn.click();
    assert.equal(copied.length, 1);
    const [command, source] = copied.pop();
    assert.equal(command, code.textContent);
    assert.equal(source, btn);
  }
});

console.log(`\nAll ${passed} jupyterlab-scigethelpers UI unit tests passed.`);
