import { MainAreaWidget } from "@jupyterlab/apputils";
import { URLExt } from "@jupyterlab/coreutils";
import { ServerConnection } from "@jupyterlab/services";
import { Widget } from "@lumino/widgets";

const COMMAND = "scidesktop-launcher-links:applications";
const DESKTOP = "scidesktop-desktop";

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(label, click, className) {
  const b = el("button", className, label);
  b.type = "button";
  b.onclick = click;
  return b;
}

function select(label, options) {
  const input = el("select");
  input.setAttribute("aria-label", label);
  for (const [value, name] of options) input.add(new Option(name, value));
  return input;
}

async function request(id, shortcuts = false) {
  const settings = ServerConnection.makeSettings();
  const url = URLExt.join(settings.baseUrl, "scidesktop", "applications");
  const init = id ? {
    method: "POST",
    body: JSON.stringify({ id }),
    headers: { "Content-Type": "application/json" },
  } : {};
  const response = await ServerConnection.makeRequest(
    url + (shortcuts ? "?shortcuts=1" : ""), init, settings
  );
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.message || "Applications unavailable. Refresh and try again.");
  }
  return response.json();
}

async function requestStatus(id) {
  const settings = ServerConnection.makeSettings();
  const url = URLExt.join(settings.baseUrl, "scidesktop", "applications") +
    "?status=" + encodeURIComponent(id);
  const response = await ServerConnection.makeRequest(url, {}, settings);
  if (!response.ok) return null;
  return response.json();
}

function renderDesktopPlaceholder(tab, appName) {
  const doc = tab.document;
  doc.title = "Starting " + appName + "…";
  doc.head.replaceChildren();
  const style = doc.createElement("style");
  style.textContent =
    "body{margin:0;min-height:100vh;display:grid;place-items:center;" +
    "background:#111827;color:#e5e7eb;font:15px/1.5 system-ui,-apple-system,sans-serif;}" +
    ".box{text-align:center;max-width:460px;padding:24px;}" +
    ".spin{width:28px;height:28px;margin:0 auto 16px;border:3px solid #374151;" +
    "border-top-color:#60a5fa;border-radius:50%;animation:s .9s linear infinite;}" +
    "h1{margin:0 0 8px;font-size:18px;font-weight:600;}" +
    "p{margin:0;color:#9ca3af;font-size:14px;}" +
    "@keyframes s{to{transform:rotate(360deg);}}" +
    "@media(prefers-reduced-motion:reduce){.spin{animation:none;}}";
  doc.head.append(style);
  const box = doc.createElement("div");
  box.className = "box";
  const spin = doc.createElement("div");
  spin.className = "spin";
  const h1 = doc.createElement("h1");
  h1.textContent = "Starting " + appName + "…";
  const p = doc.createElement("p");
  p.textContent = "Preparing your desktop session. First launch from CVMFS may take a few minutes.";
  box.append(spin, h1, p);
  doc.body.replaceChildren(box);
}

function formatElapsed(seconds) {
  const secs = Math.max(0, Math.round(seconds || 0));
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  const rem = secs % 60;
  return `${mins}m ${String(rem).padStart(2, "0")}s`;
}

function iconUrl(raw) {
  if (typeof raw !== "string" || !raw) return "";
  if (raw.startsWith("data:image/")) return raw;
  if (raw.startsWith("/") || raw.includes("://") || raw.includes("\\")) return "";
  return URLExt.join(ServerConnection.makeSettings().baseUrl, raw);
}

function desktopUrl() {
  return new URL(URLExt.join(ServerConnection.makeSettings().baseUrl, "desktop/"), window.location.origin);
}

export function openDesktop(tab = window.open("", DESKTOP)) {
  const url = desktopUrl();
  if (tab && !tab.closed) {
    // An existing stream must keep its WebSocket and keyboard focus.
    try {
      if (tab.location.pathname !== url.pathname) tab.location.replace(url.href);
    } catch {
      tab.location.href = url.href;
    }
    tab.focus();
  }
  return tab;
}

