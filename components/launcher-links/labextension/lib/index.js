import { ICommandPalette } from "@jupyterlab/apputils";
import { openDesktop, registerApplications } from "./applications";
import { URLExt } from "@jupyterlab/coreutils";
import { ILauncher } from "@jupyterlab/launcher";
import { ServerConnection } from "@jupyterlab/services";
import { LabIcon } from "@jupyterlab/ui-components";

const WEBKNOSSOS_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#38bdf8" stroke-width="1.5"/>
  <polygon points="12,4.6 18.6,8.4 12,12.2 5.4,8.4" fill="#38bdf8" opacity="0.9"/>
  <polygon points="5.4,8.4 12,12.2 12,19.4 5.4,15.6" fill="#0284c7" opacity="0.95"/>
  <polygon points="18.6,8.4 12,12.2 12,19.4 18.6,15.6" fill="#818cf8" opacity="0.9"/>
  <path d="M8.4,11.2 L12,13.2 L15.6,11.2" fill="none" stroke="#f8fafc" stroke-width="1.2" stroke-linecap="round"/>
</svg>`;

const OPENMETADATA_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#38bdf8" stroke-width="1.5"/>
  <path d="M7.5 8.5 L12 12 L16.5 8.5 M12 12 L12 16.5" fill="none" stroke="#93c5fd" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="7.5" cy="8.5" r="2.1" fill="#38bdf8"/>
  <circle cx="16.5" cy="8.5" r="2.1" fill="#818cf8"/>
  <circle cx="12" cy="12" r="2.3" fill="#0284c7" stroke="#f8fafc" stroke-width="1.1"/>
  <circle cx="12" cy="16.8" r="2.1" fill="#34d399"/>
</svg>`;

const EXTERNAL_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#182232" stroke="#60a5fa" stroke-width="1.5"/>
  <path d="M13 6h5v5M18 6l-7.5 7.5" fill="none" stroke="#38bdf8" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M17 13.5v3.5a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1h3.5" fill="none" stroke="#93c5fd" stroke-width="1.6" stroke-linecap="round"/>
</svg>`;

const APP_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#38bdf8" stroke-width="1.5"/>
  <rect x="5" y="5.5" width="14" height="3" rx="1" fill="#38bdf8" opacity="0.9"/>
  <rect x="5" y="10.5" width="6" height="8" rx="1.2" fill="#818cf8" opacity="0.85"/>
  <rect x="13" y="10.5" width="6" height="3.2" rx="1" fill="#34d399" opacity="0.9"/>
  <rect x="13" y="15.3" width="6" height="3.2" rx="1" fill="#22d3ee" opacity="0.85"/>
</svg>`;

const EESSI_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#38bdf8" stroke-width="1.5"/>
  <path d="M6.5 8h11M6.5 12h8.5M6.5 16h11" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round"/>
  <circle cx="17.5" cy="12" r="1.7" fill="#facc15"/>
</svg>`;

const WEBAPPS_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#38bdf8" stroke-width="1.5"/>
  <circle cx="12" cy="12" r="6.2" fill="none" stroke="#38bdf8" stroke-width="1.5"/>
  <ellipse cx="12" cy="12" rx="2.9" ry="6.2" fill="none" stroke="#818cf8" stroke-width="1.4"/>
  <path d="M5.9 10h12.2M5.9 14h12.2" fill="none" stroke="#93c5fd" stroke-width="1.3"/>
</svg>`;

const COMPASS_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#fb923c" stroke-width="1.5"/>
  <circle cx="12" cy="12" r="6.4" fill="none" stroke="#93c5fd" stroke-width="1.4"/>
  <polygon points="15.8,8.2 13.4,13.4 10.6,10.6" fill="#fb923c"/>
  <polygon points="8.2,15.8 10.6,10.6 13.4,13.4" fill="#e2e8f0"/>
  <circle cx="12" cy="12" r="1.2" fill="#132238" stroke="#f8fafc" stroke-width="0.9"/>
</svg>`;

const METRICS_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#34d399" stroke-width="1.5"/>
  <rect x="6" y="13" width="2.8" height="4.5" rx="0.7" fill="#38bdf8"/>
  <rect x="10.6" y="10.5" width="2.8" height="7" rx="0.7" fill="#34d399"/>
  <rect x="15.2" y="7.5" width="2.8" height="10" rx="0.7" fill="#10b981"/>
  <path d="M7.4 10.8 L12 8.4 L16.6 5.8" fill="none" stroke="#facc15" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="16.6" cy="5.8" r="1.2" fill="#facc15"/>
</svg>`;

