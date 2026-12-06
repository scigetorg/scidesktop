/*
 * macOS clipboard shim for Selkies: makes Cmd+V paste reliably into both
 * terminals (xfce4-terminal, xterm) and GUI apps in Safari, Firefox, and Chrome.
 *
 * Adapted from NeuroDesk/neurodesktop's mac-clipboard-shim.js for Selkies 2.2.1:
 *   - On unshifted Mac Cmd+V, focuses a hidden offscreen <textarea> so the
 *     browser delivers a prompt-free native paste event (no clipboard-read
 *     permission required, works in Safari/Firefox/Chrome even when
 *     #overlayInput has -webkit-user-select: none or clipboard-read is denied).
 *   - Snapshots text/image from pasteEvent.clipboardData synchronously, pushes
 *     it via Selkies' own clipboard sender with force=true (so server-side
 *     offer_primary re-claims PRIMARY even if CLIPBOARD already holds the same
 *     text after terminal selection stole PRIMARY), and only injects keys if
 *     the send succeeded in the same live, focused session.
 *   - Synthesizes Shift+Insert for text (pastes in both VTE terminals via
 *     PRIMARY and GTK/Qt/Electron/browser apps via CLIPBOARD) and Ctrl+V for
 *     images, cleanly balancing any held Meta/Control modifiers without
 *     mutating Selkies' _keyDownList so consecutive Cmd chords (e.g. Cmd+V
 *     then Cmd+A while holding Cmd) keep working.
 *   - If Selkies has a pending remote-to-local clipboard write (Safari/Firefox
 *     deferred write after a remote copy), preserves the newer remote copy
 *     instead of overwriting it with stale local clipboard data.
 *
 * No-op on non-macOS platforms (and on iPadOS advertising MacIntel).
 */