function matches(apps, query, category, mode) {
  const terms = query.trim().toLowerCase().split(/\s+/);
  const results = [];
  for (const app of apps) {
    const name = app.name.toLowerCase();
    const variants = [];
    let score = name === terms[0] ? 0 : name.startsWith(terms[0]) ? 1 :
      terms.some(t => name.includes(t)) ? 2 : 4;
    for (const variant of app.variants) {
      if (category && !variant.categories.includes(category)) continue;
      const actions = variant.actions.filter(a =>
        !mode || (mode === "terminal") === (a.label === "Terminal")
      );
      if (!actions.length) continue;
      const labels = actions.map(a => a.label.replace(/^Open ?/, "").toLowerCase());
      const text = [name, ...labels, variant.version, variant.origin, ...variant.categories,
        variant.description].join(" ").toLowerCase();
      if (!terms.every(t => text.includes(t))) continue;
      // Searching for a bundled program (e.g. FSLeyes) should open that program.
      const index = labels.findIndex(label => label && label !== "terminal" &&
        terms.some(t => t.length > 1 && label.startsWith(t)));
      if (index >= 0 && !name.startsWith(terms[0])) {
        score = Math.min(score, 3);
        actions.unshift(...actions.splice(index, 1));
      }
      // A launch-type filter changes the available actions, not the build.
      variants.push({ ...variant, buildId: variant.actions[0].id, actions });
    }
    if (variants.length) results.push({ ...app, variants, score });
  }
  return results.sort((a, b) => a.score - b.score);
}

class Applications extends Widget {
  constructor() {
    super();
    this.addClass("sd-apps");
    this.apps = [];
    this.selected = new Map();
    this.pending = new Set();
    this.pollToken = 0;
    this.pollTimer = null;
    const header = el("div", "sd-apps-header");
    this.refresh = button("Refresh", () => this.load());
    header.append(el("h2", "", "Applications"), this.refresh);
    const help = el("p", "sd-apps-help", "Apps and terminals open on your desktop. First launch from CVMFS may take a few minutes or prompt to download a container.");
    const filters = el("div", "sd-apps-filters");
    this.search = el("input");
    this.search.type = "search";
    this.search.placeholder = "Search by name, task, version or source";
    this.search.setAttribute("aria-label", "Search applications");
    this.category = select("Category", [["", "All categories"]]);
    this.mode = select("Launch type", [["", "All types"], ["gui", "Graphical"], ["terminal", "Terminal"]]);
    filters.append(this.search, this.category, this.mode);
    this.count = el("div", "sd-apps-count");
    this.warning = el("div", "sd-apps-warning");
    this.feedback = el("div", "sd-apps-feedback");
    this.feedbackSpinner = el("span", "sd-apps-spinner");
    this.feedbackSpinner.setAttribute("aria-hidden", "true");
    this.feedbackSpinner.hidden = true;
    this.feedbackText = el("span", "sd-apps-feedback-text");
    this.feedbackText.setAttribute("role", "status");
    this.feedbackElapsed = el("span", "sd-apps-feedback-elapsed");
    this.feedbackElapsed.setAttribute("aria-hidden", "true");
    this.feedbackLink = this.desktopLink();
    this.feedbackLink.hidden = true;
    this.feedback.append(this.feedbackSpinner, this.feedbackText, this.feedbackElapsed, this.feedbackLink);
    for (const n of [this.count, this.warning]) n.setAttribute("role", "status");
    const top = el("div", "sd-apps-top");
    top.append(header, help, filters, this.warning, this.feedback, this.count);
    this.list = el("div", "sd-apps-list");
    this.node.append(top, this.list);
    this.search.oninput = this.category.onchange = this.mode.onchange = () => this.render();
    this.node.onkeydown = event => this.navigate(event);
    void this.load();
  }

  onActivateRequest() {
    this.search.focus();
    this.search.select();
  }

