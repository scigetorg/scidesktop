"""Application catalog discovery and launch commands for JupyterLab."""

import base64
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

SCIGET = "/usr/local/bin/sciget"
ICONS = Path("/etc/scidesktop/eessi-icons")
NEUROCONTAINER_ICONS = Path("/etc/scidesktop/neurocontainer-icons")
ICON_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|svg)$")
ICON_CONTENT_TYPES = {".png": "image/png", ".svg": "image/svg+xml"}
ICON_URL_PREFIX = "scidesktop/applications/icons/"
CATEGORY_NAMES = {
    "X-ImageAnalysis": "image analysis", "X-DataAccess": "data management",
    "Development": "programming", "Graphics": "visualization", "Math": "statistics",
    "Biology": "molecular biology",
}
EESSI_LABEL = re.compile(r" \(EESSI(?:/([^()]+))?\)$")
_SMALL_WORDS = frozenset({
    "a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with",
})
_UPPER_TOKENS = frozenset({
    "2d", "3d", "api", "cli", "cpu", "csv", "gpu", "gui", "html", "http", "https",
    "ide", "json", "pdf", "sql", "svg", "ui", "vnc", "x11", "xml",
})
_CAMEL_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|\d+[A-Za-z]?|[A-Z]+")
_icon_index_cache = (None, None, {})


def resolve_icon_file(filename):
    """Return (path, content_type) for an image-baked NeuroContainer icon, or None."""
    if not isinstance(filename, str) or not ICON_FILENAME_RE.fullmatch(filename):
        return None
    candidate = NEUROCONTAINER_ICONS / filename
    try:
        if candidate.is_symlink() or not candidate.is_file():
            return None
    except OSError:
        return None
    content_type = ICON_CONTENT_TYPES.get(candidate.suffix.lower())
    return (candidate, content_type) if content_type else None


def _neurocontainer_icon_index():
    global _icon_index_cache
    index_path = NEUROCONTAINER_ICONS / "index.json"
    try:
        st = index_path.stat()
    except OSError:
        return {}
    stat_key = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
    cached_path, cached_stat, cached_map = _icon_index_cache
    if cached_path == index_path and cached_stat == stat_key:
        return cached_map
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    mapping = {
        k.casefold(): v
        for k, v in raw.items()
        if isinstance(k, str) and isinstance(v, str) and ICON_FILENAME_RE.fullmatch(v)
    } if isinstance(raw, dict) else {}
    _icon_index_cache = (index_path, stat_key, mapping)
    return mapping


def neurocontainer_icon(tool):
    """Return the relative icon endpoint URL for a NeuroContainers tool, or ''."""
    if not isinstance(tool, str):
        return ""
    key = tool.strip().casefold()
    if not key:
        return ""
    index = _neurocontainer_icon_index()
    candidates = [key]
    for suffix in ("_arm64", "-arm64", "_aarch64", "-aarch64"):
        if key.endswith(suffix):
            candidates.append(key.removesuffix(suffix))
    for candidate in candidates:
        filename = index.get(candidate)
        if filename and resolve_icon_file(filename) is not None:
            return ICON_URL_PREFIX + filename
    return ""


def shortcut_icon(entry, path):
    # Only embed the image's own icons. Never serve a path supplied by a
    # user-writable desktop entry as an authenticated web resource.
    icon = Path(entry.get("Icon", ""))
    if icon.parent != ICONS or icon.suffix != ".svg":
        slug = re.sub(r"-\d{4}-\d{2}(?:-gpu)?-\d+$", "", path.stem.removeprefix("eessi-"))
        icon = ICONS / f"{slug}.svg"
    try:
        return "data:image/svg+xml;base64," + base64.b64encode(icon.read_bytes()).decode()
    except OSError:
        return ""