const PIPELINE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#a78bfa" stroke-width="1.5"/>
  <ellipse cx="7.8" cy="8.6" rx="2.3" ry="1.2" fill="#22d3ee"/>
  <path d="M5.5 8.6v6.8c0 .66 1.03 1.2 2.3 1.2s2.3-.54 2.3-1.2V8.6" fill="none" stroke="#22d3ee" stroke-width="1.35"/>
  <path d="M5.5 12c0 .66 1.03 1.2 2.3 1.2s2.3-.54 2.3-1.2" fill="none" stroke="#22d3ee" stroke-width="1.15"/>
  <path d="M11 12h2.7M12.6 10.5L14 12l-1.4 1.5" fill="none" stroke="#f8fafc" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
  <polygon points="16.7,8.4 18.9,12 16.7,15.6 14.5,12" fill="#a78bfa"/>
  <circle cx="16.7" cy="12" r="1.1" fill="#f8fafc"/>
</svg>`;

const SEARCH_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#fbbf24" stroke-width="1.5"/>
  <path d="M5.8 7.5h4.2M5.8 11h2.8M5.8 14.5h4.2M5.8 17.5h6.5" fill="none" stroke="#93c5fd" stroke-width="1.5" stroke-linecap="round"/>
  <circle cx="14.2" cy="10.6" r="3.4" fill="#132238" stroke="#fbbf24" stroke-width="1.7"/>
  <path d="M16.7 13.1L18.9 15.3" fill="none" stroke="#fbbf24" stroke-width="1.9" stroke-linecap="round"/>
</svg>`;

const DASHBOARD_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">
  <rect x="2" y="2" width="20" height="20" rx="4" fill="#132238" stroke="#f472b6" stroke-width="1.5"/>
  <path d="M5.5 16.8 C7.8 16.8 8.4 10.2 11.4 11.8 C13.6 13 15 8.5 18.5 9.6 L18.5 17.5 L5.5 17.5 Z" fill="#38bdf8" opacity="0.28"/>
  <path d="M5.5 16.8 C7.8 16.8 8.4 10.2 11.4 11.8 C13.6 13 15 8.5 18.5 9.6" fill="none" stroke="#f472b6" stroke-width="1.8" stroke-linecap="round"/>
  <path d="M8.2 5.2 L8.8 7 L10.6 7.6 L8.8 8.2 L8.2 10 L7.6 8.2 L5.8 7.6 L7.6 7 Z" fill="#fde047"/>