  navigate(event) {
    if (event.key === "Escape") {
      this.search.value = "";
      this.search.focus();
      this.render();
      return;
    }
    if (!["Enter", "ArrowDown", "ArrowUp"].includes(event.key)) return;
    const primary = [...this.list.querySelectorAll(".sd-apps-start")];
    const pos = primary.indexOf(event.target);
    if (event.target !== this.search && pos < 0) return;
    if (event.key === "Enter" && pos < 0 && !event.isComposing) {
      primary[0]?.click();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const next = pos + (event.key === "ArrowDown" ? 1 : -1);
      (next < 0 ? this.search : primary[next])?.focus();
    }
  }

  async load() {
    this.refresh.disabled = true;
    this.stopPolling();
    this.clearFeedback();
    this.count.textContent = "Loading applications…";
    this.warning.textContent = "";
    try {
      // Local shortcuts remain usable while sciget waits on its cache lock.
      if (!this.apps.length) {
        this.apps = (await request(null, true)).apps;
        if (this.apps.length) this.render();
      }
      const data = await request();
      this.apps = data.apps;
      this.warning.textContent = data.warning;
      const category = this.category.value;
      const categories = new Set(this.apps.flatMap(a => a.variants.flatMap(v => v.categories)));
      this.category.length = 1;
      for (const c of [...categories].sort()) {
        this.category.add(new Option(c[0].toUpperCase() + c.slice(1), c));
      }
      if (categories.has(category)) this.category.value = category;
    } catch (error) {
      this.warning.textContent = error.message;
    } finally {
      this.refresh.disabled = false;
      this.render();
    }
  }

  render() {
    const results = matches(this.apps, this.search.value, this.category.value, this.mode.value);
    this.count.textContent = this.refresh.disabled ? "Loading catalog…" :
      results.length + (results.length === 1 ? " application" : " applications");
    this.list.replaceChildren();
    this.list.scrollTop = 0;
    if (!results.length) {
      if (this.refresh.disabled) return;
      if (!this.apps.length) {
        this.list.append(el("p", "sd-apps-empty", "No applications available. Refresh when your catalog is ready."));
      } else {
        const empty = el("div", "sd-apps-empty", "No matching applications. ");
        empty.append(button("Clear filters", () => {
          this.search.value = this.category.value = this.mode.value = "";
          this.render();
          this.search.focus();
        }));
        this.list.append(empty);
      }
      return;
    }
    const rows = document.createDocumentFragment();
    for (const app of results) rows.append(this.row(app));
    this.list.append(rows);
  }

