#!/usr/bin/env node
// Real headless Chrome/Chromium + SwiftShader WebGL2 smoke check over CDP.
// Uses only Node.js built-ins (no npm packages required).
//
// Usage:
//   node test/browser-check.mjs <base-url> <token> [--has-vscode]

import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import { createServer } from "node:http";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

const BASE_URL = (process.argv[2] || "").replace(/\/+$/, "");
const TOKEN = process.argv[3] || "";
const HAS_VSCODE = process.argv.includes("--has-vscode");
const HAS_LAUNCHER_FIXTURES = process.argv.includes("--has-launcher-fixtures");
const HAS_MYST = process.argv.includes("--has-myst");
const HAS_MYST_FULL = process.argv.includes("--has-myst-full");
const HAS_NIIVUE = process.argv.includes("--has-niivue");
const HAS_DICOM_PHOTO = process.argv.includes("--has-dicom-photo");
const HAS_GEOJSON = process.argv.includes("--has-geojson");
const HAS_H5WEB = process.argv.includes("--has-h5web");
const HAS_FREEBROWSE = process.argv.includes("--has-freebrowse");
const HAS_NEUROGLANCER = process.argv.includes("--has-neuroglancer");
const ONLY_LARGE_TIFF = process.argv.includes("--only-large-tiff");
const HAS_TABULAR_VIEWER = process.argv.includes("--has-tabular-viewer");
const HAS_NEUROIMAGING = process.argv.includes("--has-neuroimaging");
const HAS_PRECLINICAL = process.argv.includes("--has-preclinical");
const HAS_ISLIDE = process.argv.includes("--has-islide");
const HAS_MRSEQ = process.argv.includes("--has-mrseq");
const ONLY_MRSEQ = process.argv.includes("--only-mrseq");
const HAS_ECOLOGY = process.argv.includes("--has-ecology");
const PLOTLY_KERNELS = (process.argv.find((a) => a.startsWith("--plotly-kernels=")) || "=").split("=")[1].split(",").filter(Boolean);
const HAS_SCATTER = process.argv.includes("--has-scatter");
const HAS_OFFLINE_ALTAIR = process.argv.includes("--has-offline-altair");
const HAS_AI_READY = process.argv.includes("--has-ai-ready");
const HAS_WEBKNOSSOS = process.argv.includes("--has-webknossos");
const HAS_OPENMETADATA = process.argv.includes("--has-openmetadata");
const HAS_OMOP_SERVICES = process.argv.includes("--has-omop-services");
const argValue = (name) => process.argv.find((a) => a.startsWith(`${name}=`))?.slice(name.length + 1) || "";
const SEQEYES_PEAKS = argValue("--seqeyes-peaks").split("/").filter(Boolean).map(Number);
const SEQEYES_HOSTILE = argValue("--seqeyes-hostile").split("|").filter(Boolean);
const EXPECTED_WEBAPPS_ARG = process.argv.find((a) => a.startsWith("--expected-webapps-url="));
const EXPECTED_WEBAPPS_URL = EXPECTED_WEBAPPS_ARG ? EXPECTED_WEBAPPS_ARG.slice("--expected-webapps-url=".length) : "";

if (!BASE_URL || !TOKEN) {
  console.error("usage: browser-check.mjs <base-url> <token> [--has-vscode] [--has-launcher-fixtures] [--has-niivue] [--has-dicom-photo] [--has-geojson] [--has-h5web] [--has-freebrowse] [--seqeyes-peaks=x/y/z --seqeyes-hostile=file|file] [--has-neuroglancer | --only-large-tiff] [--has-tabular-viewer] [--has-neuroimaging] [--has-preclinical] [--has-ecology] [--plotly-kernels=<name,...>] [--has-scatter] [--has-offline-altair] [--has-mrseq | --only-mrseq] [--has-ai-ready] [--has-webknossos] [--has-openmetadata] [--has-omop-services]");
  process.exit(2);
}

let failed = 0;
const pass = (msg) => console.log(`  ok    ${msg}`);
const fail = (msg, detail = "") => {
  console.log(`  FAIL  ${msg}`);
  if (detail) {
    for (const line of String(detail).trim().split("\n").slice(0, 10)) {
      console.log(`        ${line}`);
    }
  }
  failed += 1;
};

function findBrowser() {
  const candidates = [
    process.env.BROWSER_BIN,
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/snap/bin/chromium",
  ].filter(Boolean);
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return null;
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
    ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const fn of this.listeners.get(msg.method) || []) fn(msg.params, msg.sessionId);
      }
    });
  }

  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }

  send(method, params = {}, sessionId = undefined) {
    const id = this.nextId++;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout on ${method}`));
      }, 30000);
      this.pending.set(id, {
        resolve: (v) => { clearTimeout(timer); resolve(v); },
        reject: (e) => { clearTimeout(timer); reject(e); },
      });
      this.ws.send(JSON.stringify(payload));
    });
  }

  close() {
    try { this.ws.close(); } catch { /* ignore */ }
  }
}

async function launchChrome(browserBin, userDataDir) {
  const args = [
    "--headless=new",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu-sandbox",
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--enable-webgl",
    "--ignore-gpu-blocklist",
    "--window-size=1280,900",
    "--remote-debugging-port=0",
    `--user-data-dir=${userDataDir}`,
    "about:blank",
  ];
  const proc = spawn(browserBin, args, { stdio: ["ignore", "pipe", "pipe"] });
  let stderr = "";
  let ws = null;
  let timer = null;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`Chrome startup timed out:\n${stderr}`)), 25000);
  });
  try {
    const wsUrl = await Promise.race([
      new Promise((resolve, reject) => {
        proc.stderr.on("data", (chunk) => {
          stderr += chunk.toString();
          const m = stderr.match(/DevTools listening on (ws:\/\/[^\s]+)/);
          if (m) resolve(m[1]);
        });
        proc.on("error", (err) => reject(new Error(`Chrome failed to spawn: ${err.message}`)));
        proc.on("exit", (code) => reject(new Error(`Chrome exited early (${code}):\n${stderr}`)));
      }),
      deadline,
    ]);
    ws = new WebSocket(wsUrl);
    await Promise.race([
      new Promise((resolve, reject) => {
        ws.addEventListener("open", resolve, { once: true });
        ws.addEventListener("error", (e) => reject(new Error(`WebSocket error: ${e.message || e}`)), { once: true });
      }),
      deadline,
    ]);
    clearTimeout(timer);
    return { proc, cdp: new CDP(ws) };
  } catch (err) {
    clearTimeout(timer);
    if (ws) {
      try { ws.close(); } catch { /* ignore */ }
    }
    try { proc.kill("SIGKILL"); } catch { /* ignore */ }
    await Promise.race([
      new Promise((resolve) => proc.once("close", resolve)),
      new Promise((resolve) => setTimeout(resolve, 2000)),
    ]);
    throw err;
  }
}

async function attachTab(cdp, targetId) {
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  const errors = [];
  const server5xx = [];
  const proxyActivations = [];
  cdp.on("Network.requestWillBeSent", (params, sid) => {
    if (sid === sessionId && !params.redirectResponse && /\/server-proxy\/servers-info(\?|$)/.test(params.request.url)) {
      proxyActivations.push(params.request.url);
    }
  });
  cdp.on("Runtime.exceptionThrown", (params, sid) => {
    if (sid !== sessionId) return;
    const d = params.exceptionDetails || {};
    const text = d.exception?.description || d.text || "uncaught exception";
    errors.push(text.split("\n")[0]);
  });
  cdp.on("Network.responseReceived", (params, sid) => {
    if (sid !== sessionId) return;
    const r = params.response || {};
    if (r.status >= 500) server5xx.push(`${r.status} ${r.url}`);
  });
  await cdp.send("Page.enable", {}, sessionId);
  await cdp.send("Runtime.enable", {}, sessionId);
  await cdp.send("Network.enable", {}, sessionId);
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1280, height: 900, deviceScaleFactor: 1, mobile: false,
  }, sessionId);
  return {
    targetId,
    sessionId,
    errors,
    server5xx,
    proxyActivations,
    async goto(url) {
      await cdp.send("Page.navigate", { url }, sessionId);
    },
    async eval(expression, { userGesture = false } = {}) {
      const res = await cdp.send("Runtime.evaluate", {
        expression,
        userGesture,
        awaitPromise: true,
        returnByValue: true,
      }, sessionId);
      if (res.exceptionDetails) {
        throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text);
      }
      return res.result?.value;
    },
    async clickAt(x, y, clicks = 1, button = "left") {
      for (let i = 1; i <= clicks; i++) {
        await cdp.send("Input.dispatchMouseEvent", {
          type: "mouseMoved", x, y,
        }, sessionId);
        await cdp.send("Input.dispatchMouseEvent", {
          type: "mousePressed", x, y, button, clickCount: i,
        }, sessionId);
        await cdp.send("Input.dispatchMouseEvent", {
          type: "mouseReleased", x, y, button, clickCount: i,
        }, sessionId);
        if (i < clicks) await new Promise((r) => setTimeout(r, 60));
      }
    },
    async dragAlong(points) {
      const mouse = (type, [x, y], button = "left") => cdp.send("Input.dispatchMouseEvent",
        { type, x, y, button, buttons: button === "left" ? 1 : 0, clickCount: type === "mouseMoved" ? 0 : 1 }, sessionId);
      await mouse("mouseMoved", points[0], "none");
      await mouse("mousePressed", points[0]);
      for (let i = 1; i < points.length; i++) {
        for (let step = 1; step <= 6; step++) {
          await mouse("mouseMoved", [0, 1].map((k) => points[i - 1][k] + (points[i][k] - points[i - 1][k]) * step / 6));
          await new Promise((r) => setTimeout(r, 30));
        }
      }
      await mouse("mouseReleased", points.at(-1));
    },
    async typeAtSign() {
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyDown", key: "@", code: "Digit2", text: "@", unmodifiedText: "@", windowsVirtualKeyCode: 50, modifiers: 8,
      }, sessionId);
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyUp", key: "@", code: "Digit2", windowsVirtualKeyCode: 50, modifiers: 8,
      }, sessionId);
    },
    async pressKey(key, code, windowsVirtualKeyCode) {
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyDown", key, code, windowsVirtualKeyCode,
      }, sessionId);
      await cdp.send("Input.dispatchKeyEvent", {
        type: "keyUp", key, code, windowsVirtualKeyCode,
      }, sessionId);
    },
    async waitFor(fnExpr, timeoutMs = 45000, pollMs = 300) {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        try {
          const val = await this.eval(fnExpr);
          if (val) return val;
        } catch { /* page navigating */ }
        await new Promise((r) => setTimeout(r, pollMs));
      }
      return null;
    },
    async screenshotClip(clip) {
      const { data } = await cdp.send("Page.captureScreenshot", {
        format: "png",
        clip: { ...clip, scale: 1 },
      }, sessionId);
      return Buffer.from(data, "base64");
    },
    async close() {
      try { await cdp.send("Target.closeTarget", { targetId }); } catch { /* ignore */ }
    },
  };
}

async function openTab(cdp) {
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
  return attachTab(cdp, targetId);
}

// Fails every request `tab` makes to a host other than the server's; returns
// the hosts it asked for, filled in as they are blocked.
async function blockOutsideHosts(cdp, tab) {
  const own = new URL(BASE_URL).host;
  const blocked = new Set();
  cdp.on("Fetch.requestPaused", ({ requestId, request }, sid) => {
    if (sid !== tab.sessionId) return;
    const { protocol, host } = new URL(request.url);
    const outside = /^https?:$/.test(protocol) && host !== own;
    if (outside) blocked.add(host);
    const [method, params] = outside
      ? ["Fetch.failRequest", { requestId, errorReason: "BlockedByClient" }]
      : ["Fetch.continueRequest", { requestId }];
    cdp.send(method, params, sid).catch(() => { /* the request or its tab is gone */ });
  });
  await cdp.send("Fetch.enable", {}, tab.sessionId);
  return blocked;
}

// Runs every cell of the notebook open in `tab`; true once a cell has started.
async function runAllCells(tab, notebook) {
  // .jp-Toolbar-kernelName renders immediately from notebook metadata before
  // the kernel finishes booting and the frontend WebSocket attaches; wait
  // until the server reports the notebook session's kernel is idle and
  // connected before triggering execution.
  const waitForNotebookKernelIdle = async (timeoutMs = 60000) => {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      try {
        const resp = await fetch(`${BASE_URL}/api/sessions?token=${encodeURIComponent(TOKEN)}`);
        if (resp.ok) {
          const sessions = await resp.json();
          const s = sessions.find((item) => (item.path || "").endsWith(notebook));
          if (s?.kernel && s.kernel.execution_state === "idle" && (s.kernel.connections ?? 0) > 0) {
            return s.kernel;
          }
        }
      } catch { /* transient */ }
      await new Promise((r) => setTimeout(r, 250));
    }
    return null;
  };
  const clickRunAllOnce = async () => {
    // Focus the first code cell so the notebook panel is active and
    // Run -> Run All Cells is enabled.
    const cellPt = await tab.waitFor(`(() => {
      const c = document.querySelector('.jp-Notebook .jp-CodeCell .jp-Cell-inputArea, .jp-Notebook .jp-CodeCell');
      if (!c) return null;
      const r = c.getBoundingClientRect();
      return r.width > 0 ? { x: Math.round(r.x + Math.min(40, r.width / 2)), y: Math.round(r.y + Math.min(16, r.height / 2)) } : null;
    })()`, 15000);
    if (cellPt) await tab.clickAt(cellPt.x, cellPt.y, 1);
    const runMenuPt = await tab.waitFor(`(() => {
      const item = [...document.querySelectorAll('.lm-MenuBar-itemLabel')].find(n => n.textContent.trim() === 'Run');
      if (!item) return null;
      const r = item.getBoundingClientRect();
      return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
    })()`, 15000);
    if (!runMenuPt) return false;
    await tab.clickAt(runMenuPt.x, runMenuPt.y, 1);
    const runAllPt = await tab.waitFor(`(() => {
      const item = [...document.querySelectorAll('.lm-Menu-itemLabel')].find(
        n => n.textContent.trim() === 'Run All Cells' && !n.closest('.lm-mod-disabled')
      );
      if (!item) return null;
      const r = item.getBoundingClientRect();
      return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
    })()`, 10000);
    if (!runAllPt) {
      await tab.pressKey("Escape", "Escape", 27);
      return false;
    }
    await tab.clickAt(runAllPt.x, runAllPt.y, 1);
    return true;
  };
  await waitForNotebookKernelIdle(60000);
  for (let attempt = 1; attempt <= 3; attempt++) {
    const clicked = await clickRunAllOnce();
    if (clicked) {
      const started = await tab.waitFor(`(() => {
        const prompts = [...document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputArea-prompt')]
          .map(n => (n.textContent || '').trim());
        if (prompts.some(p => /\\[\\s*(\\*|\\d+)\\s*\\]/.test(p))) return prompts;
        if (document.querySelectorAll('.jp-OutputArea canvas').length > 0) return ['canvas'];
        return null;
      })()`, 6000, 200);
      if (started) return true;
    }
    // Dismiss any open menu before retrying in case cold-start focus churn swallowed the click.
    await tab.pressKey("Escape", "Escape", 27);
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

// Click a T3 Connect button in `sourceTab`, wait strictly for a new tab at
// `${BASE_URL}/t3-connect/` (ignoring any transient `about:blank` tabs),
// verify it has no opener, loads state cleanly with `X-XSRFToken` sent on
// its CORS-mode GET, and optionally verify it escaped any iframe sandbox.
async function checkConnectPopup(cdp, sourceTab, point, label, { verifyCoop = false } = {}) {
  const beforeTargets = new Set(
    (await cdp.send("Target.getTargets")).targetInfos.map((t) => t.targetId)
  );
  await sourceTab.clickAt(point.x, point.y);
  let popupTarget = null;
  const expectedPrefix = `${BASE_URL}/t3-connect/`;
  const deadline = Date.now() + 10000;
  while (Date.now() < deadline && !popupTarget) {
    const { targetInfos } = await cdp.send("Target.getTargets");
    popupTarget = targetInfos.find(
      (t) => t.type === "page" && !beforeTargets.has(t.targetId) && (t.url || "").startsWith(expectedPrefix)
    );
    if (!popupTarget) await new Promise((r) => setTimeout(r, 200));
  }
  if (!popupTarget) {
    fail(`${label} opened ${expectedPrefix}`);
    return;
  }
  const t3c = await attachTab(cdp, popupTarget.targetId);
  let sawXsrfGet = false;
  const onReq = (params, sid) => {
    if (sid !== t3c.sessionId) return;
    const req = params.request || {};
    if (req.method === "GET" && (req.url || "").includes("/t3-connect/api")) {
      const hdrs = req.headers || {};
      const val = hdrs["X-XSRFToken"] || hdrs["x-xsrftoken"] || "";
      if (val.length > 0) sawXsrfGet = true;
    }
  };
  cdp.on("Network.requestWillBeSent", onReq);
  try {
    const t3cOk = await t3c.waitFor(`(() => {
      const status = (document.getElementById('status')?.textContent || '').trim();
      const btn = [...document.querySelectorAll('#actions button:not([hidden])')]
        .map(b => b.textContent.trim());
      if (!status || status === 'Checking.') return null;
      return { href: location.href, openerIsNull: window.opener === null, status, buttons: btn };
    })()`, 20000);
    if (t3cOk && t3cOk.href.startsWith(expectedPrefix) && t3cOk.openerIsNull
        && t3cOk.status.includes("T3 Connect is off")
        && t3cOk.buttons.includes("Set up T3 Connect")) {
      pass(`${label} opened ${t3cOk.href} with no opener and loaded API state`);
    } else {
      fail(`${label} opened working setup page`, JSON.stringify(t3cOk));
    }
    // Wait up to 4s for the page's 2s status poll (or initial GET if captured)
    // to prove the browser itself sends X-XSRFToken on GET /t3-connect/api.
    const pollDeadline = Date.now() + 4000;
    while (!sawXsrfGet && Date.now() < pollDeadline) {
      await new Promise((r) => setTimeout(r, 200));
    }
    if (sawXsrfGet) {
      pass(`${label} setup page sent X-XSRFToken header on browser GET /t3-connect/api`);
    } else {
      fail(`${label} setup page sent X-XSRFToken header on browser GET /t3-connect/api`);
    }
    if (verifyCoop) {
      const coopLoaded = Promise.withResolvers();
      const coopServer = createServer((req, res) => {
        if (req.url === "/device") {
          res.writeHead(200, {
            "Content-Type": "text/html",
            "Cross-Origin-Opener-Policy": "same-origin",
            "X-Frame-Options": "DENY",
          });
          res.end('<script>fetch(opener === null ? "/ok" : "/unsafe").then(() => window.close())</script>');
        } else {
          res.writeHead(204).end();
          if (req.url === "/ok" || req.url === "/unsafe") coopLoaded.resolve(req.url === "/ok");
        }
      });
      let coopTimer;
      try {
        coopServer.listen(0, "127.0.0.1");
        await once(coopServer, "listening");
        const coopUrl = `http://127.0.0.1:${coopServer.address().port}/device`;
        await t3c.eval(`(() => {
          const a = document.createElement('a');
          a.href = ${JSON.stringify(coopUrl)};
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          document.body.append(a);
          a.click();
          a.remove();
        })()`, { userGesture: true });
        coopTimer = setTimeout(() => coopLoaded.resolve(false), 10000);
        if (await coopLoaded.promise) {
          pass("T3 Connect tab opened from iframe escaped sandbox and loaded a COOP destination");
        } else {
          fail("T3 Connect tab opened from iframe was blocked from loading a COOP destination");
        }
      } finally {
        clearTimeout(coopTimer);
        coopServer.close();
      }
    }
    if (t3c.errors.length === 0) {
      pass(`${label} setup page had zero uncaught JS exceptions`);
    } else {
      fail(`${label} setup page had uncaught JS exceptions`, t3c.errors.join("\n"));
    }
  } finally {
    await t3c.close();
  }
}

