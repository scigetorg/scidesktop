const MAX_MARKDOWN_DEPTH = 4;
const MAX_MARKDOWN_LENGTH = 1000;
const LEFT_EM_BOUNDARY = /[\s([{"'/-]/;
const RIGHT_EM_BOUNDARY = /[\s)\]}.,;:!?"'/-]/;

/**
 * Validate a Markdown link target. Only credential-free https:// URLs are
 * permitted; everything else is rejected so links remain safe plain text.
 */
export function safeHttpsUrl(raw) {
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed || /[\s<>]/.test(trimmed)) return "";
  try {
    const parsed = new URL(trimmed);
    if (
      parsed.protocol !== "https:" ||
      !parsed.hostname ||
      parsed.username ||
      parsed.password
    ) {
      return "";
    }
    return parsed.href;
  } catch {
    return "";
  }
}

function findClosingBackticks(text, start, count) {
  let i = start;
  while (i < text.length) {
    if (text[i] === "`") {
      let run = 1;
      while (i + run < text.length && text[i + run] === "`") run += 1;
      if (run === count) return i;
      i += run;
    } else {
      i += 1;
    }
  }
  return -1;
}

function skipCodeSpan(text, i) {
  let run = 1;
  while (i + run < text.length && text[i + run] === "`") run += 1;
  const close = findClosingBackticks(text, i + run, run);
  return close >= 0 ? close + run : i + run;
}

function findClosingBracket(text, start) {
  let depth = 0;
  let i = start;
  while (i < text.length) {
    if (text[i] === "`") {
      i = skipCodeSpan(text, i);
      continue;
    }
    if (text[i] === "[") {
      depth += 1;
    } else if (text[i] === "]") {
      if (depth === 0) return i;
      depth -= 1;
    }
    i += 1;
  }
  return -1;
}

function findClosingParen(text, start) {
  let depth = 0;
  let i = start;
  while (i < text.length) {
    const ch = text[i];
    if (ch === "(") {
      depth += 1;
      if (depth > 4) return -1;
    } else if (ch === ")") {
      if (depth === 0) return i;
      depth -= 1;
    } else if (/\s/.test(ch) || ch === "<" || ch === ">") {
      return -1;
    }
    i += 1;
  }
  return -1;
}

function findClosingStrong(text, start) {
  let i = start;
  while (i < text.length) {
    if (text[i] === "`") {
      i = skipCodeSpan(text, i);
      continue;
    }
    if (text.startsWith("**", i)) {
      let run = 2;
      while (i + run < text.length && text[i + run] === "*") run += 1;
      if (run <= 3) {
        const close = i + run - 2;
        if (close > start && !/\s/.test(text[close - 1])) {
          return close;
        }
      }
      i += run;
      continue;
    }
    i += 1;
  }
  return -1;
}

function findClosingEmphasis(text, start) {
  let i = start;
  while (i < text.length) {
    if (text[i] === "`") {
      i = skipCodeSpan(text, i);
      continue;
    }
    if (text.startsWith("**", i)) {
      const innerEnd = findClosingStrong(text, i + 2);
      if (innerEnd >= 0) {
        i = innerEnd + 2;
        continue;
      }
      i += 2;
      continue;
    }
    if (text[i] === "*") {
      const validLeft = i > start && !/\s/.test(text[i - 1]);
      const validRight = i + 1 === text.length || RIGHT_EM_BOUNDARY.test(text[i + 1]);
      if (validLeft && validRight) return i;
    }
    i += 1;
  }
  return -1;
}

/**
 * Parse inline Markdown (`code`, **bold**, *italic*, and [label](https://...))
 * into inert tokens. Malformed, unclosed, or unsafe constructs remain literal
 * text without dropping characters.
 */
export function parseInlineMarkdown(text, { allowLinks = true, depth = 0 } = {}) {
  if (typeof text !== "string" || !text) return [];
  if (depth === 0 && text.length > MAX_MARKDOWN_LENGTH) {
    return [{ type: "text", text }];
  }
  const tokens = [];
  let buf = "";
  let i = 0;

  const flush = () => {
    if (buf) {
      tokens.push({ type: "text", text: buf });
      buf = "";
    }
  };

  while (i < text.length) {
    const ch = text[i];

    if (ch === "`") {
      let run = 1;
      while (i + run < text.length && text[i + run] === "`") run += 1;
      const close = findClosingBackticks(text, i + run, run);
      if (close >= 0) {
        let code = text.slice(i + run, close);
        if (code.length >= 2 && code.startsWith(" ") && code.endsWith(" ") && code.trim()) {
          code = code.slice(1, -1);
        }
        if (code) {
          flush();
          tokens.push({ type: "code", text: code });
          i = close + run;
          continue;
        }
      }
      buf += text.slice(i, i + run);
      i += run;
      continue;
    }

    if (ch === "[" && allowLinks && depth < MAX_MARKDOWN_DEPTH) {
      const closeBracket = findClosingBracket(text, i + 1);
      if (closeBracket > i + 1 && text[closeBracket + 1] === "(") {
        const closeParen = findClosingParen(text, closeBracket + 2);
        if (closeParen > closeBracket + 2) {
          const label = text.slice(i + 1, closeBracket);
          const href = safeHttpsUrl(text.slice(closeBracket + 2, closeParen));
          if (label.trim() && href) {
            flush();
            tokens.push({
              type: "link",
              href,
              children: parseInlineMarkdown(label, { allowLinks: false, depth: depth + 1 }),
            });
            i = closeParen + 1;
            continue;
          }
        }
      }
    }

    if (ch === "*" && text.startsWith("**", i) && depth < MAX_MARKDOWN_DEPTH) {
      let run = 2;
      while (i + run < text.length && text[i + run] === "*") run += 1;
      if (run <= 3 && i + run < text.length && !/\s/.test(text[i + run])) {
        const close = findClosingStrong(text, i + 2);
        if (close > i + 2) {
          const inner = text.slice(i + 2, close);
          if (inner && !/^\*+$/.test(inner)) {
            flush();
            tokens.push({
              type: "strong",
              children: parseInlineMarkdown(inner, { allowLinks, depth: depth + 1 }),
            });
            i = close + 2;
            continue;
          }
        }
      }
      buf += text.slice(i, i + run);
      i += run;
      continue;
    }

    if (
      ch === "*" &&
      !text.startsWith("**", i) &&
      depth < MAX_MARKDOWN_DEPTH &&
      (i === 0 || LEFT_EM_BOUNDARY.test(text[i - 1])) &&
      i + 1 < text.length &&
      !/\s/.test(text[i + 1]) &&
      text[i + 1] !== "*"
    ) {
      const close = findClosingEmphasis(text, i + 1);
      if (close > i + 1) {
        const inner = text.slice(i + 1, close);
        if (inner && !/^\*+$/.test(inner)) {
          flush();
          tokens.push({
            type: "em",
            children: parseInlineMarkdown(inner, { allowLinks, depth: depth + 1 }),
          });
          i = close + 1;
          continue;
        }
      }
    }

    buf += ch;
    i += 1;
  }

  flush();
  return tokens;
}

function renderTokens(tokens, doc) {
  const frag = doc.createDocumentFragment();
  for (const token of tokens) {
    if (token.type === "text") {
      frag.appendChild(doc.createTextNode(token.text));
    } else if (token.type === "code") {
      const node = doc.createElement("code");
      node.textContent = token.text;
      frag.appendChild(node);
    } else if (token.type === "strong") {
      const node = doc.createElement("strong");
      node.appendChild(renderTokens(token.children, doc));
      frag.appendChild(node);
    } else if (token.type === "em") {
      const node = doc.createElement("em");
      node.appendChild(renderTokens(token.children, doc));
      frag.appendChild(node);
    } else if (token.type === "link") {
      const node = doc.createElement("a");
      node.className = "sd-apps-desc-link";
      node.href = token.href;
      node.target = "_blank";
      node.rel = "noopener noreferrer";
      node.appendChild(renderTokens(token.children, doc));
      frag.appendChild(node);
    }
  }
  return frag;
}

function tokensToPlainText(tokens) {
  let out = "";
  for (const token of tokens) {
    if (token.type === "text" || token.type === "code") out += token.text;
    else if (token.children) out += tokensToPlainText(token.children);
  }
  return out;
}

/**
 * Render inline Markdown into a DOM DocumentFragment using only createTextNode,
 * createElement, and textContent.
 */
export function renderMarkdownText(text, doc = document) {
  return renderTokens(parseInlineMarkdown(text), doc);
}

/**
 * Flatten inline Markdown into plain text suitable for tooltips and search.
 */
export function markdownToPlainText(text) {
  return tokensToPlainText(parseInlineMarkdown(text));
}

/**
 * Compute button display text, tooltip, and aria-label for an application
 * launch action, preserving the underlying launcher name in metadata when it
 * differs from the display label.
 */
export function formatActionButton(appName, buildLabel, action) {
  const rawLabel = typeof action.rawLabel === "string" ? action.rawLabel.trim() : "";
  if (action.label === "Terminal") {
    const label = "Open terminal";
    return {
      label,
      title: [appName, buildLabel, label].filter(Boolean).join(" · "),
      ariaLabel: `Open terminal for ${appName}`,
    };
  }
  if (action.label === "Open") {
    const titleLabel = rawLabel ? `Open (${rawLabel})` : "Open";
    const showRawInAria = rawLabel && rawLabel.toLowerCase() !== String(appName || "").toLowerCase();
    return {
      label: "Open",
      title: [appName, buildLabel, titleLabel].filter(Boolean).join(" · "),
      ariaLabel: showRawInAria ? `Open ${appName} (${rawLabel})` : `Open ${appName}`,
    };
  }
  const label = action.label;
  const showRaw = rawLabel && rawLabel !== label;
  const titleLabel = showRaw ? `${label} (${rawLabel})` : label;
  return {
    label,
    title: [appName, buildLabel, titleLabel].filter(Boolean).join(" · "),
    ariaLabel: showRaw
      ? `Open ${label} for ${appName} (${rawLabel})`
      : `Open ${label} for ${appName}`,
  };
}

/**
 * Filter and rank applications by search query, category, and launch mode.
 * Matches both clean display labels and underlying raw launcher names as well
 * as plain-text descriptions.
 */
export function filterApplications(apps, query, category, mode) {
  const trimmed = String(query || "").trim().toLowerCase();
  const terms = trimmed ? trimmed.split(/\s+/) : [""];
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
      const actionTerms = actions.map(a => {
        const clean = a.label === "Open" ? "" : a.label.toLowerCase();
        const raw = typeof a.rawLabel === "string" ? a.rawLabel.toLowerCase() : "";
        return raw && raw !== clean ? [clean, raw] : [clean];
      });
      const plainDesc = markdownToPlainText(variant.description || "");
      const text = [
        name,
        ...actionTerms.flat(),
        variant.version,
        variant.origin,
        ...variant.categories,
        plainDesc,
        variant.description || "",
      ].join(" ").toLowerCase();
      if (!terms.every(t => text.includes(t))) continue;
      // Searching for a bundled program (e.g. FSLeyes, Writer, lowriter) promotes it.
      const index = actionTerms.findIndex(names =>
        names.some(label => label && label !== "terminal" &&
          terms.some(t => t.length > 1 && label.startsWith(t)))
      );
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