  row(app) {
    const row = el("article", "sd-apps-row");
    const icon = el("span", "sd-apps-icon");
    icon.setAttribute("aria-hidden", "true");
    const fallbackIcon = () => {
      icon.replaceChildren();
      icon.classList.remove("sd-apps-icon-img");
      icon.textContent = app.name.slice(0, 2).toUpperCase();
      icon.dataset.color = [...app.name].reduce((n, c) => n + c.charCodeAt(0), 0) % 5;
    };
    const src = iconUrl(app.icon);
    if (src) {
      icon.classList.add("sd-apps-icon-img");
      const img = el("img");
      img.src = src;
      img.alt = "";
      img.loading = "lazy";
      img.decoding = "async";
      img.onerror = fallbackIcon;
      icon.append(img);
    } else {
      fallbackIcon();
    }
    const info = el("div", "sd-apps-info");
    const name = el("h3", "", app.name);
    const description = el("div", "sd-apps-description");
    const tags = el("div", "sd-apps-tags");
    info.append(name, description, tags);
    const controls = el("div", "sd-apps-controls");
    const choices = el("div", "sd-apps-actions");
    const builds = app.variants.map((v, i) =>
      [i, [v.version, v.origin].filter(Boolean).join(" · ")]
    );
    const build = select("Version of " + app.name, builds);
    const hasEessi = app.variants.some(v => v.origin.startsWith("EESSI"));
    const current = app.variants.findIndex(v => v.buildId === this.selected.get(app.name));
    build.selectedIndex = Math.max(current, 0);
    if (build.length > 1) controls.append(build);
    else if (hasEessi || app.variants[0].version) {
      name.append(el("small", "", hasEessi ? builds[0][1] : app.variants[0].version));
    }
    controls.append(choices);
    const show = () => {
      const variant = app.variants[build.selectedIndex];
      description.textContent = variant.description;
      description.title = variant.description;
      const topics = variant.categories.slice(0, 3);
      if (hasEessi && !variant.origin.startsWith("EESSI")) topics.push("EESSI available");
      tags.textContent = topics.join("  ·  ");
      choices.replaceChildren();
      const [first, ...others] = variant.actions;
      const launch = (action, style) => {
        const label = action.label === "Terminal" ? "Open terminal" : action.label;
        const b = button(label, () => this.start(app, action, b), style);
        b.dataset.action = action.id;
        b.disabled = this.pending.has(action.id);
        b.title = [app.name, builds[build.selectedIndex][1], label].join(" · ");
        b.setAttribute("aria-label", label === "Open" ? "Open " + app.name : label + " for " + app.name);
        return b;
      };
      choices.append(launch(first, "sd-apps-start"));
      if (others.length) {
        const more = el("div", "sd-apps-more");
        more.hidden = true;
        for (const other of others) more.append(launch(other));
        const toggle = button("•••", () => {
          more.hidden = !more.hidden;
          toggle.setAttribute("aria-expanded", String(!more.hidden));
        });
        toggle.setAttribute("aria-label", "More ways to open " + app.name);
        toggle.setAttribute("aria-expanded", "false");
        choices.append(toggle, more);
      }
    };
    build.onchange = () => {
      this.selected.set(app.name, app.variants[build.selectedIndex].buildId);
      show();
    };
    show();
    row.append(icon, info, controls);
    return row;
  }

  dispose() {
    this.stopPolling();
    super.dispose();
  }