// A popup that inherits the proxy frame's sandbox cannot load this response.
// Require script execution in the destination, not just an HTTP request.
async function checkGooglePopup(tab) {
  const loaded = Promise.withResolvers();
  const server = createServer((req, res) => {
    if (req.url === "/consent") {
      res.writeHead(200, {
        "Content-Type": "text/html",
        "Cross-Origin-Opener-Policy": "same-origin",
        "X-Frame-Options": "DENY",
      });
      res.end('<script>fetch(opener === null ? "/ok" : "/unsafe").then(() => window.close())</script>');
    } else {
      res.writeHead(204).end();
      if (req.url === "/ok" || req.url === "/unsafe") loaded.resolve(req.url === "/ok");
    }
  });
  let timer;
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const url = `http://127.0.0.1:${server.address().port}/consent`;
    // CD is the local API getter in the pinned T3 bundle. Import in the
    // iframe's JS context so its sandbox applies. Only host selection sees
    // the Google URL. The real openExternal handler navigates to loopback.
    await tab.eval(`(async () => {
      const app = document.querySelector('iframe[src*="t3-code"]').contentWindow;
      const prefix = app.__t3CodeTarget('/assets/ownerWindow-').url;
      const asset = app.performance.getEntriesByType('resource')
        .find(entry => entry.name.startsWith(prefix) && entry.name.endsWith('.js'));
      if (!asset) throw Error('T3 external link bundle missing');
      const client = await app.Function('url', 'return import(url)')(asset.name);
      const host = app.__t3CodePopupHost;
      const fixture = ${JSON.stringify(url)};
      app.__t3CodePopupHost = value => host(value === fixture ? 'https://accounts.google.com/o/oauth2/auth' : value);
      try {
        await client.CD().shell.openExternal(fixture);
      } finally {
        app.__t3CodePopupHost = host;
      }
    })()`, { userGesture: true });
    timer = setTimeout(() => loaded.resolve(false), 10000);
    if (await loaded.promise) pass("SciGent opened an isolated consent page with no opener");
    else fail("SciGent consent popup was blocked or kept an opener");
  } catch (err) {
    fail("SciGent consent popup", err.message);
  } finally {
    clearTimeout(timer);
    server.close();
  }
}

// Decode a standard 8-bit RGB/RGBA PNG buffer and count distinct quantized colors.
function pngColorStats(buf) {
  let off = 8;
  let width = 0;
  let height = 0;
  let colorType = 6;
  const idat = [];
  while (off < buf.length) {
    const len = buf.readUInt32BE(off);
    const type = buf.toString("ascii", off + 4, off + 8);
    const chunk = buf.subarray(off + 8, off + 8 + len);
    if (type === "IHDR") {
      width = chunk.readUInt32BE(0);
      height = chunk.readUInt32BE(4);
      colorType = chunk[9];
    } else if (type === "IDAT") {
      idat.push(chunk);
    } else if (type === "IEND") {
      break;
    }
    off += 12 + len;
  }
  const bpp = colorType === 6 ? 4 : colorType === 2 ? 3 : 4;
  const raw = zlib.inflateSync(Buffer.concat(idat));
  const stride = width * bpp;
  const recon = Buffer.alloc(height * stride);
  const filter4Predictor = (a, b, c) => {
    const p = a + b - c;
    const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
    return (pa <= pb && pa <= pc) ? a : (pb <= pc ? b : c);
  };
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    const rowOff = y * (stride + 1) + 1;
    const outOff = y * stride;
    for (let x = 0; x < stride; x++) {
      const v = raw[rowOff + x];
      const a = x >= bpp ? recon[outOff + x - bpp] : 0;
      const b = y > 0 ? recon[outOff - stride + x] : 0;
      const c = (x >= bpp && y > 0) ? recon[outOff - stride + x - bpp] : 0;
      let val = v;
      if (filter === 1) val = (v + a) & 0xff;
      else if (filter === 2) val = (v + b) & 0xff;
      else if (filter === 3) val = (v + ((a + b) >> 1)) & 0xff;
      else if (filter === 4) val = (v + filter4Predictor(a, b, c)) & 0xff;
      recon[outOff + x] = val;
    }
  }
  const buckets = new Set();
  let bright = 0;
  let dark = 0;
  for (let y = 0; y < height; y += 2) {
    for (let x = 0; x < width; x += 2) {
      const i = y * stride + x * bpp;
      const r = recon[i], g = recon[i + 1], b = recon[i + 2];
      buckets.add(`${r >> 4},${g >> 4},${b >> 4}`);
      const lum = (r + g + b) / 3;
      if (lum > 80) bright += 1;
      if (lum < 40) dark += 1;
    }
  }
  // The share of the picture within 4 of a colour in every channel.
  const share = (rgb) => {
    let near = 0;
    for (let i = 0; i < recon.length; i += bpp) {
      if (rgb.every((v, c) => Math.abs(recon[i + c] - v) <= 4)) near += 1;
    }
    return near / (width * height);
  };
  return { width, height, distinctColors: buckets.size, bright, dark, share };
}

const drawnOnDark = (s) => s.distinctColors >= 4 && s.bright > 20 && s.dark > 20;
async function pollRenderedPixels(tab, rect, label, drawn = drawnOnDark) {
  let stats = null;
  for (let i = 0; i < 20; i++) {
    await new Promise((r) => setTimeout(r, 500));
    const clip = typeof rect === "function" ? await rect() : rect;
    if (!clip) continue;
    const png = await tab.screenshotClip(clip);
    stats = pngColorStats(png);
    if (drawn(stats)) {
      pass(`${label} (${stats.width}x${stats.height}, ${stats.distinctColors} tones, bright=${stats.bright}, dark=${stats.dark})`);
      return true;
    }
  }
  fail(label, JSON.stringify(stats));
  return false;
}

// The mrseq kernel's notebook: the interactive figure is drawn, and
// TensorBoard's frame shows the run it was given.
async function checkMrseqNotebook(cdp) {
  const tab = await openTab(cdp);
  await tab.goto(`${BASE_URL}/lab/tree/smoke_mrseq.ipynb?token=${encodeURIComponent(TOKEN)}`);
  const opened = await tab.waitFor(`(() => {
    const kernel = document.querySelector('.jp-Toolbar-kernelName')?.textContent || '';
    return /MR Sequence/.test(kernel) && document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputArea-editor').length === 2;
  })()`, 90000);
  if (!opened) {
    fail("smoke_mrseq.ipynb opened on the mrseq kernel");
    await tab.close();
    return;
  }
  // JupyterLab drops keys while it is still starting, so a cell that shows no
  // sign of running is run again.
  for (const n of [0, 1]) {
    for (let attempt = 0; attempt < 5; attempt++) {
      const at = await tab.eval(`(() => {
        const editor = document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputArea-editor')[${n}];
        editor.scrollIntoView({ block: 'nearest' });
        const r = editor.getBoundingClientRect();
        return { x: r.x + 40, y: r.y + 10 };
      })()`);
      await tab.clickAt(at.x, at.y);
      for (const type of ["keyDown", "keyUp"]) {
        await cdp.send("Input.dispatchKeyEvent", {
          type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, modifiers: 8,
        }, tab.sessionId);
      }
      if (await tab.waitFor(`/[*\\d]/.test(document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputPrompt')[${n}].textContent)`, 10000)) break;
    }
  }
  const outputs = `[...document.querySelectorAll('.jp-Notebook .jp-OutputArea-output')].map(n => n.textContent.trim().slice(0, 300)).join('\\n')`;
  // The canvas starts blank: look for the plotted line's colour (#1f77b4).
  const figure = await tab.waitFor(`(() => {
    for (const c of document.querySelectorAll('.jupyter-matplotlib canvas')) {
      if (c.width < 200) continue;
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let line = 0;
      for (let i = 0; i < d.length; i += 4) if (d[i] === 31 && d[i + 1] === 119 && d[i + 2] === 180) line += 1;
      if (line > 100) return line;
    }
    return null;
  })()`, 120000, 500);
  if (figure) pass(`mrseq kernel: %matplotlib widget drew its figure (${figure} line pixels)`);
  else fail("mrseq kernel: %matplotlib widget drew its figure", await tab.eval(outputs));

  const board = await tab.waitFor(`(() => {
    const frame = document.querySelector('.jp-Notebook iframe[id^="tensorboard-frame"]');
    const text = frame?.contentDocument?.body?.innerText || '';
    return text.includes('smoke_loss') ? frame.contentWindow.location.pathname : null;
  })()`, 120000, 500);
  const expected = `${new URL(BASE_URL).pathname.replace(/\/$/, "")}/proxy/6123/`;
  if (board === expected) pass(`mrseq kernel: %tensorboard shows its run at ${board}`);
  else fail(`mrseq kernel: %tensorboard shows its run at ${expected}`, `${board}\n${await tab.eval(outputs)}`);
  if (process.env.BROWSER_SMOKE_SHOTS) {
    const { data } = await cdp.send("Page.captureScreenshot", { format: "png" }, tab.sessionId);
    fs.writeFileSync(path.join(process.env.BROWSER_SMOKE_SHOTS, `mrseq-${new URL(BASE_URL).port}.png`), Buffer.from(data, "base64"));
  }
  await tab.close();
}

// Opens a file of ~/smoke_seq in SeqEyes and returns what the user sees: the
// opener's own message, or the text, axis labels and error of SeqEyes' page.
async function openSequence(cdp, name) {
  const tab = await openTab(cdp);
  let frame = null;
  cdp.on("Target.attachedToTarget", (params, sid) => {
    if (sid === tab.sessionId && params.targetInfo.type === "iframe") frame = params.sessionId;
  });
  // The page's sandboxed frame has a process of its own.
  await cdp.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }, tab.sessionId);
  // A workspace of its own: files open in several tabs at once.
  await tab.goto(`${BASE_URL}/lab/workspaces/seq-${tab.targetId}/tree/smoke_seq/${encodeURIComponent(name)}?token=${encodeURIComponent(TOKEN)}`);
  const seen = { tab, message: await tab.waitFor(`(() => {
    const viewer = document.querySelector('.scidesktop-seqeyes');
    if (viewer?.querySelector('iframe')) return 'frame';
    return viewer?.innerText || null;
  })()`, 120000) };
  if (seen.message !== "frame") return seen;
  const inFrame = async (expression) => {
    const res = await cdp.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, frame);
    return res.result?.value;
  };
  for (let i = 0; i < 100 && !seen.state; i++) {
    await new Promise((r) => setTimeout(r, 300));
    if (!frame) continue;
    try {
      seen.state = await inFrame(`(() => {
        const alert = document.getElementById('host-alert')?.textContent || '';
        return alert || document.title.startsWith('SeqEyes:') ? { alert, title: document.title } : null;
      })()`);
    } catch { /* frame loading */ }
  }
  if (!seen.state) return seen;
  // Redraw, and note the gradient axis labels of the last drawing, top to bottom.
  Object.assign(seen, await inFrame(`(async () => {
    let peaks = [], last = 0;
    const fillText = CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText = function (text, x, y) {
      if (/mT\\/m/.test(text)) {
        if (y <= last) peaks = [];
        last = y;
        peaks.push(parseFloat(String(text).replace('±', '')));
      }
      return fillText.apply(this, arguments);
    };
    [...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Fit').click();
    await new Promise(r => setTimeout(r, 1000));
    let parentAccess = 'allowed';
    try { window.parent.document.title; } catch (e) { parentAccess = e.name; }
    return {
      peaks, origin, parentAccess, injected: window.PWNED === 1 || document.querySelectorAll('img[onerror]').length > 0,
    };
  })()`));
  return seen;
}

async function checkSeqEyes(cdp) {
  const show = ({ tab, ...seen }) => JSON.stringify(seen);
  // Of the extension only: JupyterLab has uncaught errors of its own.
  const errors = [];
  cdp.on("Runtime.exceptionThrown", ({ exceptionDetails }) => {
    const text = JSON.stringify(exceptionDetails);
    if (text.includes("/extensions/jupyterlab-seqeyes/")) errors.push(text);
  });
  const gre = await openSequence(cdp, "gre.seq");
  if (gre.peaks?.length === 3 && gre.peaks.every((v, i) => Math.abs(v - SEQEYES_PEAKS[i]) <= 0.051)) {
    pass(`SeqEyes shows PyPulseq's peak gradients (${gre.peaks.join("/")} mT/m)`);
  } else {
    fail(`SeqEyes shows PyPulseq's peak gradients (${SEQEYES_PEAKS.join("/")} mT/m)`, show(gre));
  }
  if (gre.origin === "null" && gre.parentAccess === "SecurityError") pass("SeqEyes' page cannot reach JupyterLab");
  else fail("SeqEyes' page cannot reach JupyterLab", show(gre));
  await gre.tab.close();

  // The same sequence with indented lines, then emptied on disk and reloaded.
  const reload = await openSequence(cdp, "indented.seq");
  if (reload.peaks?.length === 3 && reload.peaks.every((v, i) => v === gre.peaks?.[i])) pass("SeqEyes opens a sequence with indented lines");
  else fail("SeqEyes opens a sequence with indented lines", show(reload));
  const saved = await fetch(`${BASE_URL}/api/contents/smoke_seq/indented.seq`, {
    method: "PUT", headers: { Authorization: `token ${TOKEN}` }, body: JSON.stringify({ type: "file", format: "text", content: "" }),
  });
  for (const [selector, label] of [[".lm-MenuBar-itemLabel", /^File$/], [".lm-Menu-itemLabel", /^Reload .*from Disk$/]]) {
    const at = await reload.tab.waitFor(`(() => {
      const r = [...document.querySelectorAll('${selector}')].find(n => ${label}.test(n.textContent.trim()))?.getBoundingClientRect();
      return r?.width > 0 ? { x: r.x + r.width / 2, y: r.y + r.height / 2 } : null;
    })()`, 30000);
    if (at) await reload.tab.clickAt(at.x, at.y);
  }
  if (saved.ok && await reload.tab.waitFor("/file is empty/.test(document.querySelector('.scidesktop-seqeyes')?.innerText || '')", 30000)) {
    pass("SeqEyes shows a file's new contents after Reload from Disk");
  } else {
    fail("SeqEyes shows a file's new contents after Reload from Disk", `HTTP ${saved.status}`);
  }
  await reload.tab.close();

  const ran = [];
  for (let i = 0; i < SEQEYES_HOSTILE.length; i += 4) {
    await Promise.all(SEQEYES_HOSTILE.slice(i, i + 4).map(async (name) => {
      const seen = await openSequence(cdp, name);
      if (seen.injected !== false || (await seen.tab.eval("window.PWNED === 1"))) ran.push(`${name}: ${show(seen)}`);
      await seen.tab.close();
    }));
  }
  if (SEQEYES_HOSTILE.length >= 12 && !ran.length) pass(`SeqEyes ran nothing from ${SEQEYES_HOSTILE.length} hostile files`);
  else fail(`SeqEyes ran nothing from ${SEQEYES_HOSTILE.length} hostile files`, ran.join("\n"));

  for (const [name, expected] of [
    ["empty.seq", /file is empty/], ["binary.seq", /binary file/], ["cut.seq", /no \[BLOCKS\] section/],
    ["broken.seq", /Error loading sequence/], ["many.seq", /251,032 blocks/],
  ]) {
    const seen = await openSequence(cdp, name);
    const said = seen.state?.alert || seen.message || "";
    if (expected.test(said)) pass(`SeqEyes explains ${name}: ${said.split("\n")[0].slice(0, 110)}`);
    else fail(`SeqEyes explains ${name}`, show(seen));
    if (name === "many.seq") {
      await seen.tab.eval("document.querySelector('.scidesktop-seqeyes button')?.click()");
      if (await seen.tab.waitFor("!!document.querySelector('.scidesktop-seqeyes iframe')", 20000)) pass("SeqEyes opens many.seq when asked to");
      else fail("SeqEyes opens many.seq when asked to");
    }
    await seen.tab.close();
  }

  const text = await openTab(cdp);
  await text.goto(`${BASE_URL}/lab/workspaces/seq-${text.targetId}/tree/smoke_seq?token=${encodeURIComponent(TOKEN)}`);
  for (const [selector, label, button] of [
    [".jp-DirListing-itemText", "gre.seq", "right"], [".lm-Menu-itemLabel", "Open With", "left"], [".lm-Menu-itemLabel", "Editor", "left"],
  ]) {
    const at = await text.waitFor(`(() => {
      const item = [...document.querySelectorAll('${selector}')].find(n => n.textContent.trim() === '${label}');
      const r = item?.getBoundingClientRect();
      return r?.width > 0 ? { x: r.x + r.width / 2, y: r.y + r.height / 2 } : null;
    })()`, 60000);
    if (at) await text.clickAt(at.x, at.y, 1, button);
  }
  if (await text.waitFor("/Pulseq sequence file/.test(document.querySelector('.jp-FileEditor')?.innerText || '')", 30000)) {
    pass("A .seq file still opens as text through Open With > Editor");
  } else {
    fail("A .seq file still opens as text through Open With > Editor");
  }
  await text.close();
  if (errors.length) fail("SeqEyes' extension had no uncaught errors", errors.join("\n"));
  else pass("SeqEyes' extension had no uncaught errors");
}

// Double-click a file or choose a particular viewer from its Open With menu.
async function openFromFileBrowser(tab, name, viewer) {
  await tab.eval(`(() => {
    const t = document.querySelector('.jp-SideBar [data-id="filebrowser"]');
    if (t && !t.classList.contains('lm-mod-current')) t.click();
  })()`);
  const pt = await tab.waitFor(`(() => {
    const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
      .find(n => (n.textContent || '').trim() === ${JSON.stringify(name)});
    if (!node) return null;
    node.scrollIntoView({ block: 'center' });
    const r = node.getBoundingClientRect();
    return r.width > 0 && r.height > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
  })()`, 30000);
  if (!pt) {
    const items = await tab.eval(`[...document.querySelectorAll('.jp-DirListing-itemText')].map(n => n.textContent.trim())`);
    fail(`${name} appeared in JupyterLab file browser`, JSON.stringify(items));
    return false;
  }
  if (!viewer) {
    await tab.clickAt(pt.x, pt.y, 2);
    return true;
  }
  await tab.clickAt(pt.x, pt.y, 1, "right");
  for (const label of ["Open With", viewer]) {
    const item = await tab.waitFor(`(() => {
      const node = [...document.querySelectorAll('.lm-Menu-itemLabel')]
        .find(n => n.textContent.trim() === ${JSON.stringify(label)});
      const rect = node?.getBoundingClientRect();
      return rect?.width && { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
    })()`, 10000);
    if (!item) {
      fail(`${label} appeared in the menu for ${name}`);
      return false;
    }
    await tab.clickAt(item.x, item.y);
  }
  return true;
}