(function scidesktopMacClipboardShim() {
  'use strict';

  var PASTE_TARGET_ID = 'scidesktopMacPasteTarget';
  var CLIPBOARD_FLAVOURS_MIME = 'application/x-selkies-clipboard-flavours';
  var PASTE_EVENT_TIMEOUT_MS = 500;
  var DEFERRED_LANDING_TIMEOUT_MS = 500;

  // X11 keysyms (matches selkies-core.js keytable).
  var XK_SHIFT_L = 65505;
  var XK_CONTROL_L = 65507;
  var XK_INSERT = 65379;
  var XK_V = 118;

  var HELD_MOD_CODES = ['MetaLeft', 'MetaRight', 'ControlLeft', 'ControlRight'];

  function detectMac() {
    var nav = typeof navigator !== 'undefined' ? navigator : null;
    if (!nav) return false;
    var platform = nav.platform || '';
    var ua = nav.userAgent || '';
    var touchPoints = Number(nav.maxTouchPoints || 0);
    // Exclude iPadOS desktop-mode UAs that report platform === "MacIntel".
    if (platform === 'MacIntel' && touchPoints > 1) return false;
    if (/iPad|iPhone|iPod/.test(ua)) return false;
    return /Mac/.test(platform) || /Macintosh/.test(ua);
  }

  function isVKey(e) {
    var k = (e.key || '').toLowerCase();
    if (k === 'v') return true;
    // Non-Latin keyboard layouts (e.g. Cyrillic/Greek) keep code === 'KeyV'.
    return e.code === 'KeyV' && !/^[a-z]$/i.test(e.key || '');
  }

  function isEditable(el) {
    if (!el) return false;
    if (el.id === 'overlayInput' || el.id === PASTE_TARGET_ID) return false;
    var tag = (el.tagName || '').toUpperCase();
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!el.isContentEditable;
  }

  function isVisible(el) {
    if (!el || typeof el.getBoundingClientRect !== 'function') return false;
    var rect = el.getBoundingClientRect();
    var vw = window.innerWidth || (document.documentElement ? document.documentElement.clientWidth : 0);
    var vh = window.innerHeight || (document.documentElement ? document.documentElement.clientHeight : 0);
    return rect.width > 2 && rect.height > 2
      && rect.right > 0 && rect.bottom > 0
      && rect.left < vw && rect.top < vh;
  }

  function isRealEditable(el) {
    return isEditable(el) && isVisible(el);
  }

  function createShim(opts) {
    var isMac = opts && typeof opts.isMac === 'boolean' ? opts.isMac : detectMac();
    var getInput = (opts && opts.getInput) || function () { return window.webrtcInput; };

    var pasteTarget = null;
    var activeCapture = null;
    var savedFocus = null;
    var suppressedKeyUpCode = null;
    var generation = 0;
    var pasteQueue = Promise.resolve();

    function ensurePasteTarget() {
      if (pasteTarget && pasteTarget.isConnected) return pasteTarget;
      var existing = document.getElementById(PASTE_TARGET_ID);
      if (existing) {
        pasteTarget = existing;
        return pasteTarget;
      }
      var ta = document.createElement('textarea');
      ta.id = PASTE_TARGET_ID;
      ta.setAttribute('aria-hidden', 'true');
      ta.tabIndex = -1;
      ta.style.cssText =
        'position:fixed;left:-9999px;top:0;width:1px;height:1px;opacity:0;' +
        'border:0;padding:0;margin:0;pointer-events:none;' +
        'user-select:text;-webkit-user-select:text;';
      (document.body || document.documentElement).appendChild(ta);
      pasteTarget = ta;
      return pasteTarget;
    }

    function restoreFocusIfOwned() {
      var prev = savedFocus;
      savedFocus = null;
      if (pasteTarget && document.activeElement === pasteTarget) {
        try { pasteTarget.blur(); } catch (_) {}
        if (prev && prev !== pasteTarget && prev.isConnected && typeof prev.focus === 'function') {
          try { prev.focus({ preventScroll: true }); } catch (_) {}
        }
      }
    }

    function cancelActiveCapture(restoreFocus) {
      if (!activeCapture) return;
      var cap = activeCapture;
      activeCapture = null;
      clearTimeout(cap.timer);
      if (pasteTarget) {
        pasteTarget.removeEventListener('paste', cap.onPaste);
        pasteTarget.value = '';
      }
      if (restoreFocus) restoreFocusIfOwned();
    }

    function invalidate() {
      generation += 1;
      suppressedKeyUpCode = null;
      cancelActiveCapture(true);
    }

    function injectPasteChord(kind, origInput) {
      if (isRealEditable(document.activeElement)) return false;
      var wi = getInput();
      if (!wi || typeof wi.send !== 'function') return false;
      if (origInput && wi !== origInput) return false;
      if (typeof wi.isInputAttached === 'function' && !wi.isInputAttached()) return false;

      // Read Selkies' tracked held modifiers (e.g. MetaLeft may have been
      // forwarded as XK_Alt_L or XK_Control_L when macCmdAsCtrl is on, or
      // XK_Super_L when off). Send raw ku/kd around the paste chord without
      // mutating _keyDownList so subsequent Cmd chords stay balanced.
      var kdl = wi._keyDownList || {};
      var held = [];
      for (var i = 0; i < HELD_MOD_CODES.length; i++) {
        var code = HELD_MOD_CODES[i];
        if (Object.prototype.hasOwnProperty.call(kdl, code) && kdl[code] != null) {
          held.push([code, kdl[code]]);
        }
      }

      for (var j = 0; j < held.length; j++) {
        wi.send('ku,' + held[j][1]);
      }

      if (kind === 'image') {
        wi.send('kd,' + XK_CONTROL_L);
        wi.send('kd,' + XK_V);
        wi.send('ku,' + XK_V);
        wi.send('ku,' + XK_CONTROL_L);
      } else {
        wi.send('kd,' + XK_SHIFT_L);
        wi.send('kd,' + XK_INSERT);
        wi.send('ku,' + XK_INSERT);
        wi.send('ku,' + XK_SHIFT_L);
      }

      for (var k = 0; k < held.length; k++) {
        var c = held[k][0];
        var ks = held[k][1];
        if (wi._keyDownList && wi._keyDownList[c] === ks) {
          wi.send('kd,' + ks);
        }
      }
      return true;
    }

    function enqueuePaste(gen, runFn) {
      pasteQueue = pasteQueue.then(function () {
        if (gen !== generation) return;
        return runFn();
      }).catch(function (err) {
        console.warn('Mac clipboard paste failed:', err);
      });
      return pasteQueue;
    }

    async function waitBounded(promise, ms) {
      if (!promise) return;
      try {
        await Promise.race([
          promise.catch(function () {}),
          new Promise(function (resolve) { setTimeout(resolve, ms); }),
        ]);
      } catch (_) {}
    }

    async function forceSendAndInject(gen, ctx, payload, mime, kind, origInput) {
      if (gen !== generation) return;
      if (!ctx.canSync() || !ctx.canRead()) return;

      if (ctx.clipboardSync && typeof ctx.clipboardSync.localSig === 'function'
          && typeof ctx.clipboardSync.noteLocal === 'function') {
        try {
          var sig = await ctx.clipboardSync.localSig(payload, mime);
          ctx.clipboardSync.noteLocal(sig);
        } catch (_) {}
      }

      if (gen !== generation) return;

      var skipCode = null;
      try {
        await ctx.sendClipboardData(payload, mime, function (reason, code) {
          skipCode = code || reason || 'clipboardSkipFailed';
        }, true);
      } catch (err) {
        console.warn('Mac clipboard send threw:', err);
        return;
      }

      if (skipCode || gen !== generation) return;
      injectPasteChord(kind, origInput);
    }

    function encodeFlavours(html, text) {
      var obj = { 'text/html': html };
      if (text) obj['text/plain'] = text;
      return new TextEncoder().encode(JSON.stringify(obj)).buffer;
    }

    function handlePendingRemotePaste(e, ctx) {
      e.preventDefault();
      e.stopImmediatePropagation();
      cancelActiveCapture(true);
      var gen = generation;
      var origInput = getInput();
      enqueuePaste(gen, async function () {
        if (ctx.getDeferredWriteLanding) {
          await waitBounded(ctx.getDeferredWriteLanding(), DEFERRED_LANDING_TIMEOUT_MS);
        }
        if (gen !== generation) return;
        var cs = ctx.clipboardSync;
        if (!cs) return;
        // Upstream Selkies retains lastText even after receiving a newer image
        // and tracks the current flavour in lastMime. Check lastMime first so a
        // freshly copied remote image is never overwritten by older text.
        var lastMime = typeof cs.lastMime === 'string' ? cs.lastMime : '';
        if (lastMime.indexOf('image/') === 0 && cs.lastBlob) {
          injectPasteChord('image', origInput);
          return;
        }
        var remoteText = typeof cs.lastText === 'string' ? cs.lastText : '';
        if (remoteText) {
          // Force-push so server leaves CLIPBOARD owner intact via
          // _echoes_session_clipboard and re-claims PRIMARY for Shift+Insert.
          await forceSendAndInject(gen, ctx, remoteText, 'text/plain', 'text', origInput);
        } else if (cs.lastBlob) {
          injectPasteChord('image', origInput);
        }
      });
      return true;
    }

    function onKeyEvent(e, ctx) {
      if (!isMac) return false;
      if (!e || e.__selkiesClipReplay) return false;
      if (e.type === 'keyup') {
        if (suppressedKeyUpCode && e.code === suppressedKeyUpCode) {
          suppressedKeyUpCode = null;
          e.preventDefault();
          e.stopImmediatePropagation();
          return true;
        }
        return false;
      }
      if (e.type !== 'keydown') return false;
      if (!e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || e.isComposing) return false;
      if (!isVKey(e)) return false;
      if (isRealEditable(e.target) || isRealEditable(document.activeElement)) return false;
      if (!ctx || !ctx.canSync() || !ctx.canRead()) return false;

      suppressedKeyUpCode = e.code || 'KeyV';

      if (e.repeat) {
        e.preventDefault();
        e.stopImmediatePropagation();
        return true;
      }

      // If the remote session copied newer content whose write to the local
      // clipboard is still pending/blocked (Safari/Firefox), preserve the
      // remote copy rather than overwriting it with stale local clipboard text.
      if (ctx.hasPendingServerWrite && ctx.hasPendingServerWrite()) {
        return handlePendingRemotePaste(e, ctx);
      }

      // Let the browser execute its native Paste command into our hidden
      // textarea (no preventDefault!), while stopping Selkies' own handlers
      // from prompting via navigator.clipboard.read() or sending Ctrl+V.
      e.stopImmediatePropagation();

      var ta = ensurePasteTarget();
      if (document.activeElement && document.activeElement !== ta) {
        savedFocus = document.activeElement;
      }
      // Supersede any still-waiting capture without losing savedFocus.
      cancelActiveCapture(false);

      var gen = generation;
      var origInput = getInput();
      var capture = { timer: null, onPaste: null };

      capture.onPaste = function onPaste(pasteEvent) {
        if (activeCapture !== capture) return;

        // Snapshot clipboardData synchronously before cleanup/await.
        var dt = pasteEvent.clipboardData;
        var text = '';
        var html = '';
        var imageFile = null;
        if (dt) {
          try { text = dt.getData('text/plain') || ''; } catch (_) {}
          try { html = dt.getData('text/html') || ''; } catch (_) {}
          if (ctx.binaryEnabled && ctx.binaryEnabled() && dt.items) {
            for (var i = 0; i < dt.items.length; i++) {
              var item = dt.items[i];
              if (item && item.kind === 'file' && item.type && item.type.indexOf('image/') === 0) {
                imageFile = item.getAsFile();
                if (imageFile) break;
              }
            }
          }
        }

        pasteEvent.preventDefault();
        pasteEvent.stopPropagation();
        cancelActiveCapture(true);

        // Precedence: image when binary clipboard is enabled and there is no
        // non-whitespace text; rich HTML+text flavours when HTML is present;
        // otherwise plain text.
        if (imageFile && !text.trim()) {
          var mime = imageFile.type || 'image/png';
          enqueuePaste(gen, async function () {
            var buf = await imageFile.arrayBuffer();
            if (gen !== generation) return;
            await forceSendAndInject(gen, ctx, buf, mime, 'image', origInput);
          });
        } else if (html && typeof TextEncoder !== 'undefined') {
          var flavours = encodeFlavours(html, text);
          enqueuePaste(gen, async function () {
            await forceSendAndInject(gen, ctx, flavours, CLIPBOARD_FLAVOURS_MIME, 'text', origInput);
          });
        } else if (text) {
          enqueuePaste(gen, async function () {
            await forceSendAndInject(gen, ctx, text, 'text/plain', 'text', origInput);
          });
        }
      };

      capture.timer = setTimeout(function () {
        if (activeCapture === capture) {
          cancelActiveCapture(true);
        }
      }, PASTE_EVENT_TIMEOUT_MS);

      activeCapture = capture;
      ta.addEventListener('paste', capture.onPaste);
      ta.value = '';
      try { ta.focus({ preventScroll: true }); } catch (_) { ta.focus(); }
      return true;
    }

    if (typeof window !== 'undefined') {
      window.addEventListener('blur', invalidate);
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', function () {
        if (document.hidden) invalidate();
      });
    }

    return {
      isMac: isMac,
      pasteTargetId: PASTE_TARGET_ID,
      onKeyEvent: onKeyEvent,
      onKeyDown: onKeyEvent,
      reset: invalidate,
      _injectPasteChord: injectPasteChord,
    };
  }

  var api = createShim();
  api._createForTest = createShim;
  if (typeof window !== 'undefined') {
    window.__scidesktopMacClipboard = api;
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
})();