  stopPolling() {
    this.pollToken += 1;
    if (this.pollTimer !== null) {
      window.clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }

  desktopLink() {
    const link = el("a", "", "Open desktop");
    link.href = desktopUrl().href;
    link.target = DESKTOP;
    link.onclick = event => {
      if (openDesktop()) event.preventDefault();
    };
    return link;
  }

  clearFeedback() {
    delete this.feedback.dataset.state;
    this.feedbackSpinner.hidden = true;
    this.feedbackText.textContent = "";
    this.feedbackElapsed.textContent = "";
    this.feedbackLink.hidden = true;
  }

  setFeedback(message, { busy = false, error = false, showDesktopLink = false, elapsed = "" } = {}) {
    this.feedback.dataset.state = error ? "error" : busy ? "busy" : "ok";
    this.feedbackSpinner.hidden = !busy;
    if (this.feedbackText.textContent !== message) {
      this.feedbackText.textContent = message;
    }
    this.feedbackElapsed.textContent = elapsed ? `(${elapsed})` : "";
    this.feedbackLink.hidden = !showDesktopLink;
  }

  pollLaunch(appName, statusId, token) {
    let deadline = Date.now() + 600000;
    let consecutiveErrors = 0;
    const tick = async () => {
      if (this.isDisposed || token !== this.pollToken) return;
      try {
        const info = await requestStatus(statusId);
        if (this.isDisposed || token !== this.pollToken) return;
        if (!info) {
          consecutiveErrors += 1;
          if (consecutiveErrors >= 3 || Date.now() >= deadline) {
            this.setFeedback(appName + " is starting on your desktop.", { showDesktopLink: true });
            return;
          }
        } else {
          consecutiveErrors = 0;
          if (info.status === "running") {
            this.setFeedback(appName + " is open on your desktop.", { showDesktopLink: true });
            return;
          }
          if (info.status === "failed") {
            const reason = info.detail ? ": " + info.detail : ".";
            this.setFeedback("Could not start " + appName + reason, { error: true, showDesktopLink: true });
            return;
          }
          if (info.status === "timed_out") {
            this.setFeedback(appName + " is still starting; check your desktop.", { showDesktopLink: true });
            return;
          }
          if (info.status === "exited") {
            this.setFeedback(appName + " finished on your desktop.", { showDesktopLink: true });
            return;
          }
          if (info.status === "idle") {
            this.setFeedback(appName + " launched on your desktop.", { showDesktopLink: true });
            return;
          }
          if (info.status === "starting") {
            const detail = info.detail || "";
            if (detail.startsWith("Waiting for download") || detail.startsWith("Downloading")) {
              deadline = Math.max(deadline, Date.now() + 600000);
            }
            const secs = Math.max(0, Math.round(info.elapsed || 0));
            const msg = detail
              ? `Starting ${appName} — ${detail}`
              : secs >= 3
                ? `Starting ${appName} on your desktop (first launch from CVMFS may take a few minutes)…`
                : `Starting ${appName} on your desktop…`;
            this.setFeedback(msg, {
              busy: true,
              showDesktopLink: true,
              elapsed: secs >= 1 ? formatElapsed(secs) : "",
            });
          }
        }
      } catch {
        if (this.isDisposed || token !== this.pollToken) return;
        consecutiveErrors += 1;
        if (consecutiveErrors >= 3 || Date.now() >= deadline) {
          this.setFeedback(appName + " is starting on your desktop.", { showDesktopLink: true });
          return;
        }
      }
      if (Date.now() < deadline && !this.isDisposed && token === this.pollToken) {
        this.pollTimer = window.setTimeout(tick, 1500);
      } else if (!this.isDisposed && token === this.pollToken) {
        this.setFeedback(appName + " is still starting; check your desktop.", { showDesktopLink: true });
      }
    };
    this.pollTimer = window.setTimeout(tick, 500);
  }

  async start(app, action, button) {
    if (this.pending.has(action.id)) return;
    this.pending.add(action.id);
    this.stopPolling();
    const token = this.pollToken;
    const origLabel = button.textContent;
    button.disabled = true;
    button.textContent = "Starting…";
    this.setFeedback("Starting " + app.name + "…", { busy: true });
    // Reserve the named tab inside the user gesture, before the async POST.
    const tab = window.open("", DESKTOP);
    let placeholder = false;
    try {
      if (tab && tab.location.href === "about:blank") {
        placeholder = true;
        renderDesktopPlaceholder(tab, app.name);
      }
    } catch { /* A tab that navigated away will be returned to the stream. */ }
    try {
      const result = await request(action.id);
      openDesktop(tab);
      if (this.isDisposed || token !== this.pollToken) return;
      if (result.status === "raised") {
        this.setFeedback(app.name + " is already open on your desktop.", { showDesktopLink: true });
      } else {
        this.setFeedback(
          "Starting " + app.name + " on your desktop…",
          { busy: true, showDesktopLink: true }
        );
        this.pollLaunch(app.name, result.launchId || action.id, token);
      }
    } catch (error) {
      if (placeholder && !tab.closed) tab.close();
      if (!this.isDisposed && token === this.pollToken) {
        this.setFeedback(error.message, { error: true });
      }
    } finally {
      this.pending.delete(action.id);
      const current = this.list.querySelector(`[data-action="${action.id}"]`);
      if (current) {
        current.disabled = false;
        current.textContent = origLabel;
      }
    }
  }
}

export function registerApplications(app, launcher, palette, icon) {
  let widget;
  app.commands.addCommand(COMMAND, {
    label: "Applications",
    caption: "Search and start desktop apps, containers and terminals",
    icon,
    execute: () => {
      if (!widget || widget.isDisposed) {
        widget = new MainAreaWidget({ content: new Applications() });
        widget.id = "scidesktop-applications";
        widget.title.label = "Applications";
        widget.title.icon = icon;
        widget.title.closable = true;
        app.shell.add(widget, "main");
      }
      app.shell.activateById(widget.id);
      widget.content.activate();
      return widget;
    },
  });
  launcher?.add({ command: COMMAND, category: "Scidesktop", categoryRank: -1, rank: 1 });
  palette?.addItem({ command: COMMAND, category: "Scidesktop" });
}