async function checkLargeTiff(cdp, lab) {
  await lab.goto(`${BASE_URL}/lab?token=${encodeURIComponent(TOKEN)}`);
  await lab.waitFor("document.querySelector('.jp-LauncherCard-label') !== null", 60000);
  if (!await openFromFileBrowser(lab, "data")) return;
  // Watch the page and Neuroglancer's worker so a full read cannot
  // hide behind a preview from either viewer.
  const chunks = new Map(), pending = new Map(), whole = [], errors = [];
  cdp.on("Target.attachedToTarget", ({ sessionId, targetInfo }, sid) => {
    if (sid === lab.sessionId && targetInfo.type === "worker") {
      // Record the first request even when the worker starts immediately.
      cdp.send("Network.enable", {}, sessionId)
        .finally(() => cdp.send("Runtime.runIfWaitingForDebugger", {}, sessionId))
        .catch(error => errors.push(error.message));
    }
  });
  await cdp.send("Target.setAutoAttach", {
    autoAttach: true, waitForDebuggerOnStart: true, flatten: true, filter: [{ type: "worker" }],
  }, lab.sessionId);
  cdp.on("Network.requestWillBeSent", ({ requestId, request }, sid) => {
    if (!request.url.includes("smoke_large.tiff")) return;
    if (request.url.includes("smoke_large.tiff/-/")) pending.set(`${sid}:${requestId}`, request.url);
    const { pathname, searchParams } = new URL(request.url);
    if ((pathname.endsWith("/smoke_large.tiff") && searchParams.get("content") !== "0") ||
        (pathname.endsWith("/checkpoints") && request.method === "POST")) whole.push(pathname);
  });
  cdp.on("Network.responseReceived", ({ requestId, response }, sid) => {
    if (!response.url.includes("smoke_large.tiff/-/")) return;
    if (response.status !== 200) errors.push(`${response.status} ${response.url}`);
    pending.set(`${sid}:${requestId}`, response.url);
  });
  cdp.on("Network.dataReceived", ({ requestId, dataLength }, sid) => {
    const url = pending.get(`${sid}:${requestId}`);
    if (url?.includes("/c/")) chunks.set(url, (chunks.get(url) || 0) + dataLength);
  });
  cdp.on("Network.loadingFailed", ({ requestId, errorText }, sid) => {
    if (pending.has(`${sid}:${requestId}`)) errors.push(errorText);
  });
  // Both viewers should fit the 2048 x 2048 overview using 4 x 4 uint16 tiles.
  const bytes = () => [...chunks.values()].reduce((sum, n) => sum + n, 0);
  async function checkOverview(label, centre, viewer) {
    chunks.clear();
    pending.clear();
    whole.length = 0;
    errors.length = 0;
    if (!await openFromFileBrowser(lab, "smoke_large.tiff", viewer)) return;
    for (let i = 0; i < 150 && bytes() < 8 * 1024 * 1024 && !whole.length && !errors.length; i++) {
      await new Promise(r => setTimeout(r, 200));
    }
    await pollRenderedPixels(lab, centre, `${label} rendered the large TIFF gradient`);
    if (!whole.length && !errors.length && chunks.size === 16 &&
        [...chunks].every(([url, size]) => size === 512 * 512 * 2 && url.includes("/-/3/c/"))) {
      pass(`${label} opened a 512 MiB TIFF in ${chunks.size} overview tiles (${bytes()} bytes)`);
    } else {
      fail(`${label} streamed a reduced view of a 512 MiB TIFF`, JSON.stringify({ whole, errors, tiles: chunks.size, bytes: bytes() }));
    }
  }
  // Only the centre contains a gradient. The contrast controls can move
  // the panel after the tiles arrive, so locate it for each screenshot.
  await checkOverview("Neuroglancer", () => lab.eval(`(() => {
    const frame = document.querySelector('.jp-NeuroglancerWidget iframe');
    const panel = frame?.contentDocument?.querySelector('.neuroglancer-rendered-data-panel')?.getBoundingClientRect();
    if (!panel?.width || !panel.height) return null;
    const f = frame.getBoundingClientRect();
    return { x: Math.round(f.x + panel.x + panel.width / 2) - 60,
             y: Math.round(f.y + panel.y + panel.height / 2) - 60, width: 120, height: 120 };
  })()`));
  await checkOverview("NiiVue", () => lab.eval(`(() => {
    const panel = document.querySelector('.jp-NiivueWidget canvas')?.getBoundingClientRect();
    if (!panel?.width || !panel.height) return null;
    return { x: Math.round(panel.x + panel.width / 2) - 60,
             y: Math.round(panel.y + panel.height / 2) - 60, width: 120, height: 120 };
  })()`), "NiiVue Viewer");
}

