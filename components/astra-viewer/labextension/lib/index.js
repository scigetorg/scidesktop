/**
 * Open `astra.yaml` from the file browser in the ASTRA provenance viewer.
 *
 * Ported from neurodesk/neurodesktop (extensions/neurodesk-launcher/src/astraViewer.ts,
 * MIT, Copyright (c) 2021 NeuroDesk).
 *
 * Registers a pattern file type for `astra.yaml` / `*.astra.yaml` and a
 * read-only document widget factory as its default. The graph model and
 * self-contained SVG frontend are served by the `neurodesk_astra_view.serverext`
 * server extension behind Jupyter's authentication.
 */

import { PathExt, URLExt } from "@jupyterlab/coreutils";
import { ABCWidgetFactory, DocumentWidget } from "@jupyterlab/docregistry";
import { ServerConnection } from "@jupyterlab/services";
import { Widget } from "@lumino/widgets";

export const ASTRA_FILE_TYPE = "astra-yaml";
export const ASTRA_FACTORY = "ASTRA Viewer";
/** Matched against the basename; only ASTRA specs, never ordinary YAML. */
export const ASTRA_FILENAME_PATTERN = "^astra\\.ya?ml$|\\.astra\\.ya?ml$";

/**
 * Run-evidence filenames recognised beside a spec, in the order
 * `neurodesk_astra_view.manifest._directory_run_file` lists them.
 */
export const ASTRA_RUN_EVIDENCE_NAMES = [
  "run-manifest.json",
  "manifest.json",
  "status.json",
  "ro-crate-metadata.json",
];

const STYLE_ELEMENT_ID = "neurodesk-astra-view-style";

/**
 * The subset of the anywidget model contract that `static/index.js` uses.
 */
export class RenderModel {
  constructor(state) {
    this._state = state;
    this._listeners = new Map();
  }

  get(key) {
    return this._state[key];
  }

  set(key, value) {
    this._state[key] = value;
    const listeners = this._listeners.get(`change:${key}`);
    if (listeners) {
      [...listeners].forEach((listener) => listener());
    }
  }

  save_changes() {
    // No kernel to sync with; state is already applied.
  }

  on(event, listener) {
    let listeners = this._listeners.get(event);
    if (!listeners) {
      listeners = new Set();
      this._listeners.set(event, listeners);
    }
    listeners.add(listener);
  }

  off(event, listener) {
    this._listeners.get(event)?.delete(listener);
  }
}

async function fetchViewerAsset(kind, settings) {
  const url = URLExt.join(
    settings.baseUrl,
    "neurodesk-astra-view",
    "asset",
    kind
  );
  const response = await ServerConnection.makeRequest(url, {}, settings);
  if (!response.ok) {
    throw new Error(
      `the neurodesk_astra_view server extension did not serve the viewer ` +
        `${kind} (HTTP ${response.status})`
    );
  }
  return response.text();
}

let viewerModulePromise = null;

/**
 * Load the anywidget frontend once per page: inject its stylesheet and import
 * the served ESM renderer as a blob module.
 */
function loadViewerModule(settings) {
  if (!viewerModulePromise) {
    viewerModulePromise = (async () => {
      const [esm, css] = await Promise.all([
        fetchViewerAsset("esm", settings),
        fetchViewerAsset("css", settings),
      ]);
      if (!document.getElementById(STYLE_ELEMENT_ID)) {
        const style = document.createElement("style");
        style.id = STYLE_ELEMENT_ID;
        style.textContent = css;
        document.head.appendChild(style);
      }
      const blobUrl = URL.createObjectURL(
        new Blob([esm], { type: "text/javascript" })
      );
      try {
        return await import(/* webpackIgnore: true */ blobUrl);
      } finally {
        URL.revokeObjectURL(blobUrl);
      }
    })().catch((error) => {
      // A transient failure (server still starting) must not poison every
      // later open, so forget the rejected promise before rethrowing.
      viewerModulePromise = null;
      throw error;
    });
  }
  return viewerModulePromise;
}

async function fetchGraph(settings, spec, universeId, run) {
  const query = { spec };
  if (universeId !== null) {
    query.universe_id = universeId;
  }
  if (run) {
    query.run = run;
  }
  const url =
    URLExt.join(settings.baseUrl, "neurodesk-astra-view", "graph") +
    URLExt.objectToQueryString(query);
  const response = await ServerConnection.makeRequest(url, {}, settings);
  if (!response.ok) {
    throw new Error(
      `the neurodesk_astra_view server extension did not answer for ` +
        `${spec} (HTTP ${response.status})`
    );
  }
  return response.json();
}

/**
 * The document content: a universe picker and a refresh above the graph.
 */
class AstraDocumentContent extends Widget {
  constructor(context, contents) {
    super();
    this._context = context;
    this._contents = contents;
    this._model = null;
    this._cleanup = null;
    this._reloadSequence = 0;
    this._selectedUniverse = null;
    this.addClass("nd-astra-document");

    const bar = document.createElement("div");
    bar.className = "nd-astra-universe-bar";
    const label = document.createElement("label");
    label.textContent = "Universe";
    this._universeSelect = document.createElement("select");
    this._universeSelect.addEventListener("change", () => {
      this._selectedUniverse = this._universeSelect.value;
      void this._reload();
    });
    label.appendChild(this._universeSelect);
    bar.appendChild(label);

    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.className = "nd-astra-refresh";
    refresh.textContent = "Refresh";
    refresh.title =
      "Re-read the spec directory. Run evidence written after a job finishes " +
      "is picked up here.";
    refresh.addEventListener("click", () => {
      void this._refresh();
    });
    bar.appendChild(refresh);

    this._host = document.createElement("div");
    this._host.className = "nd-astra-host";

    this.node.appendChild(bar);
    this.node.appendChild(this._host);

    void context.ready
      .then(async () => {
        if (this.isDisposed) {
          return;
        }
        await this._reload();
        if (!this.isDisposed) {
          context.fileChanged.connect(this._onFileChanged, this);
        }
      })
      .catch((error) => {
        if (!this.isDisposed) {
          this._host.textContent = `The ASTRA document could not load: ${
            error instanceof Error ? error.message : error
          }`;
        }
      });
  }