def shortcuts():
    dirs = os.environ.get("SCIDESKTOP_APP_DIRS", "/opt/sciget/applications")
    for directory in dict.fromkeys(filter(None, dirs.split(os.pathsep))):
        for path in sorted(Path(directory).glob("*.desktop")):
            entry = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                if not path.is_file():
                    continue
                entry.read(path, encoding="utf-8")
                de = entry["Desktop Entry"]
                if (de.get("Type", "Application") != "Application"
                        or de.getboolean("Hidden", False) or de.getboolean("NoDisplay", False)):
                    continue
                argv = [a.replace("%%", "%") for a in shlex.split(de["Exec"])
                        if not re.fullmatch(r"%[fFuUickdDnNvm]", a)]
                terminal = de.getboolean("Terminal", False)
            except (OSError, configparser.Error, KeyError, ValueError):
                continue
            if not argv or not argv[0] or any("\0" in arg for arg in argv):
                continue
            name = de.get("Name", "").strip() or path.stem
            origin = "Desktop"
            version = ""
            match = EESSI_LABEL.search(name)
            if match:
                origin = f"EESSI {match[1]}" if match[1] else "EESSI"
                name = name[:match.start()]
                parts = re.fullmatch(r"(.+) (\d[\w.+-]*)", name)
                if parts:
                    name, version = parts.groups()
            comment = re.sub(r" via EESSI.*$", "", de.get("Comment", ""))
            # Older cached launchers used the provider as their category.
            tasks = [c.strip() for c in de.get("X-Scidesktop-Category", "").split(";")]
            categories = [c for c in tasks if c and c != "EESSI"] or [
                CATEGORY_NAMES.get(cat, cat.lower()) for cat in de.get("Categories", "").split(";") if cat
            ]
            if terminal:
                argv = ["xfce4-terminal", "--disable-server", "-x", *argv]
            label = "Terminal" if "xfce4-terminal" in argv else "Open"
            yield name, version, origin, categories, comment, shortcut_icon(de, path), [(label, argv)]