</svg>`;

const ICON_SVGS = {
  webknossos: WEBKNOSSOS_SVG,
  openmetadata: OPENMETADATA_SVG,
  webapps: WEBAPPS_SVG,
  external: EXTERNAL_SVG,
  app: APP_SVG,
  eessi: EESSI_SVG,
  compass: COMPASS_SVG,
  metrics: METRICS_SVG,
  pipeline: PIPELINE_SVG,
  search: SEARCH_SVG,
  dashboard: DASHBOARD_SVG,
};

const ICONS = Object.fromEntries(
  Object.entries(ICON_SVGS).map(([key, svgstr]) => [
    key,
    new LabIcon({
      name: `scidesktop-launcher-links:${key}`,
      svgstr,
    }),
  ])
);

const EXTERNAL_ICONS = Object.fromEntries(
  Object.entries(ICON_SVGS).map(([key, svgstr]) => [
    key,
    new LabIcon({
      name: `scidesktop-launcher-links:ext-${key}`,
      svgstr,
    }),
  ])
);

const PROXY_SOURCE_CMD = "server-proxy:open";
const PROXY_OPEN_CMD = "scidesktop-launcher-links:open-proxy";
const PATCHED_FLAG = Symbol("scidesktopProxyIconsPatched");
const FIRST_CATEGORY = "Scidesktop";
const LAST_CATEGORY = "Coding Agent";
const BUILTIN_CATEGORIES = new Set(["Notebook", "Console", "Other"]);
const CUSTOM_CATEGORY_RANK = 1000;

function desiredCategoryRank(category, currentRank) {
  if (category === FIRST_CATEGORY) {
    return typeof currentRank === "number" ? currentRank : -1;
  }
  if (category === LAST_CATEGORY) {
    return Infinity;
  }
  if (
    typeof category === "string" &&
    category &&
    !BUILTIN_CATEGORIES.has(category) &&
    typeof currentRank !== "number"
  ) {
    return CUSTOM_CATEGORY_RANK;
  }
  return undefined;
}

function escapeXml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function safeSameOriginIconHref(raw) {
  if (typeof raw !== "string" || !raw.trim()) {
    return null;
  }
  try {
    const parsed = new URL(raw.trim(), window.location.origin);
    if (
      parsed.origin !== window.location.origin ||
      (parsed.protocol !== "http:" && parsed.protocol !== "https:")
    ) {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}

function proxyIconKey(args) {
  if (!args || typeof args !== "object") {
    return "";
  }
  return String(args.id || args.urlpath || args.title || "");
}

function installProxyIconShim(app, launcher) {
  if (launcher[PATCHED_FLAG]) {
    return;
  }
  launcher[PATCHED_FLAG] = true;

  const proxyIcons = new Map();
  let iconSeq = 0;

  if (!app.commands.hasCommand(PROXY_OPEN_CMD)) {
    app.commands.addCommand(PROXY_OPEN_CMD, {
      label: (args) =>
        app.commands.hasCommand(PROXY_SOURCE_CMD)
          ? app.commands.label(PROXY_SOURCE_CMD, args)
          : String(args?.title || ""),
      caption: (args) =>
        app.commands.hasCommand(PROXY_SOURCE_CMD)
          ? app.commands.caption(PROXY_SOURCE_CMD, args)
          : String(args?.title || ""),
      isEnabled: (args) =>
        app.commands.hasCommand(PROXY_SOURCE_CMD)
          ? app.commands.isEnabled(PROXY_SOURCE_CMD, args)
          : false,
      icon: (args) => proxyIcons.get(proxyIconKey(args)) || ICONS.app,
      execute: (args) => {
        if (args.id === "server-proxy:desktop" && args.newBrowserTab) {
          openDesktop();
          return;
        }
        return app.commands.execute(PROXY_SOURCE_CMD, args);
      },
    });
  }

  // Normalize any items registered before this plugin activated (e.g. Coding
  // Agent tiles if @plmbr/notebook-intelligence activated earlier).
  if (typeof launcher.items === "function") {
    let changed = false;
    for (const item of launcher.items()) {
      if (!item || typeof item !== "object" || Object.isFrozen(item)) {
        continue;
      }
      const nextRank = desiredCategoryRank(item.category, item.categoryRank);
      if (nextRank !== undefined && item.categoryRank !== nextRank) {
        item.categoryRank = nextRank;
        changed = true;
      }
    }
    if (
      changed &&
      launcher.stateChanged &&
      typeof launcher.stateChanged.emit === "function"
    ) {
      launcher.stateChanged.emit(void 0);
    }
  }

  // JupyterLab 4.x renders `kernelIconUrl` only for Notebook and Console
  // launcher cards. jupyter-server-proxy 4.6.x passes every tile's icon via
  // `kernelIconUrl` on a shared `server-proxy:open` command without a command
  // icon, leaving tiles in custom categories (Scidesktop, AI Ready, ...)
  // blank. Wrap `launcher.add` synchronously before server-proxy's async fetch
  // finishes so non-kernel proxy cards get a real LabIcon, Scidesktop stays
  // first, and Coding Agent stays last.
  const origAdd = launcher.add.bind(launcher);
  launcher.add = (options) => {
    if (!options || typeof options !== "object") {
      return origAdd(options);
    }
    const category = options.category;
    const nextRank = desiredCategoryRank(category, options.categoryRank);
    const isKernelCategory = category === "Notebook" || category === "Console";
    if (options.command !== PROXY_SOURCE_CMD || isKernelCategory) {
      if (nextRank !== undefined && nextRank !== options.categoryRank) {
        return origAdd({ ...options, categoryRank: nextRank });
      }
      return origAdd(options);
    }

    const key = proxyIconKey(options.args);
    const href = safeSameOriginIconHref(options.kernelIconUrl);
    let icon;
    if (href) {
      const slug = (key || String(++iconSeq))
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, "-");
      const iconName = `scidesktop-launcher-links:proxy-${slug}-${++iconSeq}`;
      const svgstr =
        `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">` +
        `<image href="${escapeXml(href)}" width="24" height="24" preserveAspectRatio="xMidYMid meet"/>` +
        `</svg>`;
      icon = new LabIcon({ name: iconName, svgstr });
    } else {
      icon = ICONS.app;
    }
    if (key) {
      proxyIcons.set(key, icon);
    }

    const nextOptions = {
      ...options,
      command: PROXY_OPEN_CMD,
    };
    if (nextRank !== undefined) {
      nextOptions.categoryRank = nextRank;
    }
    return origAdd(nextOptions);
  };
}

