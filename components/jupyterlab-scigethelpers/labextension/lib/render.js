export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined && text !== null) {
    node.textContent = String(text);
  }
  return node;
}

export function clearNode(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function isNumericUid(value) {
  if (typeof value === "number") {
    return Number.isInteger(value) && value >= 0;
  }
  if (typeof value === "string") {
    return /^\d+$/.test(value.trim());
  }
  return false;
}

export function extractRuntimeIdentity(info) {
  const rawUser =
    info && info.user !== undefined && info.user !== null
      ? String(info.user).trim()
      : "";
  const rawUid =
    info && info.uid !== undefined && info.uid !== null
      ? String(info.uid).trim()
      : "";
  const rawGid =
    info && info.gid !== undefined && info.gid !== null
      ? String(info.gid).trim()
      : "";
  const rawHome =
    info && info.home !== undefined && info.home !== null
      ? String(info.home).trim()
      : "";

  const userIsNumeric = isNumericUid(rawUser);
  return {
    displayUser: rawUser && !userIsNumeric ? rawUser : null,
    containerUid: rawUid || (userIsNumeric ? rawUser : null),
    containerGid: rawGid || null,
    home: rawHome || null,
  };
}

// Render inline backtick spans as <code> elements using textContent only.
export function appendTextWithInlineCode(parent, text) {
  const str = text === undefined || text === null ? "" : String(text);
  const pattern = /`([^`]+)`/g;
  let lastIndex = 0;
  let match;
  while ((match = pattern.exec(str)) !== null) {
    if (match.index > lastIndex) {
      parent.appendChild(
        document.createTextNode(str.slice(lastIndex, match.index))
      );
    }
    parent.appendChild(el("code", "jp-ScigetHelpers-inlineCode", match[1]));
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < str.length) {
    parent.appendChild(document.createTextNode(str.slice(lastIndex)));
  }
  return parent;
}

function addKvRow(dl, label, value) {
  dl.appendChild(el("dt", null, label));
  if (value && typeof value === "object") {
    const dd = el("dd");
    dd.appendChild(value);
    dl.appendChild(dd);
  } else {
    dl.appendChild(el("dd", null, value));
  }
}

export function renderEnvironment(
  container,
  { overviewError = null, info = null, liveError = null, state = {}, onToggle = null } = {}
) {
  clearNode(container);
  if (overviewError) {
    container.appendChild(
      el("p", "jp-ScigetHelpers-status jp-ScigetHelpers-statusError", overviewError)
    );
    return;
  }
  if (!info) {
    container.appendChild(
      el("p", "jp-ScigetHelpers-muted", "Loading session summary...")
    );
    return;
  }

  const dl = el("dl", "jp-ScigetHelpers-kv");
  const comps = Array.isArray(info.components) ? info.components : [];
  const identity = extractRuntimeIdentity(info);

  if (identity.displayUser) {
    addKvRow(dl, "User", identity.displayUser);
  }
  if (identity.home) {
    addKvRow(dl, "Home", el("code", "jp-ScigetHelpers-inlineCode", identity.home));
  }
  addKvRow(dl, "CPUs / RAM", `${info.cpus || "?"} CPUs, ${info.memory || "unknown"}`);
  if (info.home_disk) {
    addKvRow(
      dl,
      "Home disk",
      `${info.home_disk.free_gib} GiB free of ${info.home_disk.total_gib} GiB`
    );
  }

  const gpu = info.gpu || {};
  if (!gpu.probed) {
    addKvRow(dl, "GPU", "Not probed yet (click Probe GPU & CVMFS)");
  } else if (gpu.state === "ok" && Array.isArray(gpu.devices)) {
    addKvRow(dl, "GPU", gpu.devices.join("; "));
  } else if (gpu.state === "error") {
    addKvRow(dl, "GPU", `Error: ${gpu.error || "unknown"}`);
  } else {
    addKvRow(dl, "GPU", "None visible");
  }

  const cvmfs = info.cvmfs || {};
  if (cvmfs.mode === "disabled") {
    addKvRow(dl, "CVMFS", "Disabled");
  } else if (
    !Array.isArray(cvmfs.configured_repos) ||
    cvmfs.configured_repos.length === 0
  ) {
    addKvRow(dl, "CVMFS", "Not configured");
  } else if (!cvmfs.probed) {
    addKvRow(dl, "CVMFS", `${cvmfs.configured_repos.join(", ")} (not probed yet)`);
  } else {
    const summaries = (cvmfs.repos || []).map((r) =>
      r.ok
        ? `${r.repo} (mounted${r.host ? `, ${r.host}` : ""})`
        : `${r.repo} (${r.error || "unavailable"})`
    );
    addKvRow(dl, "CVMFS", summaries.join("; "));
  }

  if (comps.length > 0) {
    addKvRow(
      dl,
      "Components",
      el(
        "span",
        "jp-ScigetHelpers-badge jp-ScigetHelpers-badge-neutral",
        `${comps.length} installed`
      )
    );
  } else {
    addKvRow(dl, "Components", "unknown");
  }

  container.appendChild(dl);

  const detailsGroup = el("div", "jp-ScigetHelpers-detailsGroup");

  if (comps.length > 0) {
    const compDetails = el(
      "details",
      "jp-ScigetHelpers-details jp-ScigetHelpers-componentsDetails"
    );
    compDetails.setAttribute("data-section", "components");
    compDetails.open = Boolean(state && state.componentsExpanded);
    if (typeof onToggle === "function") {
      compDetails.addEventListener("toggle", () => {
        onToggle("components", Boolean(compDetails.open));
      });
    }
    const compSummary = el("summary", "jp-ScigetHelpers-detailsSummary");
    compSummary.appendChild(
      el("span", "jp-ScigetHelpers-detailsLabel", "Installed components")
    );
    compSummary.appendChild(
      el("span", "jp-ScigetHelpers-countBadge", String(comps.length))
    );
    compDetails.appendChild(compSummary);

    const slugList = el("ul", "jp-ScigetHelpers-slugList");
    for (const slug of comps) {
      const item = el("li", "jp-ScigetHelpers-slugItem");
      item.appendChild(el("code", "jp-ScigetHelpers-slugCode", String(slug)));
      slugList.appendChild(item);
    }
    compDetails.appendChild(slugList);
    detailsGroup.appendChild(compDetails);
  }

  const diagRows = [];
  if (identity.containerUid) {
    diagRows.push(["Container UID", identity.containerUid]);
  }
  if (identity.containerGid) {
    diagRows.push(["Container GID", identity.containerGid]);
  }
  if (identity.displayUser) {
    diagRows.push(["Runtime user", identity.displayUser]);
  }
  if (identity.home) {
    diagRows.push(["Home path", identity.home]);
  }
  if (cvmfs.mode) {
    diagRows.push(["CVMFS mode", String(cvmfs.mode)]);
  }
  if (Array.isArray(cvmfs.configured_repos) && cvmfs.configured_repos.length > 0) {
    diagRows.push(["CVMFS repos", cvmfs.configured_repos.join(", ")]);
  }
  if (comps.length > 0) {
    diagRows.push(["Image manifests", `${comps.length} component(s)`]);
  }

  if (diagRows.length > 0) {
    const diagDetails = el(
      "details",
      "jp-ScigetHelpers-details jp-ScigetHelpers-diagnosticsDetails"
    );
    diagDetails.setAttribute("data-section", "diagnostics");
    diagDetails.open = Boolean(state && state.diagnosticsExpanded);
    if (typeof onToggle === "function") {
      diagDetails.addEventListener("toggle", () => {
        onToggle("diagnostics", Boolean(diagDetails.open));
      });
    }
    const diagSummary = el("summary", "jp-ScigetHelpers-detailsSummary");
    diagSummary.appendChild(
      el(
        "span",
        "jp-ScigetHelpers-detailsLabel",
        "Diagnostics & technical details"
      )
    );
    diagDetails.appendChild(diagSummary);

    const diagDl = el("dl", "jp-ScigetHelpers-kv jp-ScigetHelpers-diagnosticsKv");
    for (const [label, val] of diagRows) {
      addKvRow(diagDl, label, el("code", "jp-ScigetHelpers-inlineCode", val));
    }
    diagDetails.appendChild(diagDl);
    detailsGroup.appendChild(diagDetails);
  }

  if (detailsGroup.firstChild) {
    container.appendChild(detailsGroup);
  }

  if (liveError) {
    container.appendChild(
      el("p", "jp-ScigetHelpers-status jp-ScigetHelpers-statusError", liveError)
    );
  }
}

export function renderChecks(container, checks) {
  clearNode(container);
  if (!checks) {
    const hint = el("p", "jp-ScigetHelpers-muted");
    appendTextWithInlineCode(
      hint,
      "Checks run on demand so startup stays fast. Click Run Environment Check or run `scigethelpers check` in a terminal."
    );
    container.appendChild(hint);
    return;
  }
  if (checks.error) {
    container.appendChild(
      el("p", "jp-ScigetHelpers-status jp-ScigetHelpers-statusError", checks.error)
    );
    return;
  }
  const ul = el("ul", "jp-ScigetHelpers-list");
  for (const item of checks.checks || []) {
    const li = el("li", "jp-ScigetHelpers-listItem");
    const status = String(item.status || "SKIP").toUpperCase();
    const cls =
      status === "PASS"
        ? "jp-ScigetHelpers-badge-pass"
        : status === "WARN"
          ? "jp-ScigetHelpers-badge-warn"
          : status === "FAIL"
            ? "jp-ScigetHelpers-badge-fail"
            : "jp-ScigetHelpers-badge-skip";
    li.appendChild(el("span", `jp-ScigetHelpers-badge ${cls}`, status));
    li.appendChild(el("strong", null, String(item.name || "")));
    const detail = el("span", "jp-ScigetHelpers-checkDetail");
    appendTextWithInlineCode(detail, String(item.detail || ""));
    li.appendChild(detail);
    ul.appendChild(li);
  }
  container.appendChild(ul);
}

export function renderCitations(
  container,
  { cite = null, citeMessage = "", citeError = false, openCiteBtn = null } = {}
) {
  clearNode(container);
  if (!cite) {
    if (openCiteBtn) {
      openCiteBtn.hidden = true;
    }
    container.appendChild(
      el("p", "jp-ScigetHelpers-muted", "Loading citation status...")
    );
    return;
  }

  const canOpenInLab = Boolean(cite.citations_exists && cite.relative_path);
  if (openCiteBtn) {
    openCiteBtn.hidden = !canOpenInLab;
  }

  const dl = el("dl", "jp-ScigetHelpers-kv");
  const unique = Array.isArray(cite.unique_tools) ? cite.unique_tools : [];
  dl.appendChild(el("dt", null, "Recorded"));
  dl.appendChild(
    el(
      "dd",
      null,
      `${cite.load_count || 0} module load(s) across ${unique.length} unique tool version(s)`
    )
  );
  dl.appendChild(el("dt", null, "Output file"));
  const outDd = el("dd");
  if (cite.citations_exists) {
    outDd.appendChild(
      el("code", "jp-ScigetHelpers-inlineCode", String(cite.citations_path || ""))
    );
    outDd.appendChild(
      document.createTextNode(
        cite.relative_path
          ? ` (updated ${cite.citations_mtime || "unknown"})`
          : " (outside Jupyter root_dir; open from a terminal)"
      )
    );
  } else {
    outDd.appendChild(document.createTextNode("Not yet generated ("));
    outDd.appendChild(
      el(
        "code",
        "jp-ScigetHelpers-inlineCode",
        String(cite.citations_path || "~/CITATIONS.md")
      )
    );
    outDd.appendChild(document.createTextNode(")"));
  }
  dl.appendChild(outDd);
  container.appendChild(dl);

  if (unique.length > 0) {
    const ul = el("ul", "jp-ScigetHelpers-list");
    for (const tool of unique.slice(0, 8)) {
      const label = tool.version ? `${tool.name}/${tool.version}` : tool.name;
      ul.appendChild(el("li", "jp-ScigetHelpers-listItem", label));
    }
    if (unique.length > 8) {
      ul.appendChild(
        el("li", "jp-ScigetHelpers-muted", `… and ${unique.length - 8} more`)
      );
    }
    container.appendChild(ul);
  }

  if (citeMessage) {
    container.appendChild(
      el(
        "p",
        `jp-ScigetHelpers-status${citeError ? " jp-ScigetHelpers-statusError" : ""}`,
        citeMessage
      )
    );
  }
}

export const CLI_COMMANDS = [
  "scigethelpers kernel add <module/version>",
  "scigethelpers uv init <project-folder>",
  "scigethelpers agent preflight",
  "scigethelpers --help",
];

export function renderKernels(
  container,
  { containerKernels = [], uvKernels = [], onCopy = null } = {}
) {
  clearNode(container);
  const cKernels = Array.isArray(containerKernels) ? containerKernels : [];
  const uKernels = Array.isArray(uvKernels) ? uvKernels : [];

  const summary = el(
    "p",
    "jp-ScigetHelpers-muted",
    `Registered kernels: ${cKernels.length} container kernel(s), ${uKernels.length} project uv kernel(s).`
  );
  container.appendChild(summary);

  if (cKernels.length > 0 || uKernels.length > 0) {
    const ul = el("ul", "jp-ScigetHelpers-list");
    for (const k of cKernels) {
      const li = el("li", "jp-ScigetHelpers-listItem");
      li.appendChild(
        el(
          "span",
          `jp-ScigetHelpers-badge ${k.available ? "jp-ScigetHelpers-badge-pass" : "jp-ScigetHelpers-badge-fail"}`,
          k.available ? "CONTAINER" : "MISSING"
        )
      );
      li.appendChild(
        el("span", null, `${k.display_name || k.name} (${k.module || ""})`)
      );
      ul.appendChild(li);
    }
    for (const k of uKernels) {
      const li = el("li", "jp-ScigetHelpers-listItem");
      li.appendChild(
        el(
          "span",
          `jp-ScigetHelpers-badge ${k.available ? "jp-ScigetHelpers-badge-pass" : "jp-ScigetHelpers-badge-fail"}`,
          k.available ? "UV" : "MISSING"
        )
      );
      li.appendChild(
        el("span", null, `${k.display_name || k.name} (${k.project || ""})`)
      );
      ul.appendChild(li);
    }
    container.appendChild(ul);
  }

  const cmdList = el("div", "jp-ScigetHelpers-cmdList");
  for (const cmd of CLI_COMMANDS) {
    const row = el("div", "jp-ScigetHelpers-cmdRow");
    row.appendChild(el("code", "jp-ScigetHelpers-code", cmd));
    const copyBtn = el("button", "jp-ScigetHelpers-button", "Copy");
    copyBtn.type = "button";
    if (typeof onCopy === "function") {
      copyBtn.addEventListener("click", () => void onCopy(cmd, copyBtn));
    }
    row.appendChild(copyBtn);
    cmdList.appendChild(row);
  }
  container.appendChild(cmdList);
}
