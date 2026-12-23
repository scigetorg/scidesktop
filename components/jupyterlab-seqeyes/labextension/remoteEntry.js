// Opens Pulseq .seq files in the SeqEyes page (viewer.html, made by
// build-page.py) from JupyterLab's file browser.
//
// JupyterLab loads extensions as webpack module-federation containers. This is
// one written by hand, so there is no bundler and no npm lock to maintain.
//
// Security boundary: a .seq file is untrusted. The page runs in a sandboxed
// frame without allow-same-origin, so it has no cookies, no login and no access
// to JupyterLab, and the file reaches it only through scriptJson().
(() => {
  const NAME = "jupyterlab-seqeyes";
  // Above either, SeqEyes takes from tens of seconds to minutes to draw.
  const MANY_BLOCKS = 250000;
  const MANY_BYTES = 50e6;
  const MARKER = "<!-- scidesktop: sequence -->";
  let shared;

  const load = async (name) => (await Object.values(shared[name])[0].get())();

  // JSON for an inline script, with no character the HTML parser acts on.
  const scriptJson = (value) => JSON.stringify(value)
    .replace(/[<>&\u2028\u2029]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));

  // {text, blocks}, or {problem} to show instead of the viewer.
  function readSequence(base64) {
    const raw = atob(base64);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    if (!bytes.length) return { problem: "This file is empty." };
    let text;
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch { /* reported below */ }
    if (text === undefined || text.includes("\0")) {
      return { problem: "This is a binary file. SeqEyes opens Pulseq's text format here." };
    }
    const start = text.search(/^\[BLOCKS\]/m);
    if (start < 0) return { problem: "This is not a complete Pulseq file: it has no [BLOCKS] section. To see its text, right-click the file and choose Open With > Editor." };
    let blocks = 0;
    for (let at = text.indexOf("\n", start) + 1; at > 0 && at < text.length && text[at] !== "["; at = text.indexOf("\n", at) + 1) {
      if (/[\d ]/.test(text[at])) blocks += 1;
    }
    if (!blocks) return { problem: "This sequence has no blocks, so there is nothing to draw." };
    return { text, blocks, size: bytes.length };
  }

  async function plugin() {
    const [{ ABCWidgetFactory, DocumentWidget }, { Widget }, { PageConfig, URLExt }] =
      await Promise.all(["@jupyterlab/docregistry", "@lumino/widgets", "@jupyterlab/coreutils"].map(load));
    const pageUrl = URLExt.join(PageConfig.getOption("fullLabextensionsUrl"), NAME, "static", "viewer.html");

    class Viewer extends Widget {
      constructor(context) {
        super();
        this.context = context;
        this.addClass("scidesktop-seqeyes");
        context.ready.then(() => {
          if (this.isDisposed) return;
          this.open();
          context.fileChanged.connect(this.open, this);
        });
      }

      dispose() {
        URL.revokeObjectURL(this.url);
        super.dispose();
      }

      open() {
        const sequence = readSequence(this.context.model.toString());
        if (sequence.problem) {
          this.say(sequence.problem);
        } else if (sequence.blocks > MANY_BLOCKS || sequence.size > MANY_BYTES) {
          this.say(`This sequence has ${sequence.blocks.toLocaleString("en")} blocks (${Math.ceil(sequence.size / 1e6)} MB). ` +
            "Drawing it can take minutes and a lot of this browser's memory.", () => this.draw(sequence.text));
        } else {
          this.draw(sequence.text);
        }
      }

      say(message, openAnyway) {
        const box = document.createElement("div");
        box.style.cssText = "padding:24px;font-size:var(--jp-ui-font-size2);color:var(--jp-ui-font-color1)";
        box.textContent = message;
        if (openAnyway) {
          const button = document.createElement("button");
          button.className = "jp-mod-styled jp-mod-accept";
          button.style.cssText = "display:block;margin-top:16px";
          button.textContent = "Open anyway";
          button.onclick = openAnyway;
          box.append(button);
        }
        this.node.replaceChildren(box);
      }

      async draw(text) {
        const response = await fetch(pageUrl, { cache: "no-cache" });
        if (!response.ok) return this.say(`SeqEyes could not be loaded (HTTP ${response.status}).`);
        const page = await response.text();
        if (this.isDisposed) return;
        const data = "<script>" +
          `window._SEQEYES_PRELOAD=${scriptJson({ text, fileName: this.context.path.split("/").pop() })};` +
          `window._SEQEYES_OPTIONS=${scriptJson({
            theme: document.body.dataset.jpThemeLight === "false" ? "github" : "githublight",
            timeUnit: "ms", gradUnit: "mT/m", showBlocks: false, timeRange: [0, null],
          })};</script>`;
        URL.revokeObjectURL(this.url);
        this.url = URL.createObjectURL(new Blob([page.replace(MARKER, () => data)], { type: "text/html;charset=utf-8" }));
        const frame = document.createElement("iframe");
        frame.setAttribute("sandbox", "allow-scripts allow-downloads");
        frame.style.cssText = "width:100%;height:100%;border:0";
        frame.src = this.url;
        this.node.replaceChildren(frame);
      }
    }

    class Factory extends ABCWidgetFactory {
      createNewWidget(context) {
        return new DocumentWidget({ content: new Viewer(context), context });
      }
    }

    return {
      id: `${NAME}:plugin`,
      autoStart: true,
      activate: ({ docRegistry }) => {
        docRegistry.addFileType({
          name: "pulseq", displayName: "Pulseq sequence", extensions: [".seq"], mimeTypes: ["text/plain"],
        });
        // The base64 model also loads a file that is not text, which the text
        // model refuses with an error of the notebook server's.
        docRegistry.addWidgetFactory(new Factory({
          name: "SeqEyes", modelName: "base64", fileTypes: ["pulseq"], defaultFor: ["pulseq"], readOnly: true,
        }));
      },
    };
  }

  (window._JUPYTERLAB ??= {})[NAME] = {
    init: (scope) => { shared = scope; },
    get: async () => {
      const module = { __esModule: true, default: await plugin() };
      return () => module;
    },
  };
})();
