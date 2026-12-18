"""One application list for JupyterLab and the IceWM taskbar."""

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
CATEGORY_NAMES = {
    "X-ImageAnalysis": "image analysis", "X-DataAccess": "data management",
    "Development": "programming", "Graphics": "visualization", "Math": "statistics",
    "Biology": "molecular biology",
}
EESSI_LABEL = re.compile(r" \(EESSI(?:/([^()]+))?\)$")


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


def catalog():
    output = subprocess.run([SCIGET, "find", "--json"], check=True, capture_output=True, timeout=5)
    # sciget sorts versions numerically, oldest first.
    for app in reversed(json.loads(output.stdout)):
        # Another catalog's copy of this name is the one sciget runs.
        if app["shadowed"]:
            continue
        name = app["tool"]
        target = ["--catalog", app["catalog"], "--", app["name"]]
        actions = []
        for launcher in app["launchers"]:
            label = launcher["label"].strip()
            primary = label.casefold() == name.casefold()
            action = ("Open" if primary else f"Open {label}", [SCIGET, "exec", *target, *launcher["args"]])
            if action not in actions:
                actions.insert(0 if primary else len(actions), action)
        actions.append(("Terminal", [SCIGET, "shell", *target]))
        yield name, app["version"], app["catalog"], app["categories"], app["description"], "", actions


def applications(*, include_catalog=True):
    """Return public metadata and a separate server-only map of launch commands."""
    groups, commands = {}, {}
    warning = ""

    def add(entries, source):
        for name, version, origin, categories, description, icon, actions in entries:
            group = groups.setdefault(name.casefold(), dict(name=name, icon=icon, variants=[]))
            tasks = [c.strip() for c in categories or [] if c.strip()]
            variant = dict(version=version, origin=origin, categories=tasks or ["other"],
                           description=" ".join(description.split())[:500], actions=[])
            for label, argv in actions:
                key = source + hashlib.sha256(json.dumps([name, version, origin, argv]).encode()).hexdigest()
                if key not in commands:
                    commands[key] = argv
                    variant["actions"].append(dict(id=key, label=label))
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


def launch_command(argv):
    """Run ready GUIs directly. Keep prompts and shell sessions interactive."""
    if argv[0] != SCIGET or len(argv) < 2:
        return argv
    if argv[1] == "exec":
        try:
            check = subprocess.run([SCIGET, "exec", "--dry-run", *argv[2:]],
                                   capture_output=True, timeout=5)
            if check.returncode == 0:
                return argv
        except subprocess.TimeoutExpired:
            pass
    # sciget prompts before pulling a missing image. Leave a failed command's
    # diagnostic visible until dismissed. All catalog values stay in argv.
    return ["xfce4-terminal", "--disable-server", "-x", "bash", "-c",
            '"$@" || read -rp "Press Enter to close."', "sciget", *argv]


def pick_application():
    """The desktop already has a terminal for sciget's shell and download prompts."""
    data, commands = applications()
    rows = []
    for app in data["apps"]:
        for variant in app["variants"]:
            build = " ".join(filter(None, (variant["version"], variant["origin"])))
            for action in variant["actions"]:
                rows.append(f"{action['id']}\t{app['name']}  ·  {action['label']}  ·  {build}")
    rows.append("sciget\tManage containers in sciget")
    result = subprocess.run(
        ["fzf", "--prompt=Applications > ", "--header=" + (data["warning"] or "Enter to start · Esc to cancel"),
         "--layout=reverse", "--delimiter=\t", "--with-nth=2.."],
        input="\n".join(rows), stdout=subprocess.PIPE, text=True,
    )
    if result.returncode == 0:
        key = result.stdout.split("\t", 1)[0]
        argv = [SCIGET] if key == "sciget" else commands[key]
        os.execvp(argv[0], argv)


if __name__ == "__main__":
    pick_application()