def _norm_key(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").casefold())


def _is_subsequence(needle, haystack):
    it = iter(haystack)
    return all(ch in it for ch in needle)


def _title_word(word, *, is_first, is_last):
    low = word.casefold()
    if low in _UPPER_TOKENS:
        return word.upper()
    if word.isupper() and len(word) > 1:
        return word
    if not is_first and not is_last and low in _SMALL_WORDS:
        return low
    if word[:1].isupper() and any(ch.isupper() for ch in word[1:]):
        return word
    return word[:1].upper() + word[1:].lower()


def _format_words(words):
    last = len(words) - 1
    return " ".join(
        _title_word(word, is_first=(i == 0), is_last=(i == last))
        for i, word in enumerate(words)
    )


def _split_camel(token):
    parts = _CAMEL_TOKEN_RE.findall(token)
    if not parts or "".join(parts) != token:
        return [token]
    if (token[0].islower() and len(parts) >= 2) or len(parts) >= 3:
        return parts
    return [token]


def _humanize_label(text):
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    if " " in cleaned:
        if cleaned.islower():
            return _format_words(cleaned.split(" "))
        return cleaned
    if "_" in cleaned or "/" in cleaned or ("-" in cleaned and cleaned.islower()):
        words = []
        for seg in re.split(r"[_/\-]+", cleaned):
            if seg:
                words.extend(_split_camel(seg))
        return _format_words(words) if words else cleaned
    if "-" in cleaned:
        return cleaned
    if cleaned.islower():
        return cleaned.upper() if cleaned in _UPPER_TOKENS else cleaned[:1].upper() + cleaned[1:]
    if cleaned.isupper():
        return cleaned
    parts = _split_camel(cleaned)
    return _format_words(parts) if len(parts) > 1 else cleaned


def _strip_app_prefix(text, app_name):
    match = re.match(rf"^{re.escape(app_name)}[\s._:/-]+(.+)$", text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    if (
        len(app_name) >= 2
        and len(text) > len(app_name)
        and text[:len(app_name)].casefold() == app_name.casefold()
        and text[:len(app_name)].islower()
        and text[len(app_name)].isupper()
    ):
        return text[len(app_name):]
    return text


def _shared_abbrev_prefixes(app_name, raw_labels):
    """Detect a shared short initialism prefix (e.g. lo* for LibreOffice, pv*
    for ParaView) across 3+ lowercase single-word sub-app launchers."""
    name_alpha = re.sub(r"[^a-z]+", "", app_name.casefold())
    if len(name_alpha) < 4:
        return {}
    groups = {}
    for raw in dict.fromkeys(raw_labels):
        if re.fullmatch(r"[a-z]{5,}", raw):
            groups.setdefault(raw[:2], []).append(raw)
    stripped = {}
    for group in groups.values():
        if len(group) < 3:
            continue
        lcp = os.path.commonprefix(group)
        for plen in range(min(len(lcp), 4), 1, -1):
            prefix = lcp[:plen]
            if (
                plen >= len(name_alpha)
                or prefix[0] != name_alpha[0]
                or name_alpha.startswith(prefix)
                or not _is_subsequence(prefix, name_alpha)
            ):
                continue
            remainders = [raw[plen:] for raw in group]
            if (
                all(len(rem) >= 3 and any(ch in "aeiouy" for ch in rem) for rem in remainders)
                and len(set(remainders)) == len(remainders)
            ):
                for raw in group:
                    stripped[raw] = prefix
                break
    return stripped


def format_catalog_actions(app_name, launchers, target):
    """Build (display_label, argv, raw_label) entries for a catalog app while
    preserving exact launch arguments."""
    app_key = _norm_key(app_name)
    entries = []
    seen_argv = set()
    primary_seen = False
    for launcher in launchers:
        raw = _clean_label(launcher.get("label", ""))
        if not raw:
            continue
        argv = [SCIGET, "exec", *target, *launcher["args"]]
        argv_key = tuple(argv)
        if argv_key in seen_argv:
            continue
        seen_argv.add(argv_key)
        is_primary = (not primary_seen) and bool(app_key) and _norm_key(raw) == app_key
        if is_primary:
            primary_seen = True
        entries.append((raw, argv, is_primary))

    abbrev = _shared_abbrev_prefixes(
        app_name, [raw for raw, _, is_primary in entries if not is_primary]
    )
    formatted = []
    for raw, argv, is_primary in entries:
        if is_primary:
            label = "Open"
        else:
            trimmed = raw[len(abbrev[raw]):] if raw in abbrev else _strip_app_prefix(raw, app_name)
            label = _humanize_label(trimmed) or raw
            # Reserve "Terminal" and "Open" for shell/primary actions so launch-type
            # filtering never misclassifies a graphical sub-app.
            if label in ("Open", "Terminal"):
                fallback = _humanize_label(raw)
                label = fallback if fallback not in ("Open", "Terminal") else f"Launch {raw}"
        formatted.append([label, argv, raw, is_primary])

    counts = {}
    for label, _, _, is_primary in formatted:
        if not is_primary:
            counts[label.casefold()] = counts.get(label.casefold(), 0) + 1
    for item in formatted:
        if not item[3] and counts.get(item[0].casefold(), 0) > 1:
            item[0] = item[2]

    actions = []
    for label, argv, raw, is_primary in formatted:
        action = (label, argv, raw)
        actions.insert(0 if is_primary else len(actions), action)
    actions.append(("Terminal", [SCIGET, "shell", *target], ""))
    return actions


def catalog():
    output = subprocess.run([SCIGET, "find", "--json"], check=True, capture_output=True, timeout=5)
    # sciget sorts versions numerically, oldest first.
    for app in reversed(json.loads(output.stdout)):
        # Another catalog's copy of this name is the one sciget runs.
        if app["shadowed"]:
            continue
        name = app["tool"]
        target = ["--catalog", app["catalog"], "--", app["name"]]
        actions = format_catalog_actions(name, app["launchers"], target)
        yield name, app["version"], app["catalog"], app["categories"], app["description"], neurocontainer_icon(name), actions


def applications(*, include_catalog=True):
    """Return public metadata and a separate server-only map of launch commands."""
    groups, commands = {}, {}
    warning = ""

    def add(entries, source):
        for name, version, origin, categories, description, icon, actions in entries:
            group = groups.setdefault(name.casefold(), dict(name=name, icon=icon, variants=[]))
            if icon and not group["icon"]:
                group["icon"] = icon
            tasks = [c.strip() for c in categories or [] if c.strip()]
            variant = dict(version=version, origin=origin, categories=tasks or ["other"],
                           description=" ".join(description.split())[:500], actions=[])
            for item in actions:
                label, argv, *rest = item
                raw_label = rest[0] if rest else ""
                key = source + hashlib.sha256(json.dumps([name, version, origin, argv]).encode()).hexdigest()
                if key not in commands:
                    commands[key] = argv
                    entry = dict(id=key, label=label)
                    if raw_label and raw_label != label:
                        entry["rawLabel"] = raw_label
                    variant["actions"].append(entry)
            if variant["actions"]:
                group["variants"].append(variant)

    add(shortcuts(), "d")
    if include_catalog:
        try:
            add(catalog(), "c")
        except (OSError, subprocess.SubprocessError, ValueError):
            warning = "The catalog is unavailable. Retry after startup or run sciget refresh in a terminal."

    for group in groups.values():
        # Prefer explicit desktop shortcuts, then sciget's newest version,
        # then alternate EESSI builds. Never silently switch a chosen launch.
        group["variants"].sort(key=lambda v: (v["origin"].startswith("EESSI"), v["origin"] != "Desktop"))
    return {"apps": [groups[k] for k in sorted(groups)], "warning": warning}, commands


def _clean_label(text):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", str(text or "")).strip()[:120]


def action_titles(data):
    """Map each action ID to a concise, control-character-free display label."""
    titles = {}
    for app in data.get("apps", []):
        name = _clean_label(app.get("name", ""))
        for variant in app.get("variants", []):
            build = " · ".join(filter(None, (
                _clean_label(variant.get("version", "")),
                _clean_label(variant.get("origin", "")),
            )))
            full = f"{name} ({build})" if build else name
            for action in variant.get("actions", []):
                titles[action["id"]] = full
    return titles


def _split_eessi_terminal(argv):
    """If argv launches xfce4-terminal through eessi-launch, return
    (eessi_prefix, term_opts, inner_cmd) so the terminal opens immediately
    and loads the EESSI module inside it."""
    if not argv or Path(argv[0]).name != "eessi-launch":
        return None
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            i += 1
            break
        if arg == "--stack":
            i += 2
        elif arg.startswith("--stack="):
            i += 1
        elif arg.startswith("-"):
            return None
        else:
            break
    cmd_idx = i + 1
    if cmd_idx >= len(argv) or Path(argv[cmd_idx]).name != "xfce4-terminal":
        return None
    eessi_prefix = argv[:cmd_idx]
    term_args = argv[cmd_idx:]
    term_opts = [term_args[0]]
    j = 1
    while j < len(term_args):
        arg = term_args[j]
        if arg in ("-x", "--execute"):
            inner = term_args[j + 1:]
            return (eessi_prefix, term_opts, inner) if inner else None
        if arg in ("-e", "--command"):
            if j + 2 != len(term_args):
                return None
            try:
                inner = shlex.split(term_args[j + 1])
            except ValueError:
                return None
            return (eessi_prefix, term_opts, inner) if inner else None
        if arg.startswith("--command="):
            if j + 1 != len(term_args):
                return None
            try:
                inner = shlex.split(arg.split("=", 1)[1])
            except ValueError:
                return None
            return (eessi_prefix, term_opts, inner) if inner else None
        term_opts.append(arg)
        j += 1
    return None


LAUNCH_PYTHON = "/opt/selkies/bin/python"
LAUNCH_STATUS = "/opt/scidesktop/launch_status.py"
LAUNCH_TERMINAL_ROLE = "scidesktop-launch-terminal"


def launch_command(argv, title=""):
    """Run ready GUIs directly. Open terminals immediately with live startup
    progress and keep download prompts and errors visible."""
    safe_title = _clean_label(title)
    eessi_term = _split_eessi_terminal(argv)
    if eessi_term is not None:
        eessi_prefix, term_opts, inner = eessi_term
        if "--disable-server" not in term_opts:
            term_opts.append("--disable-server")
        banner = safe_title or _clean_label(
            next((a.split("=", 1)[1] for a in term_opts if a.startswith("--title=")), "application")
        ) or "application"
        return [
            *term_opts, "-x", LAUNCH_PYTHON, LAUNCH_STATUS,
            "run", "--mode=terminal", "--label", banner, "--", *eessi_prefix, *inner,
        ]
    if argv[0] != SCIGET or len(argv) < 2:
        return argv
    is_gui = argv[1] == "exec"
    if is_gui:
        try:
            check = subprocess.run([SCIGET, "exec", "--dry-run", *argv[2:]],
                                   capture_output=True, timeout=5)
            if check.returncode == 0:
                return argv
        except subprocess.TimeoutExpired:
            pass
    # sciget prompts before pulling a missing image, or may take minutes to
    # mount/stream on cold CVMFS. Wrap with launch_status.py run so progress,
    # prompts, and errors stay visible. All catalog values stay in argv.
    term = ["xfce4-terminal", "--disable-server"]
    if is_gui:
        term.append(f"--role={LAUNCH_TERMINAL_ROLE}")
    if safe_title:
        term.append(f"--title={safe_title}")
    banner = safe_title or _clean_label(argv[-1]) or "application"
    run_mode = "gui" if is_gui else "terminal"
    return [
        *term, "-x", LAUNCH_PYTHON, LAUNCH_STATUS,
        "run", f"--mode={run_mode}", "--label", banner, "--", *argv,
    ]