function isSafeHttpUrl(raw) {
  try {
    const parsed = new URL(String(raw));
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function safeSessionUrl(baseUrl, rawPath) {
  if (typeof rawPath !== "string" || !rawPath.trim()) {
    return null;
  }
  const rel = rawPath.trim();
  if (
    rel.startsWith("/") ||
    rel.includes("://") ||
    rel.includes("\\")
  ) {
    return null;
  }
  const pathPart = rel.split(/[?#]/, 1)[0];
  for (const seg of pathPart.split("/")) {
    let decoded = seg;
    try {
      decoded = decodeURIComponent(seg);
    } catch {
      return null;
    }
    if (decoded === "." || decoded === ".." || decoded.includes("/") || decoded.includes("\\")) {
      return null;
    }
  }
  try {
    const base = new URL(baseUrl, window.location.origin);
    const basePrefix = base.pathname.endsWith("/") ? base.pathname : `${base.pathname}/`;
    const baseWithSlash = new URL(basePrefix, base.origin);
    const resolved = new URL(rel, baseWithSlash);
    if (
      resolved.origin !== window.location.origin ||
      (resolved.protocol !== "http:" && resolved.protocol !== "https:") ||
      !resolved.pathname.startsWith(basePrefix)
    ) {
      return null;
    }
    return resolved.href;
  } catch {
    return null;
  }
}

function makeImageIcon(prefix, slugSource, href, seq) {
  const slug = String(slugSource || seq)
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-");
  const iconName = `scidesktop-launcher-links:${prefix}-${slug}-${seq}`;
  const svgstr =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">` +
    `<image href="${escapeXml(href)}" width="24" height="24" preserveAspectRatio="xMidYMid meet"/>` +
    `</svg>`;
  return new LabIcon({ name: iconName, svgstr });
}

async function registerLinks(app, launcher) {
  const settings = ServerConnection.makeSettings();
  const endpoint = URLExt.join(
    settings.baseUrl,
    "scidesktop-launcher-links",
    "links"
  );
  let payload;
  try {
    const resp = await ServerConnection.makeRequest(endpoint, {}, settings);
    if (!resp.ok) {
      console.warn("scidesktop-launcher-links: server returned", resp.status);
      return;
    }
    payload = await resp.json();
  } catch (err) {
    console.warn("scidesktop-launcher-links: failed to load links", err);
    return;
  }
  const links = Array.isArray(payload?.links) ? payload.links : [];
  let linkIconSeq = 0;
  for (const item of links) {
    if (!item || typeof item.title !== "string") {
      continue;
    }
    const sessionUrl = safeSessionUrl(settings.baseUrl, item.path);
    const isSessionLink = Boolean(sessionUrl);
    const targetUrl = sessionUrl || (isSafeHttpUrl(item.url) ? item.url : null);
    if (!targetUrl) {
      continue;
    }
    const cmdId = `scidesktop-launcher-links:open-${item.id || item.title}`;
    const iconHref = safeSessionUrl(settings.baseUrl, item.icon_url);
    const icon = iconHref
      ? makeImageIcon(
          isSessionLink ? "link" : "ext-link",
          item.id || item.title,
          iconHref,
          ++linkIconSeq
        )
      : isSessionLink
        ? ICONS[item.icon] || ICONS.app
        : EXTERNAL_ICONS[item.icon] || EXTERNAL_ICONS.external;
    const label = item.title;
    if (!app.commands.hasCommand(cmdId)) {
      app.commands.addCommand(cmdId, {
        label,
        caption: item.caption || `Open ${item.title}`,
        icon,
        execute: () => {
          window.open(targetUrl, "_blank", "noopener,noreferrer");
        },
      });
    }
    const category = item.category || "Scidesktop";
    launcher.add({
      command: cmdId,
      category,
      ...(category === "Scidesktop" ? { categoryRank: -1 } : {}),
      rank: typeof item.rank === "number" ? item.rank : 20,
    });
  }
}

const plugin = {
  id: "scidesktop-launcher-links:plugin",
  description: "Application browser, operator links and launcher icons",
  autoStart: true,
  optional: [ILauncher, ICommandPalette],
  activate: (app, launcher, palette) => {
    registerApplications(app, launcher, palette, ICONS.app);
    if (!launcher) {
      return;
    }
    installProxyIconShim(app, launcher);
    void registerLinks(app, launcher);
  },
};

export default plugin;