  dispose() {
    if (this.isDisposed) {
      return;
    }
    this._context.fileChanged.disconnect(this._onFileChanged, this);
    this._disposeRender();
    super.dispose();
  }

  _onFileChanged() {
    void this._reload();
  }

  async _refresh() {
    await this._reload();
  }

  async _discoverRun() {
    const directory = PathExt.dirname(this._context.path);
    let present = [];
    try {
      const listing = await this._contents.get(directory, { content: true });
      present = (listing.content || [])
        .filter(
          (entry) =>
            entry.type === "file" &&
            ASTRA_RUN_EVIDENCE_NAMES.includes(entry.name)
        )
        .map((entry) => entry.name);
    } catch {
      return null;
    }
    if (present.length === 0) {
      return null;
    }
    if (present.length > 1) {
      return directory || ".";
    }
    return PathExt.join(directory, present[0]);
  }

  /**
   * Populate the universe picker from `graph.meta.universes` (in-file ASTRA 0.1
   * universes returned by the server on the first request, avoiding a second
   * round trip). Preserves the user's selection across refreshes and invalid saves.
   */
  _syncUniverses(graph) {
    const meta =
      graph.meta && typeof graph.meta === "object" ? graph.meta : {};
    if (meta.valid === false || !Array.isArray(meta.universes)) {
      return;
    }
    const universes = [];
    for (const entry of meta.universes) {
      if (entry && typeof entry === "object" && typeof entry.id === "string" && entry.id) {
        universes.push({
          id: entry.id,
          label:
            typeof entry.label === "string" && entry.label
              ? entry.label
              : entry.id,
        });
      }
    }
    const previous = this._selectedUniverse;
    this._universeSelect.replaceChildren();
    const specOnly = document.createElement("option");
    specOnly.value = "";
    specOnly.textContent = "(spec only)";
    this._universeSelect.appendChild(specOnly);
    for (const item of universes) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.label;
      this._universeSelect.appendChild(option);
    }
    const hasOption = (value) =>
      Array.from(this._universeSelect.options).some(
        (option) => option.value === value
      );
    if (previous !== null && hasOption(previous)) {
      this._universeSelect.value = previous;
    } else if (
      typeof meta.universe_id === "string" &&
      hasOption(meta.universe_id)
    ) {
      this._universeSelect.value = meta.universe_id;
      this._selectedUniverse = meta.universe_id;
    } else {
      this._universeSelect.value = "";
      if (previous !== null) {
        this._selectedUniverse = "";
      }
    }
  }

  async _reload() {
    const sequence = ++this._reloadSequence;
    const settings = ServerConnection.makeSettings();
    const mode = this._model ? this._model.get("mode") : "flow";
    this._host.textContent = "Loading ASTRA graph\u2026";
    try {
      const run = await this._discoverRun();
      if (this.isDisposed || sequence !== this._reloadSequence) {
        return;
      }
      const [viewer, graph] = await Promise.all([
        loadViewerModule(settings),
        fetchGraph(
          settings,
          this._context.path,
          this._selectedUniverse,
          run
        ),
      ]);
      if (this.isDisposed || sequence !== this._reloadSequence) {
        return;
      }
      this._syncUniverses(graph);
      this._disposeRender();
      this._host.replaceChildren();
      this._model = new RenderModel({
        graph,
        mode,
        selected_node: null,
        expanded: [],
      });
      const cleanup = viewer.render({ model: this._model, el: this._host });
      this._cleanup = typeof cleanup === "function" ? cleanup : null;
    } catch (error) {
      if (!this.isDisposed && sequence === this._reloadSequence) {
        this._disposeRender();
        this._host.textContent = `The ASTRA viewer could not render ${
          this._context.path
        }: ${error instanceof Error ? error.message : error}`;
      }
    }
  }

  _disposeRender() {
    if (this._cleanup) {
      try {
        this._cleanup();
      } catch (error) {
        console.warn("scidesktop-astra-viewer: cleanup failed", error);
      }
      this._cleanup = null;
    }
    this._model = null;
  }
}

class AstraViewerFactory extends ABCWidgetFactory {
  constructor(options, contents) {
    super(options);
    this._contents = contents;
  }

  createNewWidget(context) {
    const content = new AstraDocumentContent(context, this._contents);
    return new DocumentWidget({ content, context });
  }
}

const astraViewerPlugin = {
  id: "scidesktop-astra-viewer:plugin",
  description:
    "Open astra.yaml files from the file browser in the ASTRA provenance viewer",
  autoStart: true,
  activate: (app) => {
    app.docRegistry.addFileType({
      name: ASTRA_FILE_TYPE,
      displayName: "ASTRA Analysis",
      // Pattern only: an extensions entry would claim every ordinary .yaml.
      extensions: [],
      pattern: ASTRA_FILENAME_PATTERN,
      mimeTypes: ["text/yaml"],
      contentType: "file",
      fileFormat: "text",
    });
    const factory = new AstraViewerFactory(
      {
        name: ASTRA_FACTORY,
        modelName: "text",
        fileTypes: [ASTRA_FILE_TYPE],
        defaultFor: [ASTRA_FILE_TYPE],
        readOnly: true,
      },
      app.serviceManager.contents
    );
    app.docRegistry.addWidgetFactory(factory);
  },
};

export default astraViewerPlugin;
