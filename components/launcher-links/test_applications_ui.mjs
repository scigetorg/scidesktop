#!/usr/bin/env node
/**
 * Unit tests for Applications UI Markdown rendering, XSS safety, action button
 * labels/tooltips, and search/filtering in components/launcher-links.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  filterApplications,
  formatActionButton,
  markdownToPlainText,
  parseInlineMarkdown,
  renderMarkdownText,
  safeHttpsUrl,
} from "./labextension/lib/format.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FORMAT_JS = path.join(__dirname, "labextension/lib/format.mjs");
const APPS_JS = path.join(__dirname, "labextension/lib/applications.js");
const STYLE_CSS = path.join(__dirname, "labextension/style/index.css");

class FakeTextNode {
  constructor(data) {
    this.nodeType = 3;
    this.data = String(data);
  }
  get textContent() {
    return this.data;
  }
}

class FakeNode {
  constructor(tagName) {
    this.nodeType = tagName === "#fragment" ? 11 : 1;
    this.tagName = tagName;
    this.childNodes = [];
    this.className = "";
    this.href = "";
    this.target = "";
    this.rel = "";
    this.attributes = {};
  }
  appendChild(child) {
    if (child.nodeType === 11) {
      this.childNodes.push(...child.childNodes);
      child.childNodes = [];
    } else {
      this.childNodes.push(child);
    }
    return child;
  }
  set textContent(value) {
    this.childNodes = value ? [new FakeTextNode(value)] : [];
  }
  get textContent() {
    return this.childNodes.map((c) => c.textContent).join("");
  }
  setAttribute(k, v) {
    this.attributes[k] = String(v);
  }
}

function makeFakeDocument() {
  return {
    createDocumentFragment() {
      return new FakeNode("#fragment");
    },
    createTextNode(text) {
      return new FakeTextNode(text);
    },
    createElement(tag) {
      return new FakeNode(tag.toUpperCase());
    },
  };
}

function renderToContainer(text) {
  const doc = makeFakeDocument();
  const root = doc.createElement("div");
  root.appendChild(renderMarkdownText(text, doc));
  return root;
}

function collectElements(node, out = []) {
  for (const child of node.childNodes) {
    if (child.nodeType === 1) {
      out.push(child);
      collectElements(child, out);
    }
  }
  return out;
}

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log(`PASS: ${name}`);
}

test("inline code, bold, italic, and safe https links render as pure DOM nodes", () => {
  const input =
    "Run `afni --help` with **GPU** and *fast* [docs](https://example.org/docs_(v2)).";
  const root = renderToContainer(input);
  const tags = collectElements(root).map((el) => el.tagName);
  assert.deepEqual(tags, ["CODE", "STRONG", "EM", "A"]);
  assert.equal(
    root.textContent,
    "Run afni --help with GPU and fast docs."
  );
  assert.equal(markdownToPlainText(input), root.textContent);

  const [codeEl, strongEl, emEl, linkEl] = collectElements(root);
  assert.equal(codeEl.textContent, "afni --help");
  assert.equal(strongEl.textContent, "GPU");
  assert.equal(emEl.textContent, "fast");
  assert.equal(linkEl.textContent, "docs");
  assert.equal(linkEl.href, "https://example.org/docs_(v2)");
  assert.equal(linkEl.target, "_blank");
  assert.equal(linkEl.rel, "noopener noreferrer");
  assert.equal(linkEl.className, "sd-apps-desc-link");
});

test("nested inline formatting and double-backtick code spans work cleanly", () => {
  const root = renderToContainer(
    "Use `` echo `hi` ``, **bold with *italic* and `code`**, and [`API`](https://example.org/api)."
  );
  const elems = collectElements(root);
  assert.deepEqual(
    elems.map((el) => el.tagName),
    ["CODE", "STRONG", "EM", "CODE", "A", "CODE"]
  );
  assert.equal(elems[0].textContent, "echo `hi`");
  assert.equal(elems[1].textContent, "bold with italic and code");
  assert.equal(elems[4].href, "https://example.org/api");
  assert.equal(elems[5].textContent, "API");

  // Backticks prevent inner markdown parsing.
  const literalCode = renderToContainer("`**not bold** and [x](https://example.org)`");
  assert.deepEqual(collectElements(literalCode).map((e) => e.tagName), ["CODE"]);
  assert.equal(literalCode.textContent, "**not bold** and [x](https://example.org)");

  // Combined ***bold italic*** renders nested strong + em.
  const boldItalic = renderToContainer("See ***important*** note.");
  assert.deepEqual(collectElements(boldItalic).map((e) => e.tagName), ["STRONG", "EM"]);
  assert.equal(boldItalic.textContent, "See important note.");
});

test("malformed and unclosed markdown preserves literal characters without dropping text", () => {
  const cases = [
    "Unclosed `backtick stays literal",
    "Empty `` ticks stay literal",
    "Unclosed **bold stays literal",
    "Spaced ** not bold ** stays literal",
    "Stars **** and *** stay literal",
    "Math 2 * 3 * 4 and glob *.nii.gz *.dcm stay literal",
    "Intraword foo*bar*baz and snake_case_name stay literal",
    "Broken [link](https://example.org/unclosed stays literal",
    "Empty [](https://example.org) stays literal",
  ];
  for (const input of cases) {
    const root = renderToContainer(input);
    assert.deepEqual(collectElements(root), [], `expected plain text for: ${input}`);
    assert.equal(root.textContent, input, `dropped chars for: ${input}`);
    assert.equal(markdownToPlainText(input), input);
  }

  // Unclosed prefix followed by valid formatting still renders the valid part safely.
  const mixed = renderToContainer("Note `unclosed then **ok**");
  assert.deepEqual(collectElements(mixed).map((e) => e.tagName), ["STRONG"]);
  assert.equal(mixed.textContent, "Note `unclosed then ok");
});

test("XSS payloads, HTML tags, and non-https URLs never create unsafe DOM nodes", () => {
  const payloads = [
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "<svg onload=alert(1)>",
    "[click](javascript:alert(1))",
    "[click](JAVASCRIPT:alert(1))",
    "[click](java\tscript:alert(1))",
    "[click](data:text/html,<script>alert(1)</script>)",
    "[click](vbscript:msgbox(1))",
    "[click](http://insecure.example.org)",
    "[click](https://user:secret@example.org)",
    "[click](//evil.example.org/x)",
    "[click](file:///etc/passwd)",
  ];
  for (const payload of payloads) {
    const root = renderToContainer(payload);
    assert.deepEqual(collectElements(root), [], `unexpected element for payload: ${payload}`);
    assert.equal(root.textContent, payload);
  }

  // HTML inside valid bold/code/https-link remains inert text nodes only.
  const nested = renderToContainer(
    "**<img src=x onerror=alert(1)>** `<script>x</script>` [<svg onload=1>](https://example.org)"
  );
  const tags = collectElements(nested).map((e) => e.tagName);
  assert.deepEqual(tags, ["STRONG", "CODE", "A"]);
  assert.equal(
    nested.textContent,
    "<img src=x onerror=alert(1)> <script>x</script> <svg onload=1>"
  );

  // safeHttpsUrl rejects unsafe schemes and credentials.
  assert.equal(safeHttpsUrl("https://example.org/path?a=1#h"), "https://example.org/path?a=1#h");
  assert.equal(safeHttpsUrl("http://example.org"), "");
  assert.equal(safeHttpsUrl("javascript:alert(1)"), "");
  assert.equal(safeHttpsUrl("https://u:p@example.org"), "");
});

test("no innerHTML, outerHTML, insertAdjacentHTML, or document.write sinks in JS sources", () => {
  for (const file of [FORMAT_JS, APPS_JS]) {
    const src = fs.readFileSync(file, "utf8");
    for (const forbidden of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]) {
      assert.equal(src.includes(forbidden), false, `${path.basename(file)} must not use ${forbidden}`);
    }
  }
});

test("CSS styles Applications markdown elements without disturbing external-link badge rules", () => {
  const css = fs.readFileSync(STYLE_CSS, "utf8");
  assert.ok(css.includes(".sd-apps-description code"), "missing code rule");
  assert.ok(css.includes("var(--jp-code-font-family)"), "missing theme code font");
  assert.ok(css.includes(".sd-apps-description strong"), "missing strong rule");
  assert.ok(css.includes(".sd-apps-description a.sd-apps-desc-link"), "missing link rule");
  // S1 external-link corner badge rules remain intact.
  assert.ok(css.includes(':has(svg[data-icon^="scidesktop-launcher-links:ext-"])::after'));
  assert.ok(css.includes('content: "\\2197";'));
});

test("formatActionButton produces clean labels and preserves raw launcher names in tooltips", () => {
  assert.deepEqual(
    formatActionButton("libreoffice", "24.8 · omop", {
      id: "c1",
      label: "Open",
      rawLabel: "libreoffice",
    }),
    {
      label: "Open",
      title: "libreoffice · 24.8 · omop · Open (libreoffice)",
      ariaLabel: "Open libreoffice",
    }
  );

  assert.deepEqual(
    formatActionButton("libreoffice", "24.8 · omop", {
      id: "c2",
      label: "Writer",
      rawLabel: "libreofficeWriter",
    }),
    {
      label: "Writer",
      title: "libreoffice · 24.8 · omop · Writer (libreofficeWriter)",
      ariaLabel: "Open Writer for libreoffice (libreofficeWriter)",
    }
  );

  assert.deepEqual(
    formatActionButton("whiterabbit", "0.10.0 · omop", {
      id: "c3",
      label: "Rabbit-in-a-Hat",
    }),
    {
      label: "Rabbit-in-a-Hat",
      title: "whiterabbit · 0.10.0 · omop · Rabbit-in-a-Hat",
      ariaLabel: "Open Rabbit-in-a-Hat for whiterabbit",
    }
  );

  assert.deepEqual(
    formatActionButton("whiterabbit", "0.10.0 · omop", {
      id: "c4",
      label: "Terminal",
    }),
    {
      label: "Open terminal",
      title: "whiterabbit · 0.10.0 · omop · Open terminal",
      ariaLabel: "Open terminal for whiterabbit",
    }
  );
});

test("filterApplications searches plain markdown descriptions, clean labels, raw names, and Open-prefixed tools", () => {
  const apps = [
    {
      name: "libreoffice",
      icon: "scidesktop/applications/icons/libreoffice.png",
      variants: [
        {
          version: "24.8",
          origin: "office",
          categories: ["productivity"],
          description: "Edit **documents** and `spreadsheets` cleanly.",
          actions: [
            { id: "lo-main", label: "Open", rawLabel: "libreoffice" },
            { id: "lo-writer", label: "Writer", rawLabel: "libreofficeWriter" },
            { id: "lo-calc", label: "Calc", rawLabel: "libreofficeCalc" },
            { id: "lo-term", label: "Terminal" },
          ],
        },
      ],
    },
    {
      name: "whiterabbit",
      icon: "",
      variants: [
        {
          version: "0.10.0",
          origin: "omop",
          categories: ["data management"],
          description: "Scan source tables for **OMOP CDM** ETL design.",
          actions: [
            { id: "wr-main", label: "Open", rawLabel: "WhiteRabbit" },
            { id: "wr-riah", label: "Rabbit-in-a-Hat" },
            { id: "wr-term", label: "Terminal" },
          ],
        },
      ],
    },
    {
      name: "suite",
      icon: "",
      variants: [
        {
          version: "1.0",
          origin: "biomech",
          categories: ["simulation"],
          description: "Bundled tools.",
          actions: [
            { id: "suite-main", label: "Open", rawLabel: "suite" },
            { id: "suite-opensim", label: "OpenSim" },
            { id: "suite-term", label: "Terminal" },
          ],
        },
      ],
    },
  ];

  // Searching by raw launcher name promotes the corresponding clean action.
  const byRaw = filterApplications(apps, "libreofficewriter", "", "");
  assert.equal(byRaw.length, 1);
  assert.equal(byRaw[0].variants[0].actions[0].id, "lo-writer");
  assert.equal(byRaw[0].variants[0].actions[0].label, "Writer");

  // Searching by clean action label also promotes it.
  const byClean = filterApplications(apps, "calc", "", "");
  assert.equal(byClean.length, 1);
  assert.equal(byClean[0].variants[0].actions[0].id, "lo-calc");

  // Searching for a sub-app starting with "Open" (OpenSim) matches and promotes it.
  const byOpenSim = filterApplications(apps, "opensim", "", "");
  assert.equal(byOpenSim.length, 1);
  assert.equal(byOpenSim[0].name, "suite");
  assert.equal(byOpenSim[0].variants[0].actions[0].id, "suite-opensim");

  // Searching across formatted description words works without markdown punctuation getting in the way.
  const byDesc = filterApplications(apps, "edit documents", "", "");
  assert.equal(byDesc.length, 1);
  assert.equal(byDesc[0].name, "libreoffice");

  // Launch type filtering preserves Terminal vs Graphical distinction.
  const termOnly = filterApplications(apps, "", "", "terminal");
  assert.equal(termOnly.length, 3);
  for (const app of termOnly) {
    assert.deepEqual(
      app.variants[0].actions.map((a) => a.label),
      ["Terminal"]
    );
  }
  const guiOnly = filterApplications(apps, "", "data management", "gui");
  assert.equal(guiOnly.length, 1);
  assert.deepEqual(
    guiOnly[0].variants[0].actions.map((a) => a.label),
    ["Open", "Rabbit-in-a-Hat"]
  );
});

test("parseInlineMarkdown handles empty, non-string, and over-length inputs safely", () => {
  assert.deepEqual(parseInlineMarkdown(""), []);
  assert.deepEqual(parseInlineMarkdown(null), []);
  assert.deepEqual(parseInlineMarkdown(undefined), []);

  // Over-length pathological input falls back to a single plain text token.
  const huge = " *a **b".repeat(200);
  assert.ok(huge.length > 1000);
  const tokens = parseInlineMarkdown(huge);
  assert.deepEqual(tokens, [{ type: "text", text: huge }]);
  const root = renderToContainer(huge);
  assert.deepEqual(collectElements(root), []);
  assert.equal(root.textContent, huge);
});

console.log(`\nAll ${passed} Applications UI unit tests passed.`);