async function main() {
  const browserBin = findBrowser();
  if (!browserBin) {
    console.error("  FAIL  no Chrome/Chromium binary found (set BROWSER_BIN)");
    process.exit(1);
  }
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "scidesktop-cdp-"));
  let proc = null;
  let cdp = null;
  try {
    ({ proc, cdp } = await launchChrome(browserBin, userDataDir));
    if (ONLY_LARGE_TIFF) {
      const lab = await openTab(cdp);
      try {
        await checkLargeTiff(cdp, lab);
        if (lab.errors.length || lab.server5xx.length) {
          fail("Large TIFF opened without browser or server errors", [...lab.errors, ...lab.server5xx].join("\n"));
        }
      } finally {
        await lab.close();
      }
      return;
    }
    if (ONLY_MRSEQ) {
      await checkMrseqNotebook(cdp);
      return;
    }

    // 1. JupyterLab boot, WebGL2 availability, and launcher tiles
    const lab = await openTab(cdp);
    await lab.goto(`${BASE_URL}/lab?token=${encodeURIComponent(TOKEN)}`);
    const expectedCards = ["Applications", "Desktop", "Desktop (voxl)", "scigent.ai", "Sciget Helpers", "Chat", "Slurm Dashboard", "Claude Code", "Codex", "opencode"];
    if (HAS_WEBKNOSSOS) expectedCards.push("WEBKNOSSOS");
    if (HAS_OPENMETADATA) expectedCards.push("OpenMetadata");
    if (HAS_VSCODE) expectedCards.push("VS Code");
    if (HAS_NEUROGLANCER) expectedCards.push("Neuroglancer");
    if (HAS_AI_READY) expectedCards.push("AI Ready Workshop", "Airflow", "MLflow");
    const launcher = await lab.waitFor(`(() => {
      const panel = document.querySelector('#jp-main-dock-panel');
      const cards = [...document.querySelectorAll('.jp-LauncherCard-label')].map(e => e.textContent.trim());
      if (!panel || cards.length < 3) return null;
      const wanted = ${JSON.stringify(expectedCards)};
      if (wanted.every(w => cards.some(c => c.toLowerCase().includes(w.toLowerCase())))) {
        return { cards };
      }
      return null;
    })()`, 60000) || await lab.eval(`(() => {
      const panel = document.querySelector('#jp-main-dock-panel');
      const cards = [...document.querySelectorAll('.jp-LauncherCard-label')].map(e => e.textContent.trim());
      return panel && cards.length >= 3 ? { cards } : null;
    })()`);

    if (launcher) {
      pass(`JupyterLab rendered launcher (${launcher.cards.length} tiles)`);
      for (const expected of expectedCards) {
        if (launcher.cards.some((c) => c.toLowerCase().includes(expected.toLowerCase()))) {
          pass(`launcher offers "${expected}" tile`);
        } else {
          fail(`launcher offers "${expected}" tile`, `saw: ${launcher.cards.join(", ")}`);
        }
      }
      const linksResp = await lab.eval(`(async () => {
        const resp = await fetch(${JSON.stringify(`${BASE_URL}/scidesktop-launcher-links/links`)}, { credentials: 'same-origin' });
        return { ok: resp.ok, status: resp.status, body: resp.ok ? await resp.json() : null };
      })()`);
      const apiLinkIds = (linksResp?.body?.links || []).map((l) => l.id);
      const hasT3ConnectCard = launcher.cards.some((c) => c.toLowerCase().includes("t3 connect"));
      if (linksResp?.ok && !apiLinkIds.includes("t3-connect") && !hasT3ConnectCard) {
        pass('launcher omits separate "T3 Connect" tile (moved into T3 Code sidebar)');
      } else {
        fail('launcher omits separate "T3 Connect" tile', JSON.stringify({ apiLinkIds, cards: launcher.cards }));
      }
      if (HAS_WEBKNOSSOS) {
        if (linksResp?.ok && apiLinkIds.includes("webknossos")) {
          pass("launcher-links API serves WEBKNOSSOS in microdesktop");
        } else {
          fail("launcher-links API serves WEBKNOSSOS in microdesktop", JSON.stringify(linksResp));
        }
      } else {
        const hasWkCard = launcher.cards.some((c) => c.toLowerCase().includes("webknossos"));
        if (linksResp?.ok && !apiLinkIds.includes("webknossos") && !hasWkCard) {
          pass('launcher omits "WEBKNOSSOS" tile outside microdesktop');
        } else {
          fail('launcher omits "WEBKNOSSOS" tile outside microdesktop', JSON.stringify({ apiLinkIds, cards: launcher.cards }));
        }
      }
      if (HAS_OPENMETADATA) {
        if (linksResp?.ok && apiLinkIds.includes("openmetadata")) {
          pass("launcher-links API serves OpenMetadata when enabled");
        } else {
          fail("launcher-links API serves OpenMetadata when enabled", JSON.stringify(linksResp));
        }
      } else {
        const hasOmCard = launcher.cards.some((c) => c.toLowerCase().includes("openmetadata"));
        if (linksResp?.ok && !apiLinkIds.includes("openmetadata") && !hasOmCard) {
          pass('launcher omits "OpenMetadata" tile when not enabled');
        } else {
          fail('launcher omits "OpenMetadata" tile when not enabled', JSON.stringify({ apiLinkIds, cards: launcher.cards }));
        }
      }
      const omopIds = ["atlas", "ares", "data2evidence", "hecate", "ohdsi-shiny"];
      if (HAS_OMOP_SERVICES) {
        const missingOmop = omopIds.filter((id) => !apiLinkIds.includes(id));
        if (linksResp?.ok && missingOmop.length === 0) {
          pass("launcher-links API serves OHDSI service tiles in omopdesktop");
        } else {
          fail("launcher-links API serves OHDSI service tiles in omopdesktop", JSON.stringify({ missingOmop, linksResp }));
        }
      } else {
        const leakedOmop = omopIds.filter((id) => apiLinkIds.includes(id));
        if (linksResp?.ok && leakedOmop.length === 0) {
          pass("launcher omits OHDSI service tiles outside omopdesktop");
        } else {
          fail("launcher omits OHDSI service tiles outside omopdesktop", JSON.stringify({ leakedOmop, apiLinkIds }));
        }
      }
      const ternIds = ["ecoplots", "tern-data-skills"].filter((id) => apiLinkIds.includes(id));
      if (linksResp?.ok && ternIds.length === (HAS_ECOLOGY ? 2 : 0)) {
        pass(`launcher-links API ${HAS_ECOLOGY ? "serves TERN tiles in" : "omits TERN tiles outside"} ecodesktop`);
      } else {
        fail("launcher-links API serves TERN tiles only in ecodesktop", JSON.stringify({ ternIds, linksResp }));
      }
      if (EXPECTED_WEBAPPS_URL) {
        const webappsLink = (linksResp?.body?.links || []).find((l) => l.id === "webapps");
        const hasWebappsCard = launcher.cards.some((c) => c.toLowerCase().includes("webapps"));
        if (
          linksResp?.ok &&
          webappsLink?.url === EXPECTED_WEBAPPS_URL &&
          webappsLink?.icon === "webapps" &&
          hasWebappsCard
        ) {
          pass(`launcher offers "Webapps" tile -> ${EXPECTED_WEBAPPS_URL}`);
        } else {
          fail(
            `launcher offers "Webapps" tile -> ${EXPECTED_WEBAPPS_URL}`,
            JSON.stringify({ webappsLink, cards: launcher.cards })
          );
        }
      }

      // 1a. Verify Scidesktop is first and Coding Agent is last (both visually
      // and in DOM order) and every launcher card renders a visible icon.
      const launcherLayout = await lab.eval(`(async () => {
        const sections = [...document.querySelectorAll('.jp-Launcher-section')].map(sec => {
          const title = (sec.querySelector('.jp-Launcher-sectionTitle')?.textContent || '').trim();
          const sectionRect = sec.getBoundingClientRect();
          const hdrIcon = sec.querySelector('.jp-Launcher-sectionHeader svg, .jp-Launcher-sectionHeader img');
          const hdrRect = hdrIcon ? hdrIcon.getBoundingClientRect() : null;
          const cards = [...sec.querySelectorAll('.jp-LauncherCard')].map(card => {
            const label = (card.querySelector('.jp-LauncherCard-label')?.textContent || '').trim();
            const badge = getComputedStyle(card, '::after');
            const iconBox = card.querySelector('.jp-LauncherCard-icon');
            const svg = iconBox?.querySelector('svg');
            const img = iconBox?.querySelector('img');
            const bgEl = iconBox
              ? [iconBox, ...iconBox.querySelectorAll('*')].find(n => {
                  const bg = getComputedStyle(n).backgroundImage;
                  return bg && bg !== 'none';
                })
              : null;
            const svgImg = svg?.querySelector('image');
            const href = svgImg ? (svgImg.getAttribute('href') || svgImg.getAttributeNS('http://www.w3.org/1999/xlink', 'href') || '') : (img?.getAttribute('src') || '');
            const el = img || svg || bgEl;
            const r = el ? el.getBoundingClientRect() : null;
            return {
              label,
              externalBadge: badge.content.includes('↗') && badge.position === 'absolute' &&
                badge.top !== 'auto' && badge.right !== 'auto' && badge.pointerEvents === 'none',
              hasVisual: Boolean(el && r && r.width >= 16 && r.height >= 16),
              width: r ? Math.round(r.width) : 0,
              height: r ? Math.round(r.height) : 0,
              href,
            };
          });
          return {
            title,
            top: Math.round(sectionRect.top),
            height: Math.round(sectionRect.height),
            cssOrder: getComputedStyle(sec).order,
            headerHasIcon: Boolean(hdrRect && hdrRect.width >= 12 && hdrRect.height >= 12),
            cards,
          };
        });
        const hrefs = [...new Set(sections.flatMap(s => s.cards.map(c => c.href)).filter(Boolean))];
        const fetches = {};
        for (const href of hrefs) {
          try {
            const resp = await fetch(href, { credentials: 'same-origin' });
            const ct = resp.headers.get('content-type') || '';
            const body = await resp.text();
            fetches[href] = { ok: resp.ok, status: resp.status, ct, bytes: body.length };
          } catch (err) {
            fetches[href] = { ok: false, error: String(err) };
          }
        }
        return { sections, fetches };
      })()`);
      const sections = launcherLayout?.sections || [];
      const domTitles = sections.map((s) => s.title);
      const visualSections = [...sections].sort((a, b) => a.top - b.top);
      const visualTitles = visualSections.map((s) => s.title);
      const visualSummary = visualSections.map((s) => `${s.title}@y=${s.top}(order=${s.cssOrder})`).join(" > ");
      if (domTitles[0] === "Scidesktop" && visualTitles[0] === "Scidesktop") {
        pass(`Scidesktop is visually and structurally first (${visualTitles.join(" > ")})`);
      } else {
        fail("Scidesktop is visually and structurally first", `dom: ${domTitles.join(" > ")}\nvisual: ${visualSummary}`);
      }
      if (
        domTitles[domTitles.length - 1] === "Coding Agent"
        && visualTitles[visualTitles.length - 1] === "Coding Agent"
        && visualSections.length >= 2
        && visualSections[visualSections.length - 1].top > visualSections[visualSections.length - 2].top
      ) {
        pass(`Coding Agent is visually and structurally last (${visualSummary})`);
      } else {
        fail("Coding Agent is visually and structurally last", `dom: ${domTitles.join(" > ")}\nvisual: ${visualSummary}`);
      }
      if (JSON.stringify(visualTitles) === JSON.stringify(domTitles)) {
        pass("visual launcher section order matches DOM order");
      } else {
        fail("visual launcher section order matches DOM order", `dom: ${domTitles.join(" > ")}\nvisual: ${visualSummary}`);
      }
      const scidesktopSection = sections.find((s) => s.title === "Scidesktop");
      if (scidesktopSection?.headerHasIcon) {
        pass("Scidesktop section header renders an icon");
      } else {
        fail("Scidesktop section header renders an icon", JSON.stringify(scidesktopSection));
      }
      const allCards = (launcherLayout?.sections || []).flatMap((s) =>
        s.cards.map((c) => ({ ...c, section: s.title }))
      );
      if (HAS_LAUNCHER_FIXTURES) {
        const docs = allCards.find(c => c.label === "Example Docs");
        if (docs?.externalBadge && !allCards.some(c => c.label === "Applications" && c.externalBadge)) {
          pass("external launcher link has a separate corner badge and a plain title");
        } else {
          fail("external launcher link badge", JSON.stringify({ docs, cards: launcher.cards }));
        }
      }
      if (allCards.filter(c => c.label === "Applications" && c.section === "Scidesktop").length === 1 &&
          !allCards.some(c => c.section === "EESSI" || /EESSI|ParaView|GNU Octave/i.test(c.label))) {
        pass("one Applications tile and no EESSI package tiles");
      } else {
        fail("unified Applications tile", JSON.stringify(launcher.cards));
      }
      const missingIcons = allCards.filter((c) => !c.hasVisual);
      if (missingIcons.length === 0) {
        pass(`all ${allCards.length} launcher cards render visible icons`);
      } else {
        fail(
          "all launcher cards render visible icons",
          missingIcons.map((c) => `${c.section}/${c.label} (${c.width}x${c.height})`).join(", ")
        );
      }
      const badFetches = Object.entries(launcherLayout?.fetches || {}).filter(
        ([, f]) => !f?.ok || !(f.bytes > 20) || !/image|svg/i.test(f.ct || "")
      );
      if (badFetches.length === 0) {
        pass(`all ${Object.keys(launcherLayout?.fetches || {}).length} launcher icon URLs returned valid image payloads`);
      } else {
        fail("all launcher icon URLs returned valid image payloads", JSON.stringify(badFetches));
      }
      const proxyMustHaveHref = ["Desktop", "Desktop (voxl)", "scigent.ai"];
      if (HAS_VSCODE) proxyMustHaveHref.push("VS Code");
      const seenProxyHrefs = new Set();
      for (const want of proxyMustHaveHref) {
        const card = allCards.find((c) => c.section === "Scidesktop" && c.label.toLowerCase().startsWith(want.toLowerCase()) && (want !== "Desktop" || !c.label.toLowerCase().includes("voxl")));
        const f = card?.href ? launcherLayout.fetches[card.href] : null;
        if (card?.hasVisual && card.href && f?.ok && f.bytes > 20 && /image|svg/i.test(f.ct)) {
          seenProxyHrefs.add(card.href);
          pass(`"${want}" launcher icon loaded (${card.href}, ${f.bytes} bytes)`);
        } else {
          fail(`"${want}" launcher icon loaded`, JSON.stringify({ card, fetch: f }));
        }
      }
      if (seenProxyHrefs.size === proxyMustHaveHref.length) {
        pass(`distinct proxy icons resolved for ${proxyMustHaveHref.join(", ")}`);
      } else {
        fail("distinct proxy icons resolved", `unique=${seenProxyHrefs.size}, expected=${proxyMustHaveHref.length}`);
      }
    } else {
      fail("JupyterLab rendered launcher");
    }

    const webgl2 = await lab.eval(`(() => {
      const c = document.createElement('canvas');
      const gl = c.getContext('webgl2');
      return gl ? gl.getParameter(gl.VERSION) : null;
    })()`);
    if (webgl2) pass(`WebGL2 active (${webgl2})`);
    else fail("WebGL2 active in headless Chrome");

    // 1b. Sciget Helpers startup tab (opened in background without stealing focus)
    const helpersTab = await lab.waitFor(`(() => {
      const tabs = [...document.querySelectorAll('.lm-TabBar-tabLabel')]
        .filter(n => n.textContent.trim() === 'Sciget Helpers');
      if (tabs.length === 0) return null;
      const r = tabs[0].getBoundingClientRect();
      return { count: tabs.length, x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
    })()`, 15000);
    if (helpersTab && helpersTab.count === 1) {
      pass("Sciget Helpers tab opened once in background on fresh startup");
      await lab.clickAt(helpersTab.x, helpersTab.y, 1);
      const helpersRendered = await lab.waitFor(`(() => {
        const panel = document.querySelector('.jp-ScigetHelpers');
        if (!panel) return null;
        const text = panel.textContent || '';
        return text.includes('Sciget Helpers') && text.includes('Environment & Resources') && text.includes('CPUs / RAM') ? text.slice(0, 200) : null;
      })()`, 15000);
      if (helpersRendered) {
        pass("Sciget Helpers panel rendered live overview from API");
        const toggles = await lab.eval(`(() => {
          const details = document.querySelector('.jp-ScigetHelpers details[data-section="components"]');
          const summary = details?.querySelector('summary');
          const item = details?.querySelector('li code');
          if (!summary || !item || item.checkVisibility()) return false;
          summary.click();
          const visible = item.checkVisibility() && item.textContent.trim().length > 0;
          summary.click();
          return visible && !item.checkVisibility();
        })()`);
        if (toggles) pass("Sciget Helpers expands and collapses the installed component list");
        else fail("Sciget Helpers expands and collapses the installed component list");
        // Click "Run Environment Check" to verify real browser cookie+XSRF POST end-to-end.
        const checkBtn = await lab.eval(`(() => {
          const b = [...document.querySelectorAll('.jp-ScigetHelpers button')]
            .find(n => n.textContent.trim() === 'Run Environment Check');
          if (!b) return null;
          b.scrollIntoView({ block: 'center' });
          const r = b.getBoundingClientRect();
          return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`);
        if (checkBtn) {
          await lab.clickAt(checkBtn.x, checkBtn.y, 1);
          const checkDone = await lab.waitFor(`(() => {
            const badges = [...document.querySelectorAll('.jp-ScigetHelpers-badge')].map(n => n.textContent.trim());
            return badges.some(b => ['PASS', 'SKIP', 'FAIL'].includes(b)) ? badges : null;
          })()`, 30000);
          if (checkDone) pass(`Sciget Helpers browser check POST rendered badges (${checkDone.join(', ')})`);
          else fail("Sciget Helpers browser check POST rendered badges");
        } else {
          fail("Sciget Helpers Run Environment Check button found");
        }
      } else {
        fail("Sciget Helpers panel rendered live overview from API");
      }
    } else {
      fail("Sciget Helpers tab opened once in background on fresh startup", JSON.stringify(helpersTab));
    }

    // 2. Domain viewers inside JupyterLab (NiiVue on neurodesktop; Neuroglancer OME-Zarr on microdesktop)
    if (HAS_NIIVUE) {
      await lab.eval(`(() => {
        const tab = document.querySelector('.jp-SideBar [data-id="filebrowser"]');
        if (tab && !tab.classList.contains('lm-mod-current')) tab.click();
      })()`);
      const filePt = await lab.waitFor(`(() => {
        const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
          .find(n => (n.textContent || '').includes('smoke_brain.nii.gz'));
        if (!node) return null;
        node.scrollIntoView({ block: 'center' });
        const r = node.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return null;
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`, 30000);

      if (filePt) {
        await lab.clickAt(filePt.x, filePt.y, 2);
        const niivueRect = await lab.waitFor(`(() => {
          const el = document.querySelector('.jp-NiivueWidget iframe');
          if (!el) return null;
          const r = el.getBoundingClientRect();
          if (r.width < 150 || r.height < 150) return null;
          return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
        })()`, 30000);
        if (niivueRect) {
          await pollRenderedPixels(lab, niivueRect, "NiiVue rendered NIfTI volume pixels");
        } else {
          fail("NiiVue opened smoke_brain.nii.gz on double-click");
        }
      } else {
        const items = await lab.eval(`[...document.querySelectorAll('.jp-DirListing-itemText')].map(n => n.textContent.trim())`);
        fail("smoke_brain.nii.gz appeared in JupyterLab file browser", JSON.stringify(items));
      }
      if (await openFromFileBrowser(lab, "smoke_calibrated.tif", "NiiVue Viewer")) {
        const spacing = await lab.waitFor(`(() => {
          const frame = [...document.querySelectorAll('.jp-NiivueWidget iframe')].find(el => el.clientWidth);
          return frame?.contentDocument?.body?.innerText.match(/64 x 64 x 8, voxelsize: ([^\\n]+)/)?.[1];
        })()`, 30000);
        if (spacing?.trim() === "100 x 100 x 200 µm") pass("NiiVue preserves ImageJ voxel spacing in micrometres");
        else fail("NiiVue preserved 100 x 100 x 200 micrometre spacing", spacing);
      }
    }

    // Upstream's extension lays CIFTI data out wrongly on a surface
    // (components/jupyterlab-niivue/patch_niivue.py).
    if (HAS_NIIVUE) {
      const tractPt = await lab.waitFor(`(() => {
        const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
          .find(n => (n.textContent || '').trim() === 'smoke_tract.trk');
        if (!node) return null;
        node.scrollIntoView({ block: 'center' });
        const r = node.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return null;
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`, 30000);
      if (tractPt) await lab.clickAt(tractPt.x, tractPt.y, 2);
      const tractFrame = `[...document.querySelectorAll('.jp-NiivueWidget iframe')].find(f => f.getBoundingClientRect().width > 150
        && /smoke_tract\\.trk/i.test(f.contentDocument?.body?.innerText || ''))`;
      const tractRect = tractPt && await lab.waitFor(`(() => {
        const el = ${tractFrame};
        if (!el || !/Number of Points: [1-9]/.test(el.contentDocument.body.innerText)) return null;
        const r = el.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
      })()`, 30000);
      if (tractRect) {
        await pollRenderedPixels(lab, tractRect, "NiiVue rendered tractogram pixels");
        // The smallest dscalar file: a NIfTI-2 header with intent 3006, and 60 float32 values.
        await lab.eval(`(() => {
          const data = new ArrayBuffer(544 + 240), h = new DataView(data);
          h.setInt32(0, 540, true);
          new Uint8Array(data).set([110, 43, 50, 0, 13, 10, 26, 10], 4);
          h.setInt16(12, 16, true);
          h.setInt16(14, 32, true);
          [6, 1, 1, 1, 1, 1, 60, 1].forEach((n, i) => { h.setBigInt64(16 + 8 * i, BigInt(n), true); h.setFloat64(104 + 8 * i, 1, true); });
          h.setBigInt64(168, 544n, true);
          h.setInt32(504, 3006, true);
          ${tractFrame}.contentWindow.postMessage({ type: 'addMeshOverlay', body: { index: 0, uri: 'smoke.dscalar.nii', data } }, '*');
        })()`);
        const refused = await lab.waitFor(`/cannot place CIFTI/.test(${tractFrame}?.contentDocument.body.innerText || '') || null`, 10000);
        if (refused) pass("NiiVue refuses CIFTI data on a surface");
        else fail("NiiVue refuses CIFTI data on a surface", await lab.eval(`${tractFrame}?.contentDocument.body.innerText || ''`));
        // The page that says a file could not be read shows its name as text.
        cdp.on("Fetch.requestPaused", ({ requestId }, sid) => {
          cdp.send("Fetch.fulfillRequest", { requestId, responseCode: 404 }, sid).catch(() => {});
        });
        await cdp.send("Fetch.enable", { patterns: [{ urlPattern: "*/files/smoke_tract_*" }] }, lab.sessionId);
        const namePt = await lab.waitFor(`(() => {
          const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
            .find(n => (n.textContent || '').trim() === 'smoke_tract_<b>.trk');
          if (!node) return null;
          node.scrollIntoView({ block: 'center' });
          const r = node.getBoundingClientRect();
          return r.width && r.height ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`, 10000);
        if (namePt) await lab.clickAt(namePt.x, namePt.y, 2);
        const errorBody = `[...document.querySelectorAll('.jp-NiivueWidget iframe')].find(f => f.clientWidth)?.contentDocument?.body`;
        const escaped = namePt && await lab.waitFor(`(() => {
          const body = ${errorBody};
          return body?.innerText.includes('Failed to load image') && body.innerHTML.includes('smoke_tract_&lt;b&gt;.trk');
        })()`, 15000);
        if (escaped) pass("NiiVue escapes file names");
        else fail("NiiVue escapes file names in the error tile",
          namePt ? await lab.eval(`${errorBody}?.innerText?.slice(0, 500) || 'no visible error tile'`) : "test file missing");
        await cdp.send("Fetch.disable", {}, lab.sessionId);
      } else {
        const dialog = await lab.eval(`document.querySelector('.jp-Dialog')?.innerText || ''`);
        fail("NiiVue opened smoke_tract.trk on double-click", dialog);
        await lab.eval(`document.querySelector('.jp-Dialog button')?.click()`);
      }
    }

    // The background map needs the internet; the features do not.
    if (HAS_GEOJSON && await openFromFileBrowser(lab, "smoke_sites.geojson")) {
      const drawn = await lab.waitFor(`(() => {
        const map = document.querySelector('.jp-RenderedGeoJSON.leaflet-container');
        const area = map?.querySelector('path.leaflet-interactive')?.getBoundingClientRect();
        const marker = map?.querySelector('img.leaflet-marker-icon');
        return area?.width > 50 && area.height > 50 && marker?.naturalWidth > 0;
      })()`, 30000);
      if (drawn) pass("GeoJSON viewer drew a polygon and a marker on double-click");
      else fail("GeoJSON viewer drew a polygon and a marker on double-click");
    }

    if (HAS_H5WEB && await openFromFileBrowser(lab, "smoke_grid.nc")) {
      const variable = await lab.waitFor(`(() => {
        const node = [...document.querySelectorAll('[role="treeitem"]')].find(n => n.textContent.trim() === 'temperature');
        const r = node?.getBoundingClientRect();
        return r?.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
      })()`, 30000);
      if (variable) {
        await lab.clickAt(variable.x, variable.y, 1);
        const plot = await lab.waitFor(`(() => {
          const r = document.querySelector('.lm-DockPanel-widget:not(.lm-mod-hidden) canvas[data-engine]')?.getBoundingClientRect();
          return r?.width > 150 && r.height > 150
            ? { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) } : null;
        })()`, 30000);
        if (plot) await pollRenderedPixels(lab, plot, "H5Web plotted a compressed NetCDF-4 variable", (s) => s.distinctColors >= 20);
        else fail("H5Web plotted a compressed NetCDF-4 variable");
      } else {
        fail("H5Web listed the variables of smoke_grid.nc on double-click");
      }
    }

    if (HAS_NEUROGLANCER) {
      await lab.eval(`(() => {
        const tab = document.querySelector('.jp-SideBar [data-id="filebrowser"]');
        if (tab && !tab.classList.contains('lm-mod-current')) tab.click();
      })()`);
      const zarrPt = await lab.waitFor(`(() => {
        const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
          .find(n => (n.textContent || '').trim() === 'smoke_micro.ome.zarr');
        if (!node) return null;
        node.scrollIntoView({ block: 'center' });
        const r = node.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return null;
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`, 30000);

      if (zarrPt) {
        await lab.clickAt(zarrPt.x, zarrPt.y, 1, "right");
        const menuPt = await lab.waitFor(`(() => {
          const item = [...document.querySelectorAll('.lm-Menu-itemLabel')]
            .find(n => n.textContent.trim() === 'Open in Neuroglancer' && !n.closest('.lm-mod-disabled'));
          if (!item) return null;
          const r = item.getBoundingClientRect();
          return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`, 15000);
        if (menuPt) {
          await lab.clickAt(menuPt.x, menuPt.y, 1);
          const ngInfo = await lab.waitFor(`(() => {
            const el = document.querySelector('.jp-NeuroglancerWidget iframe');
            if (!el || !el.src.includes('/neuroglancer/')) return null;
            const r = el.getBoundingClientRect();
            if (r.width < 150 || r.height < 150) return null;
            return { src: el.src, rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) } };
          })()`, 30000);
          if (ngInfo && ngInfo.src.includes("zarr2") && ngInfo.src.includes("smoke_micro.ome.zarr")) {
            await pollRenderedPixels(lab, ngInfo.rect, "Neuroglancer rendered OME-Zarr volume pixels");
          } else {
            fail("Neuroglancer opened smoke_micro.ome.zarr via zarr2://", JSON.stringify(ngInfo));
          }
        } else {
          const menuItems = await lab.eval(`[...document.querySelectorAll('.lm-Menu-itemLabel')].map(n => n.textContent.trim())`);
          fail('"Open in Neuroglancer" appeared in folder context menu', JSON.stringify(menuItems));
        }
      } else {
        const items = await lab.eval(`[...document.querySelectorAll('.jp-DirListing-itemText')].map(n => n.textContent.trim())`);
        fail("smoke_micro.ome.zarr appeared in JupyterLab file browser", JSON.stringify(items));
      }

      // A double-click opens a colour TIFF as one colour layer, and says why a broken file cannot be shown.
      await openFromFileBrowser(lab, "smoke_rgb.tif");
      const tiffRect = await lab.waitFor(`(() => {
        const el = [...document.querySelectorAll('.jp-NeuroglancerWidget iframe')]
          .find(n => n.src.includes('/neuroglancer-tiff/smoke_rgb.tif') || decodeURIComponent(n.src).includes('/neuroglancer-tiff/smoke_rgb.tif'));
        if (!el || !decodeURIComponent(el.src).includes('"c^"')) return null;
        const r = el.getBoundingClientRect();
        return r.width > 150 && r.height > 150 ? { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) } : null;
      })()`, 30000);
      if (tiffRect) await pollRenderedPixels(lab, tiffRect, "Neuroglancer rendered a TIFF on double-click");
      else fail("Neuroglancer opened smoke_rgb.tif on double-click");

      await openFromFileBrowser(lab, "smoke_cut.svs");
      const message = await lab.waitFor(`document.querySelector('.jp-NeuroglancerWidget-message')?.textContent`, 30000);
      if (message?.includes("incomplete")) pass(`Neuroglancer explains a broken slide ("${message}")`);
      else fail("Neuroglancer explained why smoke_cut.svs cannot be shown", JSON.stringify(message));
    }

    if (HAS_DICOM_PHOTO) {
      await lab.eval(`(() => {
        const tab = document.querySelector('.jp-SideBar [data-id="filebrowser"]');
        if (tab && !tab.classList.contains('lm-mod-current')) tab.click();
      })()`);
      const photoPt = await lab.waitFor(`(() => {
        const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
          .find(n => (n.textContent || '').trim() === 'smoke_photo.dcm');
        if (!node) return null;
        node.scrollIntoView({ block: 'center' });
        const r = node.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return null;
        return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
      })()`, 30000);
      if (photoPt) await lab.clickAt(photoPt.x, photoPt.y, 2);
      const photoRect = photoPt && await lab.waitFor(`(() => {
        const el = [...document.querySelectorAll('.jp-NiivueWidget iframe')].find(f => f.getBoundingClientRect().width > 150);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
      })()`, 30000);
      if (photoRect) {
        // The colours browser-smoke.sh wrote into smoke_photo.dcm.
        const colours = [[210, 165, 140], [90, 50, 35], [200, 30, 60], [40, 90, 190]];
        let shares = [];
        for (let i = 0; i < 60 && !(shares.length && shares.every((s) => s > 0.02)); i++) {
          await new Promise((r) => setTimeout(r, 500));
          const stats = pngColorStats(await lab.screenshotClip(photoRect));
          shares = colours.map((c) => stats.share(c));
        }
        const seen = shares.map((s, i) => `rgb(${colours[i]}) ${(100 * s).toFixed(1)}%`).join(", ");
        if (shares.every((s) => s > 0.02)) pass(`NiiVue drew smoke_photo.dcm in its own colours (${seen})`);
        else fail("NiiVue drew smoke_photo.dcm in its own colours", seen);

        // Tiles drawn as a stack look like a volume (components/jupyterlab-niivue/patch_niivue.py).
        const visible = `[...document.querySelectorAll('.jp-NiivueWidget iframe')].find(f => f.getBoundingClientRect().width > 150)`;
        const tiles = `${visible}?.contentDocument?.body?.innerText || ''`;
        await openFromFileBrowser(lab, "smoke_tiles.dcm");
        const refused = await lab.waitFor(`/is a whole-slide image/.test(${tiles}) || null`, 30000);
        if (refused) pass("NiiVue refuses a DICOM whole-slide image");
        else fail("NiiVue refuses a DICOM whole-slide image", await lab.eval(tiles));

        // Add Image > DICOM Folder hands over all files at once.
        await openFromFileBrowser(lab, "smoke_photo.dcm");
        const folder = await lab.waitFor(`(async () => {
          const f = ${visible};
          if (!/matrix size/.test(f?.contentDocument?.body?.innerText || '')) return null;
          const uri = ['smoke_tiles.dcm', 'smoke_photo.dcm'];
          const data = await Promise.all(uri.map(n => fetch('${BASE_URL}/files/' + n).then(r => r.arrayBuffer())));
          f.contentWindow.postMessage({ type: 'addImage', body: { uri, data } }, '*');
          return true;
        })()`, 30000);
        const mixed = folder && await lab.waitFor(`(t => /is a whole-slide image/.test(t)
          && t.match(/VAL\\s+\\d/g)?.length === 2 || null)(${tiles})`, 30000);
        if (mixed) pass("NiiVue opens the other files of a DICOM folder that has a whole-slide image");
        else fail("NiiVue opens the other files of a DICOM folder that has a whole-slide image", await lab.eval(tiles));
      } else {
        const dialog = await lab.eval(`document.querySelector('.jp-Dialog')?.innerText || ''`);
        fail("NiiVue opened smoke_photo.dcm on double-click", dialog);
        await lab.eval(`document.querySelector('.jp-Dialog button')?.click()`);
      }
    }

    if (HAS_TABULAR_VIEWER) {
      await lab.eval(`(() => {
        const tab = document.querySelector('.jp-SideBar [data-id="filebrowser"]');
        if (tab && !tab.classList.contains('lm-mod-current')) tab.click();
      })()`);
      const openTable = async (name) => {
        const filePt = await lab.waitFor(`(() => {
          const node = [...document.querySelectorAll('.jp-DirListing-itemText')]
            .find(n => (n.textContent || '').trim() === '${name}');
          if (!node) return null;
          node.scrollIntoView({ block: 'center' });
          const r = node.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) return null;
          return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
        })()`, 30000);
        if (filePt) await lab.clickAt(filePt.x, filePt.y, 2);
        else fail(`${name} appeared in JupyterLab file browser`);
        return filePt;
      };
      const shown = `[...document.querySelectorAll('.jp-TabularDataViewer')].find(n => n.getBoundingClientRect().width > 0)`;
      if (await openTable("smoke_table.parquet")) {
        const cells = await lab.waitFor(`(() => {
          const text = [...document.querySelectorAll('.jp-TabularDataViewer-cell')].map(n => n.textContent.trim());
          return text.includes('9007199254740993') && text.includes('Karawatha') ? text : null;
        })()`, 60000);
        if (cells) pass("tabular viewer shows a Parquet file's values on double-click");
        else fail("tabular viewer shows a Parquet file's values on double-click", await lab.eval(
          `document.querySelector('.jp-TabularDataViewer')?.innerText.slice(0, 300) ?? 'no viewer opened'`));
      }
      if (await openTable("smoke_tables.sqlite")) {
        // The grid is 60 pixels wide with no columns, too narrow to read the error in.
        const widths = await lab.waitFor(`(() => {
          const error = ${shown}?.querySelector('.jp-TabularDataViewer-error');
          return error?.textContent.includes('too large to preview')
            ? [error.getBoundingClientRect().width, ${shown}.getBoundingClientRect().width] : null;
        })()`, 60000);
        if (widths && widths[0] > widths[1] / 2) pass("tabular viewer says across its width that a table is too large");
        else fail("tabular viewer says across its width that a table is too large", widths
          ? `${widths[0]} of ${widths[1]} pixels`
          : await lab.eval(`${shown}?.innerText.slice(0, 300) ?? 'no viewer opened'`));
        await lab.eval(`[...(${shown}?.querySelectorAll('button') ?? [])].find(n => n.textContent.trim() === 'small')?.click()`);
        const small = await lab.waitFor(`[...(${shown}?.querySelectorAll('.jp-TabularDataViewer-cell') ?? [])]
          .some(n => n.textContent.trim() === 'Boondall')`, 30000);
        if (small) pass("tabular viewer opens the other table of a database whose first is too large");
        else fail("tabular viewer opens the other table of a database whose first is too large", await lab.eval(
          `${shown}?.innerText.slice(0, 300) ?? 'no viewer opened'`));
      }
    }

    // 3. Jupyter AI Chat UI + ACP personas (OpenCode, Codex, Claude)
    // Switch back to the Launcher tab and click the Chat launcher card.
    const launcherTab = await lab.eval(`(() => {
      const t = [...document.querySelectorAll('.lm-TabBar-tabLabel')].find(n => n.textContent.trim() === 'Launcher');
      if (!t) return null;
      const r = t.getBoundingClientRect();
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
    })()`);
    if (launcherTab) await lab.clickAt(launcherTab.x, launcherTab.y, 1);

    const chatCard = await lab.waitFor(`(() => {
      const label = [...document.querySelectorAll('.jp-LauncherCard-label')]
        .find(n => n.textContent.trim().toLowerCase() === 'chat');
      if (!label) return null;
      const card = label.closest('.jp-LauncherCard') || label;
      card.scrollIntoView({ block: 'center' });
      const r = card.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return null;
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
    })()`, 15000);

    if (chatCard) {
      await lab.clickAt(chatCard.x, chatCard.y, 1);
      // Confirm creation dialog if JupyterLab prompts for a chat filename.
      const okBtn = await lab.waitFor(`(() => {
        const b = document.querySelector('.jp-Dialog-button.jp-mod-accept');
        if (!b) return null;
        const r = b.getBoundingClientRect();
        return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
      })()`, 3000);
      if (okBtn) await lab.clickAt(okBtn.x, okBtn.y, 1);

      const chatInput = await lab.waitFor(`(() => {
        const el = document.querySelector('.jp-chat-input-container textarea[placeholder]')
          || document.querySelector('.jp-chat-input-container textarea');
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
      })()`, 30000);

      if (chatInput) {
        pass("Jupyter AI Chat panel opened from Launcher");
        // The persona selector in the chat toolbar names the selected agent, "No one"
        // when there is none. Give the chat time to start its personas, then open
        // the selector to verify all 3 appear.
        const selected = `document.querySelector('[class*="-persona-btn"]')?.textContent.trim()`;
        if (await lab.waitFor(`${selected} === 'OpenCode'`, 15000)) pass("A new chat has OpenCode selected");
        else fail("A new chat has OpenCode selected", String(await lab.eval(selected)));
        await new Promise((r) => setTimeout(r, 1500));
        const personaBtn = await lab.eval(`(() => {
          const btn = [...document.querySelectorAll('.jp-chat-input-toolbar button, .jp-chat-widget button')]
            .find(b => /no one|persona|claude|codex|opencode/i.test(b.textContent || b.getAttribute('aria-label') || ''));
          if (!btn) return null;
          const r = btn.getBoundingClientRect();
          return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`);
        if (personaBtn) {
          await lab.clickAt(personaBtn.x, personaBtn.y, 1);
        } else {
          await lab.clickAt(chatInput.x, chatInput.y, 1);
          await lab.typeAtSign();
        }
        const foundPersonas = await lab.waitFor(`(() => {
          const text = (document.body.innerText || '').toLowerCase();
          const found = ['opencode', 'codex', 'claude'].filter(p => text.includes(p));
          return found.length === 3 ? found : null;
        })()`, 15000, 400);
        if (foundPersonas) {
          pass(`Jupyter AI Chat offers all 3 agent personas (${foundPersonas.join(", ")})`);
        } else {
          const domHint = await lab.eval(`(() => {
            const items = [...document.querySelectorAll('[role="option"], [role="menuitem"], [role="listbox"], .MuiMenu-list, .jp-chat-input-toolbar')].map(e => e.textContent.trim()).filter(Boolean);
            return items.slice(0, 10).join(' | ') || (document.body.innerText || '').slice(-400);
          })()`);
          fail("Jupyter AI Chat offers OpenCode, Codex, and Claude personas", domHint);
        }
      } else {
        fail("Jupyter AI Chat panel opened from Launcher");
      }
    } else {
      fail("Chat launcher card clickable");
    }

    // jupyterlmod bundles a second server-proxy plugin, which must stay inactive
    // (components/jupyter-env/patches/jupyterlmod_single_server_proxy.py).
    if (await lab.waitFor(`!!document.querySelector('#module-jupyterlab')`, 15000)) {
      pass("Lmod module browser is in the sidebar");
    } else {
      fail("Lmod module browser is in the sidebar");
    }
    // Each activation of the plugin asks for the server list once.
    if (lab.proxyActivations.length === 1) pass("jupyter-server-proxy activated once");
    else fail("jupyter-server-proxy activated once", `activations: ${lab.proxyActivations.length}`);

    if (lab.server5xx.length === 0) pass("JupyterLab + viewers + Chat had zero HTTP 5xx responses");
    else fail("JupyterLab + viewers + Chat had zero HTTP 5xx responses", lab.server5xx.join("\n"));
    await lab.close();

    // The smoke container exposes offline EESSI shortcuts even without a mount.
    const apps = await openTab(cdp);
    await apps.goto(`${BASE_URL}/lab/workspaces/apps?reset&token=${encodeURIComponent(TOKEN)}`);
    const opened = await apps.waitFor(`(() => {
      const label = [...document.querySelectorAll('.jp-LauncherCard-label')]
        .find(n => n.textContent.trim() === 'Applications');
      if (!label) return false;
      label.click();
      return true;
    })()`, 30000);
    const application = opened && await apps.waitFor(`(() => {
      const search = document.querySelector('.sd-apps input[type=search]');
      if (!search || !document.querySelector('.sd-apps-row')) return null;
      search.value = 'paraview';
      search.dispatchEvent(new Event('input'));
      const first = document.querySelector('.sd-apps-row');
      return first?.querySelector('h3')?.textContent.startsWith('ParaView') &&
        first.querySelector('.sd-apps-start')?.textContent === 'Open';
    })()`, 15000);
    if (application) pass("Applications searches and offers a direct ParaView launch");
    else fail("Applications searches the desktop catalog");
    if (HAS_LAUNCHER_FIXTURES && application) {
      const formatted = await apps.eval(`(() => {
        const search = document.querySelector('.sd-apps input[type=search]');
        search.value = 'inspect voxels';
        search.dispatchEvent(new Event('input'));
        const row = [...document.querySelectorAll('.sd-apps-row')]
          .find(r => r.querySelector('h3')?.textContent === 'Example viewer');
        const desc = row?.querySelector('.sd-apps-description');
        const code = desc?.querySelector('code');
        const bold = desc?.querySelector('strong');
        const link = desc?.querySelector('a');
        return code && bold && link && desc.title === 'Inspect voxels with Docs' &&
          getComputedStyle(code).fontFamily !== getComputedStyle(desc).fontFamily &&
          Number(getComputedStyle(bold).fontWeight) > Number(getComputedStyle(desc).fontWeight) &&
          link.href === 'https://example.org/docs' && getComputedStyle(link).textDecorationLine.includes('underline');
      })()`);
      if (formatted) pass("Applications searches across formatted words and displays code, emphasis and a link");
      else fail("Applications rendered the formatted shortcut description");
    }
    const appIcons = await apps.eval(`(async () => {
      const base = ${JSON.stringify(BASE_URL)};
      const loadImg = (path) => new Promise((resolve) => {
        const img = new Image();
        img.onload = () => resolve({ ok: true, w: img.naturalWidth, h: img.naturalHeight });
        img.onerror = () => resolve({ ok: false, w: 0, h: 0 });
        img.src = base + "/" + path;
      });
      return {
        png: await loadImg("scidesktop/applications/icons/datalad.png"),
        svg: await loadImg("scidesktop/applications/icons/napari.svg"),
        missing: await loadImg("scidesktop/applications/icons/does-not-exist.png"),
      };
    })()`);
    if (appIcons?.png?.ok && appIcons.png.w > 0 && appIcons?.svg?.ok && appIcons.svg.w > 0 && !appIcons?.missing?.ok) {
      pass(`Applications PNG (${appIcons.png.w}x${appIcons.png.h}) and SVG (${appIcons.svg.w}x${appIcons.svg.h}) icons load in Chromium`);
    } else {
      fail("Applications PNG and SVG icons load in Chromium", JSON.stringify(appIcons));
    }
    if (apps.server5xx.length === 0) pass("Applications workspace had zero HTTP 5xx responses");
    else fail("Applications workspace had zero HTTP 5xx responses", apps.server5xx.join("\n"));
    await apps.close();

    // 3b. Open scigent.ai inside JupyterLab's iframe from a clean Launcher
    // workspace while T3 is still cold so Chromium exercises both the 503
    // starting page (and its meta refresh) and the 200 app shell under
    // JupyterHub's frame-ancestors CSP, isolated from Chat's tab/menu state.
    const scigentLab = await openTab(cdp);
    await scigentLab.goto(`${BASE_URL}/lab/workspaces/scigent?reset&token=${encodeURIComponent(TOKEN)}`);
    const scigentCard = await scigentLab.waitFor(`(() => {
      const label = [...document.querySelectorAll('.jp-LauncherCard-label')]
        .find(n => n.textContent.trim().toLowerCase() === 'scigent.ai');
      if (!label) return null;
      const card = label.closest('.jp-LauncherCard') || label;
      card.scrollIntoView({ block: 'center' });
      const r = card.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return null;
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
    })()`, 60000);
    if (scigentCard) {
      // Track exceptions from clicking the tile onward (ignoring pre-existing
      // JupyterLab boot messages like server-proxy command re-registration).
      const scigentErrStart = scigentLab.errors.length;
      await scigentLab.clickAt(scigentCard.x, scigentCard.y, 1);
      const iframeOk = await scigentLab.waitFor(`(() => {
        const frame = [...document.querySelectorAll('iframe')]
          .find(f => (f.getAttribute('src') || '').includes('t3-code'));
        if (!frame) return null;
        try {
          const doc = frame.contentDocument;
          const win = frame.contentWindow;
          if (!doc || !doc.body || !win) return null;
          const root = doc.querySelector('#root');
          const boot = doc.querySelector('#boot-shell');
          const bootVisible = Boolean(
            boot && win.getComputedStyle(boot).display !== 'none' && boot.getBoundingClientRect().height > 0
          );
          const txt = (root?.innerText || '').trim();
          if (!root || bootVisible || root.childElementCount === 0 || !txt || txt.includes('T3 Code is starting')) {
            return null;
          }
          return { src: frame.getAttribute('src'), len: txt.length };
        } catch {
          return null;
        }
      })()`, 60000);
      if (iframeOk) {
        pass(`scigent.ai tile rendered T3 Code inside JupyterLab iframe (${iframeOk.len} chars)`);
        // Use the real proxy frame and adapter without sending a sign-in request.
        const signInPopup = await scigentLab.eval(`(() => {
          const app = document.querySelector('iframe[src*="t3-code"]').contentWindow;
          const host = app.__t3CodePopupHost;
          const auth = 'https://accounts.google.com/o/oauth2/auth';
          return typeof host === 'function' && host(auth + '?state=fixture') === window &&
            ['https://accounts.google.com/o/oauth2/v2/auth', 'https://claude.ai/oauth/authorize?code=true',
             'https://claude.com/cai/oauth/authorize?code=true',
             'https://platform.claude.com/oauth/authorize'].every(url => host(url) === window) &&
            ['https://claude.ai/', 'https://claude.com/', 'https://claude.com.example.org/cai/oauth/authorize',
             auth.replace('https:', 'http:'), auth.replace('.com/', '.com.example.org/'),
             auth.replace('.com/', '.com:8443/'), auth.replace('accounts', 'user@accounts'),
             auth + '/other', '/user/test/', 'about:blank'].every(url => host(url) === app);
        })()`);
        if (signInPopup) {
          pass("only Google and Claude authorization use the JupyterLab window for its popup");
          await checkGooglePopup(scigentLab);
        } else fail("provider authorization popup routing in the SciGent iframe");

        // Exercise the T3 Connect sidebar button from inside the sandboxed
        // JupyterLab iframe: it must escape the iframe sandbox so external
        // COOP pages (accounts.t3.codes/device) can load from the opened tab.
        const iframeReady = await scigentLab.waitFor(`(() => {
          const frame = document.querySelector('iframe[src*="t3-code"]');
          const doc = frame?.contentDocument;
          const win = frame?.contentWindow;
          if (!doc || !win) return false;
          if (doc.querySelector('[data-slot="sidebar-footer"]')) return true;
          if (!win.location.pathname.includes('/welcome')) return false;
          if (win.__smokeWelcomeClicked) return false;
          const start = [...doc.querySelectorAll('button:not([disabled])')].find(b =>
            /(^Start$|and start$|^Start without an agent$)/.test((b.textContent || '').trim())
          );
          if (start) { win.__smokeWelcomeClicked = true; start.click(); }
          return false;
        })()`, 20000);
        if (iframeReady) {
          const iframeConnect = await scigentLab.waitFor(`(() => {
            const frame = document.querySelector('iframe[src*="t3-code"]');
            const doc = frame?.contentDocument;
            const footer = doc?.querySelector('[data-slot="sidebar-footer"]');
            if (!footer) return null;
            const visible = [...footer.querySelectorAll('button:not([hidden])')]
              .filter(b => b.textContent.includes('T3 Connect'));
            const btn = footer.querySelector('button[data-session-connect="true"]');
            if (!btn) return null;
            btn.scrollIntoView({ block: 'center', inline: 'center' });
            const fr = frame.getBoundingClientRect();
            const r = btn.getBoundingClientRect();
            return r.width > 0 && r.height > 0
              ? {
                  count: visible.length,
                  text: btn.textContent.trim(),
                  x: Math.round(fr.x + r.x + r.width / 2),
                  y: Math.round(fr.y + r.y + r.height / 2),
                }
              : null;
          })()`, 15000);
          if (iframeConnect && iframeConnect.count === 1 && iframeConnect.text.includes("T3 Connect")) {
            pass(`scigent.ai iframe sidebar shows single "${iframeConnect.text}" button`);
            await checkConnectPopup(cdp, scigentLab, iframeConnect, "iframe T3 Connect button", { verifyCoop: true });
          } else {
            fail("scigent.ai iframe sidebar shows single T3 Connect button", JSON.stringify(iframeConnect));
          }
        } else {
          fail("scigent.ai iframe dismissed /welcome onboarding to reach sidebar footer");
        }
      } else {
        const diag = await scigentLab.eval(`(() => {
          const frame = [...document.querySelectorAll('iframe')]
            .find(f => (f.getAttribute('src') || '').includes('t3-code'));
          if (!frame) return 'no t3-code iframe found';
          try {
            const doc = frame.contentDocument;
            const root = doc?.querySelector('#root');
            return JSON.stringify({
              src: frame.getAttribute('src'),
              hasDoc: Boolean(doc),
              url: doc?.URL,
              hasRoot: Boolean(root),
              rootChildren: root?.childElementCount ?? 0,
              hasBootShell: Boolean(doc?.querySelector('#boot-shell')),
              text: (doc?.body?.innerText || '').trim().slice(0, 200),
            });
          } catch (err) {
            return 'iframe cross-origin/blocked: ' + String(err);
          }
        })()`);
        fail("scigent.ai tile rendered T3 Code inside JupyterLab iframe", diag);
      }
      const unexpectedIframe5xx = scigentLab.server5xx.filter(
        (e) => !/^503 https?:\/\/[^/]+\/t3-code\/?$/.test(e)
      );
      const iframeErrors = scigentLab.errors.slice(scigentErrStart);
      if (unexpectedIframe5xx.length === 0 && iframeErrors.length === 0) {
        pass("scigent.ai JupyterLab iframe had zero unexpected HTTP 5xx and zero uncaught JS exceptions");
      } else {
        fail("scigent.ai JupyterLab iframe loaded cleanly", [...unexpectedIframe5xx, ...iframeErrors].join("\n"));
      }
    } else {
      const diag = await scigentLab.eval(`JSON.stringify({
        tabs: [...document.querySelectorAll('.lm-TabBar-tabLabel')].map(n => n.textContent.trim()),
        cards: [...document.querySelectorAll('.jp-LauncherCard-label')].map(n => n.textContent.trim()),
      })`);
      fail("scigent.ai launcher card clickable", diag);
    }
    await scigentLab.close();

    // 4. FreeBrowse WebGL2 app loading the real NIfTI volume (neurodesktop)
    if (SEQEYES_PEAKS.length) await checkSeqEyes(cdp);

    if (HAS_FREEBROWSE) {
      const fb = await openTab(cdp);
      let volStatus = 0;
      cdp.on("Network.responseReceived", (params, sid) => {
        if (sid === fb.sessionId && (params.response?.url || "").includes("smoke_brain.nii.gz")) {
          volStatus = params.response.status;
        }
      });
      const volUrl = `${BASE_URL}/files/smoke_brain.nii.gz`;
      await fb.goto(`${BASE_URL}/freebrowse/?vol=${encodeURIComponent(volUrl)}`);
      const fbRect = await fb.waitFor(`(() => {
        const c = [...document.querySelectorAll('canvas')]
          .find(n => { const r = n.getBoundingClientRect(); return r.width >= 150 && r.height >= 150; });
        if (!c) return null;
        const r = c.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) };
      })()`, 30000);
      // Wait for the volume fetch response so a fast canvas mount cannot race a slower download.
      for (let i = 0; i < 40 && volStatus === 0; i++) {
        await new Promise((r) => setTimeout(r, 250));
      }
      if (fbRect && volStatus === 200) {
        await pollRenderedPixels(fb, fbRect, "FreeBrowse downloaded and rendered NIfTI volume pixels");
      } else {
        fail("FreeBrowse downloaded and rendered NIfTI volume pixels", `rect=${JSON.stringify(fbRect)} volStatus=${volStatus}`);
      }
      if (fb.server5xx.length === 0 && fb.errors.length === 0) {
        pass("FreeBrowse loaded with zero HTTP 5xx and zero uncaught exceptions");
      } else {
        fail("FreeBrowse loaded cleanly", [...fb.server5xx, ...fb.errors].join("\n"));
      }
      await fb.close();
    }

    // 5. T3 Code SPA through base-path adapter (/t3-code/)
    // The initial cold-start request to /t3-code/ intentionally returns HTTP 503
    // with Refresh: 2 while T3 boots; any 5xx on assets/API or uncaught JS error fails.
    const t3 = await openTab(cdp);
    await t3.goto(`${BASE_URL}/t3-code/`);
    const t3Ok = await t3.waitFor(`(() => {
      const root = document.querySelector('#root');
      const txt = (document.body.innerText || '').trim();
      if (!root || !txt || txt.includes('T3 Code is starting')) return null;
      return { len: txt.length };
    })()`, 45000);
    if (t3Ok) {
      pass(`T3 Code SPA rendered through base-path proxy (${t3Ok.len} chars)`);
      // A fresh T3 Code profile lands on /welcome until onboarding is dismissed
      // via "Start", "Import ... and start", or "Start without an agent".
      const t3Ready = await t3.waitFor(`(() => {
        if (document.querySelector('[data-slot="sidebar-footer"]')) return true;
        if (!location.pathname.includes('/welcome')) return false;
        if (window.__smokeWelcomeClicked) return false;
        const start = [...document.querySelectorAll('button:not([disabled])')]
          .find(b => /(^Start$|and start$|^Start without an agent$)/.test((b.textContent || '').trim()));
        if (start) { window.__smokeWelcomeClicked = true; start.click(); }
        return false;
      })()`, 20000);
      if (!t3Ready) {
        fail("T3 Code dismissed /welcome onboarding to show sidebar footer");
      } else {
        const sidebarConnect = await t3.waitFor(`(() => {
          const footer = document.querySelector('[data-slot="sidebar-footer"]');
          if (!footer) return null;
          const visible = [...footer.querySelectorAll('button:not([hidden])')]
            .filter(b => b.textContent.includes('T3 Connect'));
          const btn = footer.querySelector('button[data-session-connect="true"]');
          if (!btn) return null;
          btn.scrollIntoView({ block: 'center', inline: 'center' });
          const r = btn.getBoundingClientRect();
          return r.width > 0 && r.height > 0
            ? { count: visible.length, text: btn.textContent.trim(), x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }
            : null;
        })()`, 15000);
        if (sidebarConnect && sidebarConnect.count === 1 && sidebarConnect.text.includes("T3 Connect")) {
          pass(`T3 Code sidebar shows single "${sidebarConnect.text}" button`);
          await checkConnectPopup(cdp, t3, sidebarConnect, "T3 Code sidebar button");
        } else {
          fail("T3 Code sidebar shows single T3 Connect button", JSON.stringify(sidebarConnect));
        }
      }
    } else {
      fail("T3 Code SPA rendered through base-path proxy");
    }
    const unexpectedT35xx = t3.server5xx.filter((e) => !/^503 https?:\/\/[^/]+\/t3-code\/?$/.test(e));
    if (unexpectedT35xx.length === 0 && t3.errors.length === 0) {
      pass("T3 Code loaded with zero unexpected HTTP 5xx and zero uncaught JS exceptions");
    } else {
      fail("T3 Code loaded cleanly", [...unexpectedT35xx, ...t3.errors].join("\n"));
    }
    await t3.close();

    // 6. VS Code (code-server) workbench when installed
    if (HAS_VSCODE) {
      const vsc = await openTab(cdp);
      await vsc.goto(`${BASE_URL}/vscode/`);
      const vscOk = await vsc.waitFor(`(() => {
        const wb = document.querySelector('.monaco-workbench');
        return wb ? { ok: true } : null;
      })()`, 45000);
      if (vscOk) pass("VS Code workbench rendered");
      else fail("VS Code workbench rendered");
      if (vsc.server5xx.length === 0) pass("VS Code had zero HTTP 5xx responses");
      else fail("VS Code had zero HTTP 5xx responses", vsc.server5xx.join("\n"));
      await vsc.close();
    }

    // 6b. Selkies desktop fills a wide 5K HiDPI viewport (2560x1327 @ 2x = 5120x2654) without pillarboxing
    {
      const desk = await openTab(cdp);
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width: 2560, height: 1327, deviceScaleFactor: 2, mobile: false,
      }, desk.sessionId);
      await desk.goto(`${BASE_URL}/desktop/`);
      // Wait for Selkies to actually connect and size its backing buffer (>3000px wide),
      // not a pre-connect placeholder canvas.
      const deskRect = await desk.waitFor(`(() => {
        const c = document.getElementById('videoCanvas') || document.querySelector('canvas');
        if (!c || c.width < 3000 || c.height < 1500) return null;
        const r = c.getBoundingClientRect();
        return {
          cssW: Math.round(r.width), cssH: Math.round(r.height),
          left: Math.round(r.left), top: Math.round(r.top),
          bufW: c.width, bufH: c.height,
        };
      })()`, 60000);
      const wantAspect = 2560 / 1327;
      const gotAspect = deskRect ? deskRect.bufW / deskRect.bufH : 0;
      const fitsViewport = Boolean(
        deskRect
        && deskRect.bufW <= 4080 && deskRect.bufH <= 4080
        && deskRect.cssW >= 2550 && deskRect.cssW <= 2560
        && deskRect.cssH >= 1320 && deskRect.cssH <= 1327
        && Math.abs(deskRect.left) <= 2 && Math.abs(deskRect.top) <= 2
        && Math.abs(gotAspect - wantAspect) < 0.03
      );
      if (fitsViewport) {
        pass(`Selkies desktop filled 5K HiDPI viewport (CSS ${deskRect.cssW}x${deskRect.cssH} at ${deskRect.left},${deskRect.top}, buffer ${deskRect.bufW}x${deskRect.bufH})`);
      } else {
        const cur = await desk.eval(`(() => {
          const c = document.getElementById('videoCanvas') || document.querySelector('canvas');
          if (!c) return null;
          const r = c.getBoundingClientRect();
          return { cssW: Math.round(r.width), cssH: Math.round(r.height), left: Math.round(r.left), top: Math.round(r.top), bufW: c.width, bufH: c.height };
        })()`);
        fail("Selkies desktop filled 5K HiDPI viewport without pillarboxing", JSON.stringify(cur));
      }
      const shimCheck = await desk.eval(`(async () => {
        const api = window.__scidesktopMacClipboard;
        if (!api || typeof api._createForTest !== 'function') return { ok: false, reason: 'missing api' };
        const sent = [];
        const mockWi = { _keyDownList: { MetaLeft: 65513 }, isInputAttached: () => true, send: (m) => sent.push(m) };
        const shim = api._createForTest({ isMac: true, getInput: () => mockWi });
        const pushed = [];
        const ctx = {
          clipboardSync: { lastText: '', lastMime: 'text/plain', localSig: async (p) => String(p), noteLocal: () => true },
          sendClipboardData: async (p, m, _cb, f) => { pushed.push({ p, m, f }); },
          canSync: () => true, canRead: () => true, binaryEnabled: () => true,
          getDeferredWriteLanding: () => null, hasPendingServerWrite: () => false,
        };
        const overlay = document.getElementById('overlayInput');
        if (overlay) overlay.focus();
        const kd = new KeyboardEvent('keydown', { key: 'v', code: 'KeyV', metaKey: true, bubbles: true, cancelable: true });
        const handled = shim.onKeyEvent(kd, ctx);
        const ta = document.getElementById(shim.pasteTargetId);
        const focusedTa = document.activeElement === ta;
        const dt = new DataTransfer();
        dt.setData('text/plain', 'mac-browser-smoke');
        ta.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
        await new Promise((r) => setTimeout(r, 30));
        return { ok: handled && focusedTa && pushed.length === 1 && pushed[0].p === 'mac-browser-smoke' && pushed[0].f === true && sent.includes('kd,65505') && sent.includes('kd,65379'), handled, focusedTa, pushed, sent };
      })()`);
      if (shimCheck?.ok) pass("Selkies desktop Mac clipboard shim captured paste and emitted Shift+Insert");
      else fail("Selkies desktop Mac clipboard shim captured paste and emitted Shift+Insert", JSON.stringify(shimCheck));
      if (desk.server5xx.length === 0) pass("Selkies desktop had zero HTTP 5xx responses");
      else fail("Selkies desktop had zero HTTP 5xx responses", desk.server5xx.join("\n"));
      await desk.close();
    }

    // 6c. voxl desktop web client loads behind /desktop-voxl/ and receives live X11 stream over WebSocket
    {
      const vx = await openTab(cdp);
      await vx.goto(`${BASE_URL}/desktop-voxl/`);
      // Require live X11 cursor pushed over voxl's WebSocket (not just static HTML)
      // plus an attached canvas inside #surface.
      const vxOk = await vx.waitFor(`(() => {
        const el = document.querySelector('#surface');
        if (!el) return null;
        const r = el.getBoundingClientRect();
        if (r.width < 200 || r.height < 150) return null;
        const hasCursor = (el.style?.cursor || '').includes('data:image/');
        const canvas = document.querySelector('canvas');
        if (!hasCursor || !canvas) return null;
        return { w: Math.round(r.width), h: Math.round(r.height), bufW: canvas.width, bufH: canvas.height };
      })()`, 45000);
      if (vxOk) pass(`voxl desktop client connected and streaming (surface ${vxOk.w}x${vxOk.h}, canvas ${vxOk.bufW}x${vxOk.bufH})`);
      else fail("voxl desktop client connected and streaming", await vx.eval("(document.body?.innerHTML || '').slice(0, 300)"));
      const vxMacPatch = await vx.eval(`Boolean(globalThis.__scidesktopVoxlMacPaste)`);
      if (vxMacPatch) pass("voxl desktop client includes Mac clipboard patch");
      else fail("voxl desktop client includes Mac clipboard patch", "globalThis.__scidesktopVoxlMacPaste missing");
      if (vx.server5xx.length === 0) pass("voxl desktop had zero HTTP 5xx responses");
      else fail("voxl desktop had zero HTTP 5xx responses", vx.server5xx.join("\n"));
      await vx.close();
    }

    // 7. RISE standalone presentation app (/rise/smoke_slides.ipynb)
    const rise = await openTab(cdp);
    await rise.goto(`${BASE_URL}/rise/smoke_slides.ipynb?token=${encodeURIComponent(TOKEN)}`);
    const riseOk = await rise.waitFor(`(() => {
      const txt = (document.body.innerText || '');
      const hasReveal = Boolean(document.querySelector('.reveal .slides section, .reveal'));
      if (!hasReveal || !txt.includes('SciDesktop RISE Slide 1')) return null;
      return { slides: document.querySelectorAll('.reveal .slides section').length };
    })()`, 45000);
    if (riseOk) pass(`RISE slideshow rendered (${riseOk.slides} slide section(s))`);
    else fail("RISE slideshow rendered", await rise.eval("(document.body.innerText || '').slice(0, 300)"));
    if (rise.server5xx.length === 0 && rise.errors.length === 0) {
      pass("RISE loaded with zero HTTP 5xx and zero uncaught JS exceptions");
    } else {
      fail("RISE loaded cleanly", [...rise.server5xx, ...rise.errors].join("\n"));
    }
    await rise.close();

    // 7b. MyST headings, directives, and fragment navigation (JupyterLab + RISE).
    // Full multi-tab notebook/windowing checks run on the base `scidesktop` image
    // that adds `jupyterlab-myst` (--has-myst-full); derived images inherit the
    // layer unchanged and verify standalone RISE MyST rendering (--has-myst).
    if (HAS_MYST) {
      if (HAS_MYST_FULL) {
        const findClickablePt = async (tab, findExpr, timeoutMs = 15000) => {
          const deadline = Date.now() + timeoutMs;
          let prev = null;
          while (Date.now() < deadline) {
            const res = await tab.eval(`(() => {
              const openDialogs = [...document.querySelectorAll('.jp-Dialog')].filter(d => {
                const r = d.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
              });
              if (openDialogs.length > 0) {
                const dlg = openDialogs[openDialogs.length - 1];
                const btn = dlg.querySelector('button.jp-mod-accept, button.jp-mod-reject, .jp-Dialog-button, button');
                if (btn) btn.click();
                return { wait: 'dialog' };
              }
              const el = (${findExpr});
              if (!el) return { wait: 'missing' };
              let r = el.getBoundingClientRect();
              if (r.top < 40 || r.bottom > window.innerHeight - 40) {
                el.scrollIntoView({ block: 'center', behavior: 'instant' });
                r = el.getBoundingClientRect();
              }
              if (r.width <= 0 || r.height <= 0) return { wait: 'empty' };
              const x = Math.round(r.x + r.width / 2);
              const y = Math.round(r.y + r.height / 2);
              const hit = document.elementFromPoint(x, y);
              if (!hit || !el.contains(hit)) {
                return { wait: 'obscured' };
              }
              return { x, y };
            })()`);
            if (res && typeof res.x === "number") {
              const key = `${res.x},${res.y}`;
              if (key === prev) return res;
              prev = key;
            } else {
              prev = null;
            }
            await new Promise((r) => setTimeout(r, 100));
          }
          return null;
        };

        // Helper to shut down any Jupyter kernel sessions opened by our pure-Markdown
        // MyST smoke notebooks so we do not leave stray Python kernels in RAM.
        const shutdownMystSessions = async () => {
          try {
            const resp = await fetch(`${BASE_URL}/api/sessions`, {
              headers: { Authorization: `token ${TOKEN}` },
              signal: AbortSignal.timeout(10000),
            });
            if (!resp.ok) return;
            const sessions = await resp.json();
            for (const s of sessions) {
              if ((s.path || "").startsWith("smoke_myst") && s.id) {
                await fetch(`${BASE_URL}/api/sessions/${encodeURIComponent(s.id)}`, {
                  method: "DELETE",
                  headers: { Authorization: `token ${TOKEN}` },
                  signal: AbortSignal.timeout(10000),
                }).catch(() => {});
              }
            }
          } catch { /* best-effort cleanup */ }
        };

        // Use a dedicated `myst` workspace (/lab/workspaces/myst/tree/...) so
        // MyST tabs never pollute JupyterLab's `default` workspace for later checks
        // (such as smoke_ipyniivue.ipynb).
        const mystLabUrl = (file) =>
          `${BASE_URL}/lab/workspaces/myst/tree/${file}?reset&token=${encodeURIComponent(TOKEN)}`;

        // 7b-1. Main MyST notebook: single headings, math ID, directive, fragment links, ToC
        const mystTab = await openTab(cdp);
        await mystTab.goto(mystLabUrl("smoke_myst.ipynb"));
        const mystReady = await mystTab.waitFor(`(() => {
          const h = document.querySelector('.myst h2[data-jupyter-id="1.-Overview-$E=mc^2$"]');
          const last = document.querySelector('.myst [id="custom-target"]');
          return h && last ? true : null;
        })()`, 60000);
        // Ignore pre-existing JupyterLab shell boot messages (e.g. server-proxy
        // command re-registration); track exceptions from MyST navigation onward.
        const mystErrStart = mystTab.errors.length;
        if (mystReady) {
          const mystInfo = await mystTab.eval(`JSON.stringify({
            h1Count: document.querySelectorAll('.myst h1').length,
            h1Djid: document.querySelector('.myst h1')?.getAttribute('data-jupyter-id'),
            overviewCount: [...document.querySelectorAll('.myst h1, .myst h2')].filter(n => n.textContent.includes('1. Overview')).length,
            text: [...document.querySelectorAll('.myst')].map(n => n.textContent).join('\\n'),
          })`);
          const parsed = JSON.parse(mystInfo);
          if (
            parsed.h1Count === 1 &&
            parsed.h1Djid === "SciDesktop-MyST-Navigation-Test" &&
            parsed.overviewCount === 1 &&
            parsed.text.includes("MyST directive rendered cleanly.") &&
            !parsed.text.includes(":::{tip}")
          ) {
            pass("MyST notebook rendered single headings, math data-jupyter-id, and :::tip directive");
          } else {
            fail("MyST notebook headings and directive", mystInfo.slice(0, 400));
          }

          // Click JupyterLab-style (#7.-Next-steps), MyST-style (#id-7-next-steps), and (custom-target)= links
          for (const [linkText, targetSelector] of [
            ["Next steps (JLab)", 'h2[data-jupyter-id="7.-Next-steps"]'],
            ["Next steps (MyST)", 'h2[data-jupyter-id="7.-Next-steps"]'],
            ["Custom label", '[id="custom-target"]'],
          ]) {
            await mystTab.eval(`(() => {
              const outer = document.querySelector('.jp-WindowedPanel-outer');
              if (outer) {
                outer.dispatchEvent(new WheelEvent('wheel', { deltaY: -100 }));
                outer.scrollTop = 0;
              }
            })()`);
            const linkPt = await findClickablePt(
              mystTab,
              `[...document.querySelectorAll('.myst a')].find(n => n.textContent.trim() === ${JSON.stringify(linkText)})`,
              15000,
            );
            if (!linkPt) {
              fail(`MyST link ${linkText} found`);
              continue;
            }
            await mystTab.clickAt(linkPt.x, linkPt.y, 1);
            const scrolled = await mystTab.waitFor(`(() => {
              const outer = document.querySelector('.jp-WindowedPanel-outer');
              const el = document.querySelector(${JSON.stringify(targetSelector)});
              if (!outer || !el) return null;
              const r = el.getBoundingClientRect();
              if (r.height <= 0) return null;
              const delta = r.top - outer.getBoundingClientRect().top;
              return delta >= -8 && delta <= 140 ? { delta: Math.round(delta) } : null;
            })()`, 15000);
            if (scrolled !== null) pass(`MyST link "${linkText}" scrolled target into view (delta=${scrolled.delta}px)`);
            else {
              const linkDiag = await mystTab.eval(`JSON.stringify({
                scrollTop: document.querySelector('.jp-WindowedPanel-outer')?.scrollTop,
                delta: (() => {
                  const outer = document.querySelector('.jp-WindowedPanel-outer');
                  const el = document.querySelector(${JSON.stringify(targetSelector)});
                  return outer && el ? Math.round(el.getBoundingClientRect().top - outer.getBoundingClientRect().top) : null;
                })(),
              })`);
              fail(`MyST link "${linkText}" scrolled target into view`, linkDiag);
            }
          }

          // Open Table of Contents sidebar and verify clicking a heading scrolls to it
          const tocBtnPt = await mystTab.waitFor(`(() => {
            const tab = document.querySelector('[data-id="table-of-contents"], .lm-TabBar-tab[title*="Table of Contents" i]');
            if (!tab) return null;
            const r = tab.getBoundingClientRect();
            return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2), active: tab.classList.contains('lm-mod-current') } : null;
          })()`, 10000);
          if (tocBtnPt) {
            if (!tocBtnPt.active) await mystTab.clickAt(tocBtnPt.x, tocBtnPt.y, 1);
            await mystTab.eval(`(() => {
              const outer = document.querySelector('.jp-WindowedPanel-outer');
              if (outer) {
                outer.dispatchEvent(new WheelEvent('wheel', { deltaY: -100 }));
                outer.scrollTop = 0;
              }
            })()`);
            const tocItemPt = await findClickablePt(
              mystTab,
              `[...document.querySelectorAll('.jp-TableOfContents-content span, .jp-TableOfContents-content li')].find(n => n.textContent.trim() === '7. Next steps')`,
              15000,
            );
            if (tocItemPt) {
              await mystTab.clickAt(tocItemPt.x, tocItemPt.y, 1);
              const tocScrolled = await mystTab.waitFor(`(() => {
                const outer = document.querySelector('.jp-WindowedPanel-outer');
                const el = document.querySelector('h2[data-jupyter-id="7.-Next-steps"]');
                if (!outer || !el) return null;
                const r = el.getBoundingClientRect();
                if (r.height <= 0) return null;
                const delta = r.top - outer.getBoundingClientRect().top;
                return delta >= -8 && delta <= 140 ? { delta: Math.round(delta) } : null;
              })()`, 15000);
              if (tocScrolled !== null) pass(`Table of Contents click scrolled MyST heading into view (delta=${tocScrolled.delta}px)`);
              else fail("Table of Contents click scrolled MyST heading into view");
            } else {
              fail("Table of Contents listed MyST heading '7. Next steps'");
            }
          } else {
            fail("Table of Contents sidebar tab found");
          }
        } else {
          fail("smoke_myst.ipynb rendered with patched MyST heading IDs");
        }
        const mystNavErrors = mystTab.errors.slice(mystErrStart);
        if (mystTab.server5xx.length === 0 && mystNavErrors.length === 0) {
          pass("MyST notebook navigation had zero HTTP 5xx and zero uncaught JS exceptions");
        } else {
          fail("MyST notebook navigation had zero errors", [...mystTab.server5xx, ...mystNavErrors].join("\n"));
        }
        await mystTab.close();
        await shutdownMystSessions();

        // 7b-2. Notebook with intro text before H2: must NOT lift a duplicate H1
        const h2Tab = await openTab(cdp);
        await h2Tab.goto(mystLabUrl("smoke_myst_h2.ipynb"));
        const h2Ready = await h2Tab.waitFor(`(() => {
          const h = document.querySelector('.myst h2[data-jupyter-id="Perturbation-study"]');
          return h ? true : null;
        })()`, 45000);
        const h2ErrStart = h2Tab.errors.length;
        if (h2Ready) {
          const h2Info = await h2Tab.eval(`JSON.stringify({
            h1Count: document.querySelectorAll('.myst h1').length,
            pertCount: [...document.querySelectorAll('.myst h1, .myst h2')].filter(n => n.textContent.includes('Perturbation study')).length,
          })`);
          const parsed = JSON.parse(h2Info);
          if (parsed.h1Count === 0 && parsed.pertCount === 1) {
            pass("MyST notebook with H2-in-first-cell rendered without duplicate lifted H1");
          } else {
            fail("MyST H2-in-first-cell has no duplicate H1", h2Info);
          }
        } else {
          fail("smoke_myst_h2.ipynb rendered");
        }
        const h2Errors = h2Tab.errors.slice(h2ErrStart);
        if (h2Tab.server5xx.length === 0 && h2Errors.length === 0) {
          pass("MyST H2 notebook had zero HTTP 5xx and zero uncaught JS exceptions");
        } else {
          fail("MyST H2 notebook had zero errors", [...h2Tab.server5xx, ...h2Errors].join("\n"));
        }
        await h2Tab.close();
        await shutdownMystSessions();

        // 7b-3. windowingMode: "full" -> navigate to genuinely unmounted far multi-heading cell and stay aligned after settle
        const settingsUrl = `${BASE_URL}/lab/api/settings/@jupyterlab/notebook-extension:tracker`;
        const getTrackerSettings = async () => {
          for (let attempt = 1; attempt <= 3; attempt++) {
            try {
              const resp = await fetch(settingsUrl, {
                headers: { Authorization: `token ${TOKEN}` },
                signal: AbortSignal.timeout(15000),
              });
              if (resp.ok) return await resp.json();
            } catch { /* retry */ }
            if (attempt < 3) await new Promise((r) => setTimeout(r, 1000 * attempt));
          }
          return null;
        };
        const putTrackerRaw = async (raw) => {
          let lastErr = "";
          for (let attempt = 1; attempt <= 3; attempt++) {
            try {
              const resp = await fetch(settingsUrl, {
                method: "PUT",
                headers: {
                  "Content-Type": "application/json",
                  Authorization: `token ${TOKEN}`,
                },
                body: JSON.stringify({ raw }),
                signal: AbortSignal.timeout(15000),
              });
              if (resp.ok) return true;
              lastErr = `HTTP ${resp.status}`;
            } catch (err) {
              lastErr = String(err?.cause?.code || err?.message || err);
            }
            if (attempt < 3) await new Promise((r) => setTimeout(r, 1000 * attempt));
          }
          console.log(`        putTrackerRaw failed after 3 attempts: ${lastErr}`);
          return false;
        };
        const origSettings = await getTrackerSettings();
        const origRaw = typeof origSettings?.raw === "string" ? origSettings.raw : "{}";
        let mergedFullRaw = JSON.stringify({ windowingMode: "full" });
        try {
          const parsedOrig = JSON.parse(origRaw || "{}");
          if (parsedOrig && typeof parsedOrig === "object" && !Array.isArray(parsedOrig)) {
            mergedFullRaw = JSON.stringify({ ...parsedOrig, windowingMode: "full" });
          }
        } catch { /* keep minimal override if raw had comments */ }
        const fwTab = await openTab(cdp);
        let savedFull = false;
        try {
          savedFull = await putTrackerRaw(mergedFullRaw);
          if (!savedFull) {
            fail("Saved windowingMode=full tracker setting");
          } else {
            await fwTab.goto(mystLabUrl("smoke_myst_full_windowing.ipynb"));
            // Wait for MyST to normalize the fragment. Replacing the original
            // link between mouse-down and mouse-up cancels the click.
            const fwReady = await findClickablePt(
              fwTab,
              `document.querySelector('.myst a[href="#far-multi-target"]')`,
              45000,
            );
            const fwErrStart = fwTab.errors.length;
            if (fwReady) {
              const startsUnmounted = await fwTab.eval(`document.querySelector('h3[data-jupyter-id="Far-Multi-Target"]') === null`);
              if (!startsUnmounted) {
                fail("Far Multi Target started unmounted under windowingMode=full");
              } else {
                await fwTab.clickAt(fwReady.x, fwReady.y, 1);
                // Wait past SETTLE_MAX_MS (5 s) so the settle watcher has exited and
                // idle placeholder measurement / _onScrollEnd() cannot cause late drift.
                await new Promise((r) => setTimeout(r, 5500));
                const sampleFw = () => fwTab.eval(`(() => {
                  const outer = document.querySelector('.jp-WindowedPanel-outer');
                  const vp = document.querySelector('.jp-WindowedPanel-viewport');
                  const el = document.querySelector('h3[data-jupyter-id="Far-Multi-Target"]');
                  if (!outer || !el || vp?.dataset?.isScrolling === 'true') return null;
                  const r = el.getBoundingClientRect();
                  if (r.height <= 0) return null;
                  const delta = Math.round(r.top - outer.getBoundingClientRect().top);
                  if (delta < -8 || delta > 140) return null;
                  return { delta, scrollHeight: Math.round(outer.scrollHeight) };
                })()`);
                let settled = null;
                const deadline = Date.now() + 15000;
                while (Date.now() < deadline) {
                  const s1 = await sampleFw();
                  if (s1) {
                    await new Promise((r) => setTimeout(r, 500));
                    const s2 = await sampleFw();
                    if (s2 && s2.scrollHeight === s1.scrollHeight && Math.abs(s2.delta - s1.delta) <= 2) {
                      settled = s2;
                      break;
                    }
                  } else {
                    await new Promise((r) => setTimeout(r, 300));
                  }
                }
                if (settled !== null) pass(`windowingMode=full mounted and kept Far Multi Target aligned after settle (delta=${settled.delta}px)`);
                else {
                  const fwDiag = await fwTab.eval(`JSON.stringify({
                    scrollTop: document.querySelector('.jp-WindowedPanel-outer')?.scrollTop,
                    scrollHeight: document.querySelector('.jp-WindowedPanel-outer')?.scrollHeight,
                    isScrolling: document.querySelector('.jp-WindowedPanel-viewport')?.dataset?.isScrolling,
                    elDelta: (() => {
                      const outer = document.querySelector('.jp-WindowedPanel-outer');
                      const el = document.querySelector('h3[data-jupyter-id="Far-Multi-Target"]');
                      return outer && el ? Math.round(el.getBoundingClientRect().top - outer.getBoundingClientRect().top) : null;
                    })(),
                  })`);
                  fail("windowingMode=full kept Far Multi Target aligned after settle", fwDiag);
                }
              }
            } else {
              fail("smoke_myst_full_windowing.ipynb rendered");
            }
            const fwErrors = fwTab.errors.slice(fwErrStart);
            if (fwTab.server5xx.length === 0 && fwErrors.length === 0) {
              pass("MyST full-windowing navigation had zero HTTP 5xx and zero uncaught JS exceptions");
            } else {
              fail("MyST full-windowing navigation had zero errors", [...fwTab.server5xx, ...fwErrors].join("\n"));
            }
          }
        } finally {
          await fwTab.close().catch(() => {});
          await shutdownMystSessions();
          if (savedFull) {
            const restored = await putTrackerRaw(origRaw);
            if (!restored) fail("Restored notebook tracker settings after windowingMode=full check");
          }
        }
      }

      // 7b-4. Standalone RISE slide with MyST directive and H2 heading
      const mystRiseTab = await openTab(cdp);
      await mystRiseTab.goto(`${BASE_URL}/rise/smoke_myst_rise.ipynb?token=${encodeURIComponent(TOKEN)}`);
      const mystRiseOk = await mystRiseTab.waitFor(`(() => {
        const h = document.querySelector('.myst h2[data-jupyter-id="RISE-MyST-Slide"]');
        if (!h) return null;
        const txt = [...document.querySelectorAll('.myst')].map(n => n.textContent).join('\\n');
        return {
          h1Count: document.querySelectorAll('.myst h1').length,
          hasTip: txt.includes('RISE MyST directive rendered cleanly.') && !txt.includes(':::{tip}'),
        };
      })()`, 45000);
      if (mystRiseOk && mystRiseOk.h1Count === 0 && mystRiseOk.hasTip) {
        pass("Standalone RISE rendered MyST H2 without duplicate H1 and rendered :::tip directive");
      } else {
        fail("Standalone RISE MyST heading and directive", JSON.stringify(mystRiseOk));
      }
      if (mystRiseTab.server5xx.length === 0 && mystRiseTab.errors.length === 0) {
        pass("Standalone RISE MyST check had zero HTTP 5xx and zero uncaught JS exceptions");
      } else {
        fail("Standalone RISE MyST check had zero errors", [...mystRiseTab.server5xx, ...mystRiseTab.errors].join("\n"));
      }
      await mystRiseTab.close();
    }

    // 8. ipyniivue multi-widget rendering & close/reopen lifecycle (neurodesktop)
    if (HAS_NEUROIMAGING) {
      const nvTab = await openTab(cdp);
      let sharedAssetStatus = 0;
      let sharedAssetHits = 0;
      cdp.on("Network.responseReceived", (params, sid) => {
        const url = params.response?.url || "";
        if (sid === nvTab.sessionId && url.includes("/neuroimaging-ipyniivue/scidesktop-ipyniivue.")) {
          sharedAssetStatus = params.response.status;
          sharedAssetHits += 1;
        }
      });
      await nvTab.goto(`${BASE_URL}/lab/tree/smoke_ipyniivue.ipynb?token=${encodeURIComponent(TOKEN)}`);
      const nbReady = await nvTab.waitFor(`(() => {
        const nb = document.querySelector('.jp-Notebook');
        const cells = document.querySelectorAll('.jp-Notebook .jp-CodeCell');
        const kname = (document.querySelector('.jp-Toolbar-kernelName')?.textContent || '').trim();
        return (nb && cells.length >= 2 && /neuroimaging/i.test(kname)) ? { cells: cells.length, kname } : null;
      })()`, 60000);
      if (nbReady) {
        // Ignore pre-existing JupyterLab shell boot messages (e.g., server-proxy
        // command re-registration); track all exceptions from widget execution,
        // tab disposal, reopen, and re-render onward.
        const widgetErrStart = nvTab.errors.length;
        const waitForTwoWidgets = () => nvTab.waitFor(`(() => {
          const canvases = [...document.querySelectorAll('.jp-OutputArea canvas')]
            .map(c => c.getBoundingClientRect())
            .filter(r => r.width >= 100 && r.height >= 100);
          return canvases.length >= 2 ? { count: canvases.length, w: Math.round(canvases[0].width), h: Math.round(canvases[0].height) } : null;
        })()`, 60000, 400);

        const ranFirst = await runAllCells(nvTab, "smoke_ipyniivue.ipynb");
        const widgets = await waitForTwoWidgets();

        if (widgets && sharedAssetStatus === 200) {
          pass(`ipyniivue rendered ${widgets.count} WebGL2 widgets (${widgets.w}x${widgets.h}) via shared bundle (${sharedAssetHits} request(s))`);
        } else {
          const hint = await nvTab.eval(`JSON.stringify({
            prompts: [...document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputArea-prompt')].map(n => (n.textContent || '').trim()),
            outputs: [...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim().slice(0, 200)),
          })`);
          fail("ipyniivue rendered 2 WebGL2 widgets via shared bundle", `ran=${ranFirst} widgets=${JSON.stringify(widgets)} assetStatus=${sharedAssetStatus} dom=${hint}`);
        }

        // Close and reopen the notebook tab in-SPA (no full page reload) to
        // verify WebGL cleanup on unmount and clean re-render on reopen.
        const closeBtn = await nvTab.eval(`(() => {
          const tab = [...document.querySelectorAll('.lm-TabBar-tab')].find(t => (t.textContent || '').includes('smoke_ipyniivue.ipynb'));
          const icon = tab?.querySelector('.lm-TabBar-tabCloseIcon');
          if (!icon) return null;
          const r = icon.getBoundingClientRect();
          return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`);
        if (closeBtn) {
          await nvTab.clickAt(closeBtn.x, closeBtn.y, 1);
          const discardBtn = await nvTab.waitFor(`(() => {
            const b = [...document.querySelectorAll('.jp-Dialog-button')].find(n => /discard|don't save/i.test(n.textContent || ''));
            if (!b) return null;
            const r = b.getBoundingClientRect();
            return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
          })()`, 4000);
          if (discardBtn) await nvTab.clickAt(discardBtn.x, discardBtn.y, 1);
          await nvTab.waitFor(`(() => document.querySelectorAll('.jp-OutputArea canvas').length === 0 ? true : null)()`, 15000);

          const fileItemPt = await nvTab.waitFor(`(() => {
            const item = [...document.querySelectorAll('.jp-DirListing-item')].find(el => (el.textContent || '').includes('smoke_ipyniivue.ipynb'));
            if (!item) return null;
            const r = item.getBoundingClientRect();
            return r.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
          })()`, 15000);
          if (fileItemPt) {
            await nvTab.clickAt(fileItemPt.x, fileItemPt.y, 2);
            const reopened = await nvTab.waitFor(`(() => {
              const cells = document.querySelectorAll('.jp-Notebook .jp-CodeCell').length;
              const kname = (document.querySelector('.jp-Toolbar-kernelName')?.textContent || '').trim();
              return (cells >= 2 && /neuroimaging/i.test(kname)) ? true : null;
            })()`, 30000);
            if (reopened) {
              const ranSecond = await runAllCells(nvTab, "smoke_ipyniivue.ipynb");
              const widgets2 = await waitForTwoWidgets();
              if (widgets2) pass(`ipyniivue notebook closed, reopened in-SPA, and re-rendered ${widgets2.count} WebGL2 widgets`);
              else {
                const hint2 = await nvTab.eval(`JSON.stringify({
                  prompts: [...document.querySelectorAll('.jp-Notebook .jp-CodeCell .jp-InputArea-prompt')].map(n => (n.textContent || '').trim()),
                  outputs: [...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim().slice(0, 200)),
                })`);
                fail("ipyniivue notebook reopened and re-rendered 2 WebGL2 widgets", `ran=${ranSecond} dom=${hint2}`);
              }
            } else {
              fail("ipyniivue notebook reopened in-SPA");
            }
          } else {
            fail("smoke_ipyniivue.ipynb visible in FileBrowser for reopen");
          }
        } else {
          fail("smoke_ipyniivue.ipynb tab close button found");
        }
        const widgetErrors = nvTab.errors.slice(widgetErrStart);
        if (nvTab.server5xx.length === 0 && widgetErrors.length === 0) {
          pass("ipyniivue widget lifecycle had zero HTTP 5xx and zero uncaught JS exceptions");
        } else {
          fail("ipyniivue widget lifecycle had zero errors", [...nvTab.server5xx, ...widgetErrors].join("\n"));
        }
      } else {
        fail("smoke_ipyniivue.ipynb opened in JupyterLab");
      }
      await nvTab.close();
    }

    // 9. A region drawn on a slice in an ipympl figure reaches the kernel (preclinicaldesktop)
    if (HAS_PRECLINICAL) {
      const roiTab = await openTab(cdp);
      await roiTab.goto(`${BASE_URL}/lab/tree/smoke_roi.ipynb?token=${encodeURIComponent(TOKEN)}`);
      const roiReady = await roiTab.waitFor(`(() => {
        const kname = (document.querySelector('.jp-Toolbar-kernelName')?.textContent || '').trim();
        return document.querySelectorAll('.jp-Notebook .jp-CodeCell').length >= 1 && /preclinical/i.test(kname);
      })()`, 60000);
      if (roiReady) {
        const errStart = roiTab.errors.length;
        const ran = await runAllCells(roiTab, "smoke_roi.ipynb");
        // The figure is 640x480 with one image pixel per 10x10 screen pixels, so
        // a corner at (column, row) is at (10 * column, 10 * row) on the canvas.
        const canvas = await roiTab.waitFor(`(() => {
          const c = document.querySelector('.jp-OutputArea .jupyter-matplotlib-canvas-div canvas');
          if (!c) return null;
          c.scrollIntoView({ block: 'center' });
          const r = c.getBoundingClientRect();
          return r.width === 640 && r.height === 480 ? { x: r.x, y: r.y } : null;
        })()`, 60000, 400);
        let drawn = null;
        if (canvas) {
          await new Promise((r) => setTimeout(r, 1500));
          for (const [col, row] of [[10, 8], [40, 8], [40, 30], [10, 30], [10, 8]]) {
            await roiTab.clickAt(canvas.x + 10 * col, canvas.y + 10 * row, 1);
            await new Promise((r) => setTimeout(r, 400));
          }
          drawn = await roiTab.waitFor(`document.querySelector('.jp-OutputArea')?.textContent.match(/ROI (\\d+) ([\\d.]+)/)?.slice(1).map(Number)`, 20000);
        }
        // The slice holds 100 * row + column, so the rectangle's mean needs no Python.
        let count = 0;
        let sum = 0;
        for (let row = 8; row < 30; row++) for (let col = 10; col < 40; col++) { count += 1; sum += 100 * row + col; }
        const roiErrors = roiTab.errors.slice(errStart);
        if (drawn && drawn[0] === count && Math.abs(drawn[1] - sum / count) < 0.01 && roiErrors.length === 0) {
          pass(`ipympl region drawn on a slice reached the Preclinical kernel (${drawn[0]} pixels, mean ${drawn[1]})`);
        } else {
          const dom = await roiTab.eval(`JSON.stringify([...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim().slice(0, 300)))`);
          fail("ipympl region drawn on a slice reached the Preclinical kernel", `ran=${ran} canvas=${JSON.stringify(canvas)} drawn=${JSON.stringify(drawn)} expected=${count},${sum / count} errors=${roiErrors.join("; ")} dom=${dom}`);
        }
      } else {
        fail("smoke_roi.ipynb opened in JupyterLab");
      }
      await roiTab.close();
    }

    // 10. A whole-slide image in a notebook (dermdesktop)
    if (HAS_ISLIDE) {
      const slideTab = await openTab(cdp);
      await slideTab.goto(`${BASE_URL}/lab/tree/smoke_islide.ipynb?token=${encodeURIComponent(TOKEN)}`);
      const canvasRect = `(() => {
        const r = document.querySelector('.jp-OutputArea canvas.islide-canvas')?.getBoundingClientRect();
        return r && r.width > 150 ? { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) } : null;
      })()`;
      let slideRect = null;
      for (let attempt = 0; attempt < 3 && !slideRect; attempt++) {
        // JupyterLab can drop a run just after the kernel connects, and still
        // selects the next cell: select the slide's cell again each time.
        const cellPt = await slideTab.waitFor(`(() => {
          const r = document.querySelector('.jp-Notebook .jp-CodeCell .cm-content')?.getBoundingClientRect();
          return r?.width > 0 ? { x: Math.round(r.x + 20), y: Math.round(r.y + 10) } : null;
        })()`, 60000);
        if (cellPt) await slideTab.clickAt(cellPt.x, cellPt.y, 1);
        const runPt = await slideTab.waitFor(`(() => {
          if (!document.querySelector('.jp-Notebook-ExecutionIndicator[data-status="idle"]')) return null;
          const r = document.querySelector('.jp-NotebookPanel-toolbar [data-command="notebook:run-cell-and-select-next"]')?.getBoundingClientRect();
          return r?.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`, 60000);
        if (runPt) await slideTab.clickAt(runPt.x, runPt.y, 1);
        slideRect = await slideTab.waitFor(canvasRect, 30000);
      }
      if (slideRect) {
        // The colours browser-smoke.sh wrote into smoke_slide.tif.
        const colours = [[200, 120, 160], [60, 40, 120]];
        let shares = [];
        for (let i = 0; i < 40 && !(shares.length && shares.every((s) => s > 0.05)); i++) {
          await new Promise((r) => setTimeout(r, 500));
          const stats = pngColorStats(await slideTab.screenshotClip(await slideTab.eval(canvasRect) || slideRect));
          shares = colours.map((c) => stats.share(c));
        }
        const seen = shares.map((s, i) => `rgb(${colours[i]}) ${(100 * s).toFixed(1)}%`).join(", ");
        if (shares.every((s) => s > 0.05)) pass(`jupyter-islide drew smoke_slide.tif in its own colours (${seen})`);
        else fail("jupyter-islide drew smoke_slide.tif in its own colours", seen);
      } else {
        fail("jupyter-islide showed smoke_slide.tif in a notebook",
          await slideTab.eval(`(() => {
            const r = document.querySelector('.jp-NotebookPanel-toolbar [data-command="notebook:run-cell-and-select-next"]')?.getBoundingClientRect();
            const top = r && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            const over = top && !top.closest('.jp-NotebookPanel-toolbar') ? '; over the Run button: ' + (top.innerText || top.getAttribute('class') || top.tagName).slice(0, 200) : '';
            return (document.querySelector('.jp-OutputArea')?.innerText.slice(-300) || 'no output') + over;
          })()`));
      }
      await slideTab.close();
    }

    if (HAS_MRSEQ) await checkMrseqNotebook(cdp);

    if (HAS_ECOLOGY) {
      const ecoTab = await openTab(cdp);
      await ecoTab.goto(`${BASE_URL}/lab/tree/smoke_ecology.ipynb?token=${encodeURIComponent(TOKEN)}`);
      const ecoReady = await ecoTab.waitFor(`(() => {
        const kname = (document.querySelector('.jp-Toolbar-kernelName')?.textContent || '').trim();
        return document.querySelectorAll('.jp-Notebook .jp-CodeCell').length >= 2 && /ecology/i.test(kname);
      })()`, 60000);
      if (ecoReady) {
        const errStart = ecoTab.errors.length;
        const ran = await runAllCells(ecoTab, "smoke_ecology.ipynb");
        const widgets = await ecoTab.waitFor(`(() => {
          const map = document.querySelector('.jp-OutputArea .leaflet-container');
          const site = map?.querySelector('.leaflet-interactive');
          const photo = [...document.querySelectorAll('.jp-OutputArea img[draggable="false"]')]
            .find(i => i.src.startsWith('data:image/png') && i.complete && i.naturalWidth === 8);
          const r = map?.getBoundingClientRect();
          return site && photo && r.width >= 100 && r.height >= 100 ? { w: Math.round(r.width), h: Math.round(r.height) } : null;
        })()`, 90000, 400);
        const ecoErrors = ecoTab.errors.slice(errStart);
        if (widgets && ecoErrors.length === 0) {
          pass(`ecology kernel rendered an ipyleaflet map (${widgets.w}x${widgets.h}) and the EcoPlots sample image viewer`);
        } else {
          const dom = await ecoTab.eval(`JSON.stringify([...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim().slice(0, 300)))`);
          fail("ecology kernel rendered an ipyleaflet map and the EcoPlots sample image viewer", `ran=${ran} errors=${ecoErrors.join("; ")} dom=${dom}`);
        }
      } else {
        fail("smoke_ecology.ipynb opened in JupyterLab");
      }
      await ecoTab.close();
    }

    // 11. A default Plotly chart in each kernel that has Plotly. Outside hosts are
    // blocked, so a chart that needs a CDN is not drawn.
    for (const kernel of PLOTLY_KERNELS) {
      const label = `${kernel} kernel drew a default Plotly chart without outside hosts`;
      const plotTab = await openTab(cdp);
      const outside = await blockOutsideHosts(cdp, plotTab);
      const notebook = `smoke_plotly_${kernel}.ipynb`;
      // reset: do not reopen the notebooks of earlier checks beside this one.
      await plotTab.goto(`${BASE_URL}/lab/tree/${notebook}?reset&token=${encodeURIComponent(TOKEN)}`);
      if (await plotTab.waitFor(`document.querySelectorAll('.jp-Notebook .jp-CodeCell').length === 1`, 60000)) {
        const ran = await runAllCells(plotTab, notebook);
        // The two bars of px.bar(x=["a", "b"], y=[1, 3]), at their real heights.
        const bars = await plotTab.waitFor(`(() => {
          const r = [...document.querySelectorAll('.jp-OutputArea .js-plotly-plot .barlayer .point path')].map(p => p.getBoundingClientRect());
          return r.length === 2 && r.every(b => b.width > 20 && b.height > 20) && Math.abs(r[1].height / r[0].height - 3) < 0.1
            ? r.map(b => Math.round(b.width) + 'x' + Math.round(b.height)).join(', ') : null;
        })()`, 90000, 400);
        if (bars && outside.size === 0) {
          pass(`${label} (bars ${bars})`);
        } else {
          const dom = await plotTab.eval(`[...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim()).join(' ').slice(0, 300)`);
          fail(label, `ran=${ran} bars=${bars} outside=${[...outside].join(", ")} output=${dom}`);
        }
      } else {
        fail(label, `${notebook} did not open`);
      }
      await plotTab.close();
    }

    // 12. Points circled with the lasso in a jupyter-scatter plot reach the
    // genomics kernel. Outside hosts are blocked.
    if (HAS_SCATTER) {
      const label = "jupyter-scatter lasso around the left group reached the genomics kernel";
      const scatterTab = await openTab(cdp);
      const outside = await blockOutsideHosts(cdp, scatterTab);
      await scatterTab.goto(`${BASE_URL}/lab/tree/smoke_scatter.ipynb?reset&token=${encodeURIComponent(TOKEN)}`);
      if (await scatterTab.waitFor(`document.querySelectorAll('.jp-Notebook .jp-CodeCell').length === 1`, 60000)) {
        const ran = await runAllCells(scatterTab, "smoke_scatter.ipynb");
        const rectOf = (selector) => `(() => {
          const r = document.querySelector('.jp-OutputArea ${selector}')?.getBoundingClientRect();
          return r?.width > 10 && r.height > 10 ? { x: r.x, y: r.y, width: r.width, height: r.height } : null;
        })()`;
        const lasso = await scatterTab.waitFor(rectOf('button[title*="asso"]'), 90000, 400);
        let circled = null;
        if (lasso) {
          await new Promise((r) => setTimeout(r, 1500));
          await scatterTab.clickAt(lasso.x + lasso.width / 2, lasso.y + lasso.height / 2, 1);
          const c = await scatterTab.eval(rectOf("canvas"));
          // The left half of the plot, inside its edges.
          const corners = [[0.02, 0.03], [0.5, 0.03], [0.5, 0.97], [0.02, 0.97], [0.02, 0.06]];
          await scatterTab.dragAlong(corners.map(([fx, fy]) => [c.x + fx * c.width, c.y + fy * c.height]));
          circled = await scatterTab.waitFor(`document.querySelector('.jp-OutputArea')?.textContent.match(/CIRCLED \\{.*?\\}/)?.[0]`, 20000);
        }
        if (circled === "CIRCLED {'left': 300, 'right': 0}" && outside.size === 0) {
          pass(`${label} (300 of 800 points)`);
        } else {
          const dom = await scatterTab.eval(`[...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim()).join(' ').slice(0, 300)`);
          fail(label, `ran=${ran} lasso=${JSON.stringify(lasso)} circled=${circled} outside=${[...outside].join(", ")} output=${dom}`);
        }
      } else {
        fail(label, "smoke_scatter.ipynb did not open");
      }
      await scatterTab.close();
    }

    // 13. Altair in the omop kernel, outside hosts blocked: a chart as the last
    // value of a cell, chart.show(), and an interactive chart that zooms. The
    // charts are still there when the saved notebook is opened without its kernel.
    // Their title is "</script>", which must not end the script that draws them.
    if (HAS_OFFLINE_ALTAIR) {
      const altTab = await openTab(cdp);
      const outside = await blockOutsideHosts(cdp, altTab);
      const notebook = "smoke_altair.ipynb";
      const api = (route, init) => fetch(`${BASE_URL}/api/${route}?token=${encodeURIComponent(TOKEN)}`, init);
      const openNotebook = async () => {
        await altTab.goto("about:blank");
        await altTab.goto(`${BASE_URL}/lab/tree/${notebook}?reset&token=${encodeURIComponent(TOKEN)}`);
        return altTab.waitFor(`document.querySelectorAll('.jp-Notebook .jp-CodeCell').length === 3`, 60000);
      };
      // The bars of the three charts: in each, two bars with heights 1 to 3.
      const drawn = () => altTab.waitFor(`(() => {
        const ratios = [...document.querySelectorAll('.jp-OutputArea .vega-embed svg.marks')].map(svg => {
          const r = [...svg.querySelectorAll('.mark-rect.role-mark path')].map(p => p.getBoundingClientRect());
          return svg.textContent.includes('</script>') && r.length === 2 && r.every(b => b.width > 5 && b.height > 20) ? r[1].height / r[0].height : 0;
        });
        return ratios.length === 3 && ratios.every(n => Math.abs(n - 3) < 0.1) ? ratios.map(n => n.toFixed(2)).join(', ') : null;
      })()`, 90000, 400);
      const report = async (label, ok, detail) => {
        if (ok && outside.size === 0) return pass(label);
        const dom = await altTab.eval(`[...document.querySelectorAll('.jp-OutputArea')].map(n => n.textContent.trim()).join(' | ').slice(0, 300)`);
        fail(label, `${detail} outside=${[...outside].join(", ")} output=${dom}`);
      };

      const ran = (await openNotebook()) && (await runAllCells(altTab, notebook));
      const charts = ran && (await drawn());
      await report("omop kernel drew default, .show() and interactive Altair charts without outside hosts", charts, `ran=${ran} bar ratios=${charts}`);

      if (charts) {
        const menus = await altTab.eval(`[...document.querySelectorAll('.jp-OutputArea .vega-embed .vega-actions')].map(m => m.textContent)`);
        await report("Altair chart menus save an image and do not offer the online Vega Editor",
          menus.length === 3 && menus.every((m) => /Save as PNG/.test(m) && !/Editor/i.test(m)), `menus=${JSON.stringify(menus)}`);

        const savePt = await altTab.waitFor(`(() => {
          const r = document.querySelector('.jp-NotebookPanel-toolbar [data-jp-item-name="save"]')?.getBoundingClientRect();
          return r?.width > 0 ? { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) } : null;
        })()`, 10000);
        if (savePt) await altTab.clickAt(savePt.x, savePt.y, 1);
        // Read once JupyterLab has saved: jupyter_server takes a notebook read
        // during a save for a broken one, and moves it aside.
        const clean = savePt && await altTab.waitFor(`!document.querySelector('#jp-main-dock-panel .lm-TabBar-tab.jp-mod-dirty')`, 20000);
        const { content } = clean ? await (await api(`contents/${notebook}`)).json() : {};
        const saved = content?.cells.every((c) => c.outputs.length > 0) ?? false;

        const wheelPt = await altTab.eval(`(() => {
          const c = [...document.querySelectorAll('.jp-OutputArea .vega-embed svg.marks')][2];
          c.scrollIntoView({ block: 'center' });
          window.beforeZoom = c.textContent; // the axis labels
          const r = c.getBoundingClientRect();
          return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
        })()`);
        await cdp.send("Input.dispatchMouseEvent", { type: "mouseWheel", ...wheelPt, deltaX: 0, deltaY: -300 }, altTab.sessionId);
        const zoomed = await altTab.waitFor(`[...document.querySelectorAll('.jp-OutputArea .vega-embed svg.marks')][2].textContent !== window.beforeZoom`, 10000);
        await report("interactive Altair chart zooms with the wheel", zoomed, `zoomed=${zoomed}`);

        const session = (await (await api("sessions")).json()).find((s) => s.path.endsWith(notebook));
        const stopped = session && (await api(`sessions/${session.id}`, { method: "DELETE" })).ok
          && (await api(`kernels/${session.kernel.id}`)).status === 404;
        const redrawn = saved && stopped && (await openNotebook()) && (await drawn());
        await report("saved Altair charts are drawn again when the notebook is reopened", redrawn, `saved=${saved} kernel stopped=${stopped} bar ratios=${redrawn}`);
      }
      await altTab.close();
    }

    if (HAS_AI_READY) {
      const aiTab = await openTab(cdp);
      await aiTab.goto(`${BASE_URL}/ai-ready/?token=${encodeURIComponent(TOKEN)}`);
      const aiState = await aiTab.waitFor(`(() => {
        const title = (document.querySelector('.banner-title')?.textContent || '').trim();
        const imgs = [...document.querySelectorAll('img')];
        if (!title || imgs.length < 6) return null;
        if (!imgs.every(i => i.complete && i.naturalWidth > 0)) return null;
        const apps = [...document.querySelectorAll('a[data-ai-ready-app]')].map(a => ({
          label: (a.textContent || '').trim(),
          href: a.getAttribute('href') || '',
        }));
        return { title, imgCount: imgs.length, apps };
      })()`, 30000);
      if (aiState && aiState.title === "AI-Ready Container" && aiState.apps.length === 4) {
        pass(`AI Ready start page rendered (${aiState.imgCount} SVGs, ${aiState.apps.length} app links)`);
      } else {
        fail("AI Ready start page rendered with logos and app links", JSON.stringify(aiState));
      }
      if (aiTab.server5xx.length === 0 && aiTab.errors.length === 0) {
        pass("AI Ready start page had zero HTTP 5xx and zero JS exceptions");
      } else {
        fail("AI Ready start page had zero errors", [...aiTab.server5xx, ...aiTab.errors].join("\n"));
      }
      await aiTab.close();
    }
  } finally {
    if (cdp) cdp.close();
    if (proc) {
      const exited = proc.exitCode !== null || proc.signalCode !== null;
      if (!exited) {
        try { proc.kill("SIGKILL"); } catch { /* ignore */ }
        await Promise.race([
          new Promise((resolve) => proc.once("close", resolve)),
          new Promise((resolve) => setTimeout(resolve, 2000)),
        ]);
      }
    }
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch { /* ignore */ }
  }
}

function finish() {
  console.log();
  if (failed === 0) {
    console.log("browser smoke: all checks passed");
    process.exit(0);
  } else {
    console.log(`browser smoke: ${failed} check(s) failed`);
    process.exit(1);
  }
}

main().then(finish).catch((err) => {
  console.error(`  FAIL  browser smoke crashed: ${err.stack || err}`);
  process.exit(1);
});
