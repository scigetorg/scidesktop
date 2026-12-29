/* Runs in the T3 Code page before its modules capture fetch and WebSocket.
 * T3's client addresses its own server from the root of the origin; under the
 * notebook server it lives below PREFIX. Requests to other origins (remote
 * environments the user added) keep their URLs.
 */
(() => {
  const prefix = __T3_CODE_PREFIX__;
  const BRAND_TITLE = 'scigent.ai';
  // Keep the browser tab aligned with the scigent.ai launcher identity when
  // T3 Code's router updates document.title for threads or channels.
  function formatTitle(value) {
    const raw = String(value ?? '').trim();
    if (!raw) return BRAND_TITLE;
    return raw.replace(/(^| - |: )T3 Code(?:\s+\([^)]+\))?$/, `$1${BRAND_TITLE}`);
  }
  window.__t3CodeFormatTitle = formatTitle;
  const titleDesc = typeof Document !== 'undefined'
    ? Object.getOwnPropertyDescriptor(Document.prototype, 'title')
    : null;
  if (titleDesc?.get && titleDesc?.set) {
    Object.defineProperty(document, 'title', {
      configurable: true,
      enumerable: true,
      get() {
        return titleDesc.get.call(document);
      },
      set(value) {
        const next = formatTitle(value);
        if (titleDesc.get.call(document) !== next) titleDesc.set.call(document, next);
      },
    });
  }
  function target(value) {
    const url = new URL(value, location.href);
    const protocol = url.protocol.replace(/^ws/, 'http');
    const local = url.host === location.host && protocol === location.protocol;
    if (local && !url.pathname.startsWith(prefix)) {
      url.pathname = prefix + url.pathname.replace(/^\//, '');
    }
    return { url: url.href, local };
  }
  window.__t3CodeTarget = target;
  // The proxy iframe's sandbox follows its popups and can block a provider's
  // sign-in page. Let the same-origin notebook open only the blank window.
  // T3 clears the opener and follows a no-referrer link in the new tab.
  const SIGN_IN_PAGES = new Set([
    'https://accounts.google.com/o/oauth2/auth',
    'https://accounts.google.com/o/oauth2/v2/auth',
    'https://claude.ai/oauth/authorize',
    'https://claude.com/cai/oauth/authorize',
    'https://platform.claude.com/oauth/authorize'
  ]);
  window.__t3CodePopupHost = value => {
    if (!window.frameElement?.sandbox?.contains('allow-popups')) return window;
    let url;
    try {
      url = new URL(value);
    } catch {
      return window;
    }
    if (!url.username && !url.password && SIGN_IN_PAGES.has(url.origin + url.pathname)) return window.parent;
    return window;
  };
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const mapped = target(input instanceof Request ? input.url : input);
    if (!mapped.local) return originalFetch(input, init);
    if (!(input instanceof Request)) return originalFetch(mapped.url, init);
    // Passing a Request as RequestInit exposes its ReadableStream body, which
    // Firefox can stringify rather than upload. Only this branch reads the
    // body; fetch(url, init) keeps its Blob, FormData or stream as given.
    const request = new Request(input, init);
    return originalFetch(mapped.url, {
      method: request.method, headers: request.headers,
      body: request.body === null ? undefined : await request.arrayBuffer(),
      credentials: request.credentials, mode: request.mode, cache: request.cache,
      redirect: request.redirect, referrer: request.referrer,
      referrerPolicy: request.referrerPolicy, integrity: request.integrity,
      keepalive: request.keepalive, signal: request.signal
    });
  };
  const OriginalWebSocket = window.WebSocket;
  window.WebSocket = class extends OriginalWebSocket {
    constructor(url, protocols) {
      super(target(url).url, protocols);
    }
  };
  // T3's own Connect button signs in through t3.codes, which accepts its own
  // origins only, so here it could only spin (and on non-t3.codes origins T3
  // 0.1.16 omits its sidebar sign-in button altogether). Hide any native
  // Connect button T3 renders and, where the image sets up T3 Connect itself
  // (docs/t3-connect.md), provide a button in the sidebar footer (and beside
  // any replaced button) that opens the session's setup page instead.
  const connect = __T3_CODE_CONNECT__;
  const openConnect = () => {
    let host = window;
    try {
      if (window.frameElement?.sandbox?.contains('allow-popups')) host = window.parent;
    } catch {
      // Cross-origin framing: fall back to current window.
    }
    host.open(connect, '_blank', 'noopener');
  };
  const SIDEBAR_BTN_CLASS =
    'peer/menu-button flex w-full cursor-pointer items-center gap-[var(--sidebar-control-gap)] ' +
    'overflow-hidden text-left focus-visible:outline-hidden ring-ring ' +
    'hover:bg-sidebar-row-hover hover:text-sidebar-foreground focus-visible:ring-2 ' +
    'focus-visible:ring-inset active:bg-sidebar-row-active active:text-sidebar-foreground ' +
    'h-8 rounded-[var(--control-radius)] px-[var(--sidebar-row-content-inset)] py-1.5 ' +
    'text-sm font-medium text-sidebar-foreground ' +
    "[&>span:last-child]:truncate [&>svg:not([class*='size-'])]:size-4 [&>svg]:shrink-0 " +
    '[&>svg]:text-[var(--sidebar-icon-color)] hover:[&>svg]:text-sidebar-foreground';
  const createSidebarConnect = () => {
    const menu = document.createElement('ul');
    menu.dataset.sidebar = 'menu';
    menu.dataset.slot = 'sidebar-menu';
    menu.className = 'flex w-full min-w-0 flex-col gap-1';
    const item = document.createElement('li');
    item.dataset.sidebar = 'menu-item';
    item.dataset.slot = 'sidebar-menu-item';
    item.className = 'group/menu-item relative';
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.sidebar = 'menu-button';
    button.dataset.slot = 'sidebar-menu-button';
    button.dataset.size = 'default';
    button.dataset.sessionConnect = 'true';
    button.className = SIDEBAR_BTN_CLASS;
    button.title = 'Set up T3 Connect';
    button.onclick = openConnect;
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('fill', 'none');
    icon.setAttribute('stroke', 'currentColor');
    icon.setAttribute('stroke-width', '2');
    icon.setAttribute('stroke-linecap', 'round');
    icon.setAttribute('stroke-linejoin', 'round');
    icon.setAttribute('aria-hidden', 'true');
    for (const [tag, attrs] of [
      ['path', { d: 'M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4' }],
      ['polyline', { points: '10 17 15 12 10 7' }],
      ['line', { x1: '15', x2: '3', y1: '12', y2: '12' }],
    ]) {
      const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
      icon.append(node);
    }
    const label = document.createElement('span');
    label.textContent = 'T3 Connect';
    button.append(icon, label);
    item.append(button);
    menu.append(item);
    return menu;
  };
  const isNativeConnectButton = button => {
    if (button.dataset.sessionConnect) return false;
    // Never hide sidebar thread rows or project items whose title mentions "T3 Connect".
    if (button.closest('[data-slot="sidebar-content"]')) return false;
    const text = (button.textContent || '').trim();
    return text.length <= 48 && text.includes('T3 Connect');
  };
  const syncConnect = () => {
    for (const button of document.querySelectorAll('button:not([hidden])')) {
      if (!isNativeConnectButton(button)) continue;
      button.hidden = true;
      // The sidebar footer gets a single adapter-owned menu below, so hiding a
      // native footer button must not clone a second control beside it.
      if (!connect || button.closest('[data-slot="sidebar-footer"]')) continue;
      if (button.nextElementSibling?.dataset?.sessionConnect === 'true') continue;
      const replacement = button.cloneNode(false);
      replacement.hidden = false;
      replacement.dataset.sessionConnect = 'true';
      replacement.textContent = 'Set up T3 Connect';
      replacement.onclick = openConnect;
      button.after(replacement);
    }
    if (!connect) return;
    for (const footer of document.querySelectorAll('[data-slot="sidebar-footer"]')) {
      if (footer.querySelector('[data-session-connect]')) continue;
      footer.append(createSidebarConnect());
    }
  };
  document.addEventListener('DOMContentLoaded', () => {
    document.title = document.title;
    new MutationObserver(syncConnect).observe(document.body, { childList: true, subtree: true });
    syncConnect();
  });
})();
