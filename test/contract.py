#!/usr/bin/env python3
"""Enforce the build conventions in docs/components.md.

    python3 test/contract.py static          # before building: Dockerfiles, bake file
    python3 test/contract.py layers          # after building: what each component writes
    python3 test/contract.py image <image> [ref]
                                             # a built image: the components it holds
    python3 test/contract.py added <image>   # the components the image adds to
                                             # the image it is FROM (all, for the base)
    python3 test/contract.py surfaces <image># 'full' if the image needs test/core/test_smoke.py,
                                             # 'flavour' if test/core/test_flavour.py suffices

Exit status is non-zero when any rule is broken; each violation is printed
with the rule it breaks.
"""
import ast
import concurrent.futures
from collections import deque
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BAKE = ROOT / "docker-bake.hcl"
IMAGES = ROOT / "images"
BASE_IMAGE = "scidesktop"
ASSEMBLY = IMAGES / BASE_IMAGE / "Dockerfile"
COMPONENTS = ROOT / "components"
OS_COMPONENT = "os-ubuntu"
# The one place that names architectures; everything else asks it.
TARGET_ARCH = COMPONENTS / "target-arch"
CI = ROOT / ".github" / "workflows" / "image.yml"
CI_BUILD = ROOT / ".github" / "workflows" / "_image-build.yml"
# Asking the machine instead of buildx's TARGETARCH.
ARCH_PROBE = re.compile(r"uname -m|dpkg --print-architecture")
# Where a component puts its part of the notebook server's configuration, and
# the one file that loads the parts (docs/components.md).
JUPYTER_PARTS = "etc/scidesktop/jupyter_server_config.d"
JUPYTER_LOADER = "jupyter-env/rootfs/usr/local/etc/jupyter/jupyter_server_config.py"
JUPYTER_ENV = re.compile(r"\bJUPYTER_(?:CONFIG_)?PATH\b")
MANIFESTS = "/opt/scidesktop/manifest.d"

# Bake variables that carry no "# renovate:" comment, and why.
NOT_RENOVATED = {
    "APT_SNAPSHOT": "moved by .github/workflows/apt-snapshot.yml",
    "CODEX_VERSION": "moved by .github/workflows/coding-agents.yml",
    "CLAUDE_CODE_VERSION": "moved by .github/workflows/coding-agents.yml",
    "OPENCODE_VERSION": "moved by .github/workflows/coding-agents.yml",
    "CVMFS_CONFIG_VERSION": "no release feed to track",
    "NB_USER": "setting, not a version",
    "NB_UID": "setting, not a version",
    "NB_GID": "setting, not a version",
    "PLATFORM": "build setting",
    "SCIDESKTOP_VERSION": "build date (YYYY-MM-DD), passed by CI",
    "IMAGE": "output tag",
    "MICRODESKTOP_IMAGE": "output tag",
    "DATADESKTOP_IMAGE": "output tag",
    "DERMDESKTOP_IMAGE": "output tag",
    "ECODESKTOP_IMAGE": "output tag",
    "PRECLINICALDESKTOP_IMAGE": "output tag",
    "MOLECULARIMAGINGDESKTOP_IMAGE": "output tag",
    "GENOMICSDESKTOP_IMAGE": "output tag",
    "OMOPDESKTOP_IMAGE": "output tag",
    "NEURODESKTOP_IMAGE": "output tag",
    "MRSEQDESKTOP_IMAGE": "output tag",
    "MOLECULARMODELINGDESKTOP_IMAGE": "output tag",
    "ENGINEERINGDESKTOP_IMAGE": "output tag",
    "ASTRONOMYDESKTOP_IMAGE": "output tag",
    "SLURM_TAG": "tracked by its own Renovate rule (github-tags, regex versioning)",
    "SEQEYES_COMMIT": "the source of SEQEYES_VERSION (the build checks they agree)",
    "SEQEYES_SRC": "built from SEQEYES_COMMIT",
    "SCIGET_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "SCIGET_SRC": "built from SCIGET_COMMIT",
    "NEUROCONTAINERS_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "NEUROCONTAINERS_SRC": "built from NEUROCONTAINERS_COMMIT",
    "AI_READY_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "AI_READY_SRC": "built from AI_READY_COMMIT",
    "FREEBROWSE_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "FREEBROWSE_SRC": "built from FREEBROWSE_COMMIT",
    "NEUROGLANCER_COMMIT": "tracked by its own Renovate rule (git-refs on master)",
    "NEUROGLANCER_SRC": "built from NEUROGLANCER_COMMIT",
    "JUPYTERLAB_MYST_VERSION": "tracked by its own Renovate rule (git-tags with JUPYTERLAB_MYST_COMMIT)",
    "JUPYTERLAB_MYST_COMMIT": "tracked by its own Renovate rule (git-tags with JUPYTERLAB_MYST_VERSION)",
    "JUPYTERLAB_MYST_SRC": "built from JUPYTERLAB_MYST_COMMIT",
    "JUPYTERLAB_RISE_VERSION": "must equal jupyterlab_rise in components/jupyter-env/environment.yml",
    "JUPYTERLAB_RISE_COMMIT": "pinned commit for JUPYTERLAB_RISE_VERSION (must equal jupyterlab_rise in components/jupyter-env/environment.yml)",
    "JUPYTERLAB_RISE_SRC": "built from JUPYTERLAB_RISE_COMMIT",
    "NF_NEURO_MODULES_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "NF_NEURO_MODULES_SRC": "built from NF_NEURO_MODULES_COMMIT",
    "EDMRI_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "EDMRI_SRC": "built from EDMRI_COMMIT",
    "TADRED_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "TADRED_SRC": "built from TADRED_COMMIT",
    "ESPIRIT_COMMIT": "tracked by its own Renovate rule (git-refs on master)",
    "MRTOGETHERTHON_COMMIT": "tracked by its own Renovate rule (git-refs on main)",
    "MRTOGETHERTHON_SRC": "built from MRTOGETHERTHON_COMMIT",
    "ANTIGRAVITY_ACP_VERSION": "moved by .github/workflows/coding-agents.yml",
    "ANTIGRAVITY_ACP_SHA256_AMD64": "checksum of the pinned Google CLI archive",
    "ANTIGRAVITY_ACP_SHA256_ARM64": "checksum of the pinned Google CLI archive",
    "CODEX_ACP_RANGE_EXCEPTION": "explicit override for verify_codex_acp_compatibility.cjs, not a version",
}
# Instructions the assembly may use: image metadata a component cannot provide.
ASSEMBLY_ALLOWED = {"FROM", "COPY", "LABEL", "ENV", "EXPOSE", "HEALTHCHECK",
                    "ENTRYPOINT", "CMD", "WORKDIR", "USER", "ARG", "SHELL"}

problems = []


def fail(rule, msg):
    problems.append(f"[{rule}] {msg}")


def bake_print():
    # Components are named too: one that no image copies is otherwise absent.
    run = subprocess.run(["docker", "buildx", "bake", "--print", "default", "test", *component_names()],
                         cwd=ROOT, capture_output=True, text=True)
    if run.returncode:
        sys.exit(f"docker buildx bake --print failed:\n{run.stderr}")
    return json.loads(run.stdout)


def instructions(dockerfile):
    """(instruction, text) per logical line, continuations joined."""
    lines, cur = [], ""
    for raw in dockerfile.read_text().splitlines():
        line = raw.strip()
        if not cur and (not line or line.startswith("#")):
            continue
        if line.startswith("#"):
            continue
        cur += " " + line.rstrip("\\").strip() if cur else line.rstrip("\\").strip()
        if not line.endswith("\\"):
            lines.append((cur.split()[0].upper(), cur))
            cur = ""
    return lines


def rel(path):
    return path.relative_to(ROOT)


def target_arch(naming, arch=None):
    out = subprocess.run([TARGET_ARCH, naming], env={"TARGETARCH": arch} if arch else {},
                         capture_output=True, text=True, check=True).stdout
    return out.split()


def component_names():
    return sorted(p.parent.name for p in COMPONENTS.glob("*/Dockerfile"))


def image_names():
    return sorted(p.name for p in IMAGES.iterdir() if p.is_dir())


def image_parent(targets, name):
    """Parent image name in images/ for a domain image, or None for the base."""
    return next((source.removeprefix("target:")
                 for context, source in targets.get(name, {}).get("contexts", {}).items()
                 if context == f"{source.removeprefix('target:')}-base"), None)


def added_components(targets, name):
    """Components the image adds on top of the image it is FROM (all, for the base)."""
    parent = image_parent(targets, name)
    return image_components(targets, name) - (image_components(targets, parent) if parent else set())


# Runtime surfaces that affect base startup, shells, CVMFS, modulepath,
# base Jupyter config, or desktop menus and therefore require test/core/test_smoke.py.
FULL_SMOKE_SURFACES = (
    "/usr/local/bin/before-notebook.d/",
    "/usr/local/bin/start-notebook.d/",
    "/usr/local/bin/start",
    "/etc/profile.d/",
    "/etc/bash.bashrc.d/",
    "/etc/scidesktop/home-defaults/",
    "/etc/scidesktop/modulepath.d/",
    "/etc/cvmfs/",
    "/opt/sciget/applications/",
    "/etc/X11/",
    "/etc/xdg/",
    "/etc/jupyter/",
)


def _matches_surface(path):
    """True when an installed path overlaps any FULL_SMOKE_SURFACES prefix."""
    norm = "/" + path.lstrip("/")
    return any(
        norm.startswith(prefix) or (prefix.endswith("/") and norm == prefix.rstrip("/"))
        for prefix in FULL_SMOKE_SURFACES
    )


def _component_stages(df_path):
    """Return list of (stage_name, [(ins, text), ...]) for a Dockerfile."""
    stages = []
    for ins, text in instructions(df_path):
        if ins == "FROM":
            words = [w for w in text.split()[1:] if not w.startswith("--")]
            stage = words[2].lower() if len(words) > 2 and words[1].lower() == "as" else None
            stages.append((stage, []))
        elif stages:
            stages[-1][1].append((ins, text))
    return stages


def _strip_shell_comments_and_heredocs(script: str) -> str:
    """Strip shell comments and heredoc bodies while preserving quoted strings."""
    out = []
    heredoc_queue: list[tuple[str, bool]] = []
    in_sq = in_dq = False
    for line in script.splitlines():
        if heredoc_queue:
            delim, strip_tabs = heredoc_queue[0]
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == delim:
                heredoc_queue.pop(0)
            continue
        escaped = False
        cleaned_chars = []
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if escaped:
                cleaned_chars.append(ch)
                escaped = False
                i += 1
                continue
            if ch == "\\" and not in_sq:
                cleaned_chars.append(ch)
                escaped = True
                i += 1
                continue
            if ch == "'" and not in_dq:
                in_sq = not in_sq
                cleaned_chars.append(ch)
                i += 1
                continue
            if ch == '"' and not in_sq:
                in_dq = not in_dq
                cleaned_chars.append(ch)
                i += 1
                continue
            if ch == "#" and not in_sq and not in_dq and (i == 0 or line[i - 1].isspace()):
                break
            if not in_sq and not in_dq and line.startswith("<<", i):
                if (i > 0 and line[i - 1] == "<") or (i + 2 < n and line[i + 2] == "<"):
                    while i < n and line[i] == "<":
                        cleaned_chars.append(line[i])
                        i += 1
                    continue
                cleaned_chars.append("<<")
                i += 2
                strip_tabs = i < n and line[i] == "-"
                if strip_tabs:
                    cleaned_chars.append("-")
                    i += 1
                while i < n and line[i] in " \t":
                    cleaned_chars.append(line[i])
                    i += 1
                delim_chars = []
                d_sq = d_dq = d_esc = False
                while i < n:
                    c = line[i]
                    if d_esc:
                        delim_chars.append(c)
                        cleaned_chars.append(c)
                        d_esc = False
                        i += 1
                        continue
                    if c == "\\" and not d_sq:
                        cleaned_chars.append(c)
                        d_esc = True
                        i += 1
                        continue
                    if c == "'" and not d_dq:
                        d_sq = not d_sq
                        cleaned_chars.append(c)
                        i += 1
                        continue
                    if c == '"' and not d_sq:
                        d_dq = not d_dq
                        cleaned_chars.append(c)
                        i += 1
                        continue
                    if not d_sq and not d_dq and c in " \t;|&()<>":
                        break
                    delim_chars.append(c)
                    cleaned_chars.append(c)
                    i += 1
                if delim_chars:
                    heredoc_queue.append(("".join(delim_chars), strip_tabs))
                continue
            cleaned_chars.append(ch)
            i += 1
        out.append("".join(cleaned_chars))
    return "\n".join(out)


def _copy_args(text):
    """Return (sources, dest) for a Dockerfile COPY instruction (shell or JSON form)."""
    rest = re.sub(r"^COPY\s+", "", text, flags=re.IGNORECASE).strip()
    while rest.startswith("--"):
        m = re.match(r"^--\S+\s*", rest)
        if not m:
            break
        rest = rest[m.end():]
    if rest.startswith("["):
        try:
            arr = json.loads(rest)
            if isinstance(arr, list) and len(arr) >= 2 and all(isinstance(x, str) for x in arr):
                return arr[:-1], arr[-1]
        except ValueError:
            pass
    try:
        parts = shlex.split(rest)
    except ValueError:
        parts = rest.split()
    return (parts[:-1], parts[-1]) if len(parts) >= 2 else ([], "")


def _copy_dest(text):
    """Destination path of a Dockerfile COPY instruction (shell or JSON form)."""
    _, dest = _copy_args(text)
    return dest


def _strip_run_prefix(text):
    """Strip the leading `RUN` instruction and any BuildKit `--option` flags."""
    rest = re.sub(r"^RUN\s+", "", text, flags=re.IGNORECASE).strip()
    while rest.startswith("--"):
        m = re.match(r"^--\S+\s*", rest)
        if not m:
            break
        rest = rest[m.end():]
    return rest


_SHELL_ASSIGN_RE = re.compile(
    r"""^(?:(?:export|local)\s+)?([A-Za-z_][A-Za-z0-9_]*)=['"]?(/[^\s'";|&$]+)['"]?$"""
)
_ANY_ASSIGN_RE = re.compile(r"^(?:(?:export|local)\s+)?([A-Za-z_][A-Za-z0-9_]*)=")
_VAR_REF_RE = re.compile(r"^\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))(/[^\s$]*)?$")
_VENV_PATH_RE = re.compile(r"""-m\s+venv(?:\s+--\S+)*\s+(['"]?[^\s;&|]+['"]?)""")
_PIP_TARGET_RE = re.compile(
    r"""\bpip3?\s+install\b(?:(?!&&|;|\|).)*?(?:(?<!\S)--target(?:=|\s+)|(?<!\S)-t\s+)(['"]?[^\s;&|]+['"]?)"""
)


def _resolve_shell_path(raw_token, assignments):
    """Resolve a literal path or simple `$var`/`${var}[/sub]` assignment from the same RUN."""
    token = raw_token.strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        token = token[1:-1]
    if token.startswith("/") and "$" not in token:
        return token.rstrip("/") or "/"
    m = _VAR_REF_RE.fullmatch(token)
    if m:
        var = m.group(1) or m.group(2)
        suffix = m.group(3) or ""
        base = assignments.get(var)
        if base is not None:
            return (base.rstrip("/") + suffix).rstrip("/") or "/"
    return None


def _shipped_venvs_checked(df_path):
    """Return (shipped_opt_paths, unresolved_tokens) for `-m venv` in non-test RUN stages."""
    return _shipped_opt_paths_checked(df_path, _VENV_PATH_RE)


def _shipped_pip_targets_checked(df_path):
    """Return (shipped_opt_paths, unresolved_tokens) for `pip install --target/-t` in non-test RUN stages."""
    return _shipped_opt_paths_checked(df_path, _PIP_TARGET_RE)


def _shipped_opt_paths_checked(df_path, path_re):
    """Return (sorted shipped /opt/... paths, unresolved raw tokens) for path_re
    captures in non-test RUN stages."""
    stages = _component_stages(df_path)
    created = set()
    unresolved = []
    component_copies = []
    for stage, ins_list in stages:
        if stage == "test":
            continue
        for ins, text in ins_list:
            if ins == "RUN":
                cleaned = _strip_shell_comments_and_heredocs(_strip_run_prefix(text))
                assignments = {}
                for segment in re.split(r"&&|\|\||[;\n]", cleaned):
                    seg = segment.strip()
                    if not seg:
                        continue
                    assign = _SHELL_ASSIGN_RE.fullmatch(seg)
                    if assign:
                        assignments[assign.group(1)] = assign.group(2).rstrip("/") or "/"
                        continue
                    any_assign = _ANY_ASSIGN_RE.match(seg)
                    if any_assign:
                        assignments.pop(any_assign.group(1), None)
                    for m in path_re.finditer(seg):
                        raw = m.group(1)
                        resolved = _resolve_shell_path(raw, assignments)
                        if resolved is None:
                            unresolved.append(raw)
                        else:
                            created.add(resolved)
            elif stage == "component" and ins == "COPY":
                srcs, dest = _copy_args(text)
                if srcs and dest:
                    component_copies.append((srcs, dest))
    if not created:
        return [], unresolved
    shipped = set()
    for v in created:
        for srcs, dest in component_copies:
            dest_clean = dest.rstrip("/")
            for src in srcs:
                src_clean = src.rstrip("/")
                if not src_clean:
                    mapped = (dest_clean + v) if dest_clean else v
                    if mapped.startswith("/opt/"):
                        shipped.add(mapped)
                elif v == src_clean or v.startswith(src_clean + "/"):
                    suffix = v[len(src_clean):]
                    mapped = (dest_clean + suffix) if dest_clean else (suffix or "/")
                    if mapped.startswith("/opt/"):
                        shipped.add(mapped)
    return sorted(shipped), unresolved


def image_surface(targets, name):
    """Return 'full' if the image must run test/core/test_smoke.py, else 'flavour'.

    Derived mechanically from:
    1. Any instruction in the domain image Dockerfile outside plain assembly
       (FROM, LABEL, `ENV SCIDESKTOP_FLAVOUR=<image>` and
       `COPY --link --from=<component> / /`) -> 'full'.
    2. Any component the image adds on top of its base whose rootfs/ files,
       component-stage COPY destinations, or `/out/...` paths in non-test stages
       touch FULL_SMOKE_SURFACES -> 'full'.
    """
    if name == BASE_IMAGE:
        return "full"
    all_components = set(component_names()) - {OS_COMPONENT}
    df = IMAGES / name / targets[name].get("dockerfile", "Dockerfile")
    if df.is_file():
        for ins, text in instructions(df):
            if ins in ("FROM", "LABEL") or text == f"ENV SCIDESKTOP_FLAVOUR={name}":
                continue
            m = re.fullmatch(r"COPY --link --from=(\S+) / /", text) if ins == "COPY" else None
            if m and m.group(1) in all_components:
                continue
            return "full"
    for comp in added_components(targets, name):
        root = COMPONENTS / comp / "rootfs"
        if root.is_dir():
            for path in root.rglob("*"):
                if path.is_symlink() or path.is_file():
                    if _matches_surface("/" + path.relative_to(root).as_posix()):
                        return "full"
        comp_df = COMPONENTS / comp / "Dockerfile"
        if comp_df.is_file():
            for stage, ins_list in _component_stages(comp_df):
                if stage == "test":
                    continue
                for ins, text in ins_list:
                    if stage == "component" and ins == "COPY":
                        dest = _copy_dest(text)
                        if dest and dest != "/" and _matches_surface(dest):
                            return "full"
                    elif ins in ("RUN", "COPY"):
                        for m in re.finditer(r"""/out(/[A-Za-z0-9._/@:+-]+)""", text):
                            if _matches_surface(m.group(1)):
                                return "full"
    return "flavour"


def image_components(targets, image):
    """Components the image holds: its own and those of the images it is FROM."""
    components = set(component_names()) - {OS_COMPONENT}
    found = set()
    while image in targets:
        parent = None
        for context, source in targets[image].get("contexts", {}).items():
            if context in components and source == f"target:{context}":
                found.add(context)
            elif context == f"{source.removeprefix('target:')}-base":
                parent = source.removeprefix("target:")
        image = parent
    return found


def copied_components(targets):
    """Components that an image in images/ copies: the base's, and those a
    domain image adds. Each is a bake context of the image, named after its
    component target."""
    components = set(component_names()) - {OS_COMPONENT}
    return sorted({context for image in image_names()
                   for context, source in targets.get(image, {}).get("contexts", {}).items()
                   if context in components and source == f"target:{context}"})


def _js_command_unsafe(words):
    """Return True when a parsed command invokes npm/pnpm/yarn/jlpm with install scripts enabled."""
    words = list(words)
    env = []
    while words and re.fullmatch(r"\w+=\S*", words[0]):
        env.append(words.pop(0))
    if not words:
        return False
    tool = words[0].rsplit("/", 1)[-1]
    args = [w for w in words[1:] if not w.startswith("-")]
    sub = args[0] if args else ""
    if tool in ("npm", "pnpm") and sub in ("ci", "install", "i", "add"):
        return "--ignore-scripts" not in words
    if tool in ("yarn", "jlpm") and sub in ("", "install", "add"):
        return not ({"YARN_ENABLE_SCRIPTS=0", "YARN_ENABLE_SCRIPTS=false"} & set(env))
    return False


def js_installs_with_scripts(dockerfile):
    """The JavaScript package installs in a Dockerfile's RUN instructions that
    leave lifecycle scripts on: npm and pnpm without --ignore-scripts, Yarn
    (and jlpm, JupyterLab's Yarn) without YARN_ENABLE_SCRIPTS=0 before it."""
    found = []
    for ins, text in instructions(dockerfile):
        if ins != "RUN":
            continue
        body = _strip_run_prefix(text)
        if body.startswith("["):
            try:
                arr = json.loads(body)
            except ValueError:
                arr = None
            if isinstance(arr, list) and all(isinstance(x, str) for x in arr):
                if _js_command_unsafe(arr):
                    found.append(" ".join(arr))
                continue
        cleaned = _strip_shell_comments_and_heredocs(body)
        for command in re.split(r"&&|\|\||[;|]", cleaned):
            words = command.split()
            if _js_command_unsafe(words):
                found.append(command.strip())
    return found


def _job_environment_name(job):
    """Return the GitHub Environment name configured on a workflow job, or None."""
    env = (job or {}).get("environment")
    if isinstance(env, str):
        return env.strip() or None
    if isinstance(env, dict):
        name = env.get("name")
        return name.strip() if isinstance(name, str) and name.strip() else None
    return None


_QUAY_SECRET_REF_RE = re.compile(
    r"""(?:\bsecrets\s*(?:\.\s*quay_[a-z0-9_]+\b|\[\s*['"]quay_[a-z0-9_]+['"]\s*\])|\btojson\s*\(\s*secrets\s*\))""",
    re.IGNORECASE,
)


def _job_references_quay_secrets(obj):
    """Return True when any string value in `obj` references `secrets.QUAY_*`."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            if _QUAY_SECRET_REF_RE.search(cur):
                return True
        elif isinstance(cur, dict):
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return False


def _quay_secret_violations(workflows_dir):
    """Return error strings for any workflow referencing Quay secrets outside `environment: quay-publish`."""
    errors = []
    for path in sorted(workflows_dir.glob("*.y*ml")):
        doc = yaml.safe_load(path.read_text()) or {}
        if _job_references_quay_secrets(doc.get("env")):
            errors.append(f"{path.name}: top-level env references `secrets.QUAY_*` outside `environment: quay-publish`")
        for jname, job in (doc.get("jobs") or {}).items():
            if _job_references_quay_secrets(job) and _job_environment_name(job) != "quay-publish":
                errors.append(
                    f"{path.name}: jobs.{jname} references `secrets.QUAY_*` outside `environment: quay-publish`"
                )
    return errors


def _workflow_if_disabled(entry):
    """Return True when a workflow job or step disables execution via `if: false` or `${{ false }}`."""
    raw = entry.get("if") if isinstance(entry, dict) else None
    if raw is False:
        return True
    if not isinstance(raw, str):
        return False
    cleaned = raw.strip()
    if cleaned.startswith("${{") and cleaned.endswith("}}"):
        cleaned = cleaned[3:-2].strip()
    return cleaned.lower() == "false"


def _smoke_job_runs_script(smoke_job, script):
    """Return True when `smoke_job` is not disabled and runs `./test/<script>` on `${IMAGE}:ci`."""
    if _workflow_if_disabled(smoke_job):
        return False
    for st in (smoke_job or {}).get("steps") or []:
        if not isinstance(st, dict) or _workflow_if_disabled(st):
            continue
        run = st.get("run", "")
        if isinstance(run, str) and re.search(rf'^\s*\./test/{re.escape(script)}\s.*"\$\{{IMAGE\}}:ci"', run, re.M):
            return True
    return False


def _has_pip_audit_loop(code, var_name):
    """True when `code` loops over `${var_name}`, freezes into a non-empty file,
    and runs `pip-audit -r` on that exact freeze file."""
    for loop_m in re.finditer(
        rf"^\s*for\s+spec\s+in\s+\$\{{{re.escape(var_name)}\}}\s*;\s*do\s*\n(.*?)^\s*done\b",
        code,
        re.M | re.S,
    ):
        body = loop_m.group(1)
        freeze_m = re.search(
            r"""docker\s+run\b.*?^\s*>\s*([^\s;&|]+)(?:\s|[;&|]|$)""",
            body,
            re.M | re.S,
        )
        audit_m = re.search(
            r"""^\s*\.github/scripts/osv-retry\s+/tmp/pip-audit-venv/bin/pip-audit\s+-r\s+([^\s;&|]+)(?:\s|[;&|]|$)""",
            body,
            re.M,
        )
        if not (freeze_m and audit_m):
            continue
        freeze_path = freeze_m.group(1).strip("\"'")
        if freeze_path != audit_m.group(1).strip("\"'"):
            continue
        nonempty_re = re.compile(
            rf"""(?:\[\s+-s|test\s+-s)\s+['"]?{re.escape(freeze_path)}['"]?"""
        )
        if nonempty_re.search(body):
            return True
    return False


def static():
    bake = bake_print()
    targets, groups = bake["target"], bake["group"]
    assembled = sorted(set(targets["scidesktop"]["contexts"]) - {"os"})

    # S1: the assembly only assembles.
    copied = []
    for ins, text in instructions(ASSEMBLY):
        if ins not in ASSEMBLY_ALLOWED:
            fail("S1", f"{rel(ASSEMBLY)}: {ins} is not allowed in the assembly; move it into a component: {text[:70]}")
        elif ins == "FROM" and text.split()[1:] != ["os"]:
            fail("S1", f"{rel(ASSEMBLY)}: the assembly must be FROM os, not: {text}")
        elif ins == "COPY":
            m = re.fullmatch(r"COPY --link --from=(\S+) / /", text)
            if not m:
                fail("S1", f"{rel(ASSEMBLY)}: COPY must be `COPY --link --from=<component> / /`: {text}")
            else:
                copied.append(m.group(1))
        elif ins == "ARG" and "=" in text:
            fail("S4", f"{rel(ASSEMBLY)}: ARG with a value; versions and settings live in docker-bake.hcl: {text}")
    # S2: every assembled component is copied exactly once.
    for u in assembled:
        if copied.count(u) != 1:
            fail("S2", f"{rel(ASSEMBLY)}: component {u} is a context of the scidesktop target but copied {copied.count(u)} times")
    for u in set(copied) - set(assembled):
        fail("S2", f"{rel(ASSEMBLY)}: copies {u}, which is not a context of the scidesktop target")

    # S3: every component has a target, a test target in group "test", and the
    # component/test stages.
    test_group = set(groups["test"]["targets"])
    for u in component_names():
        df = COMPONENTS / u / "Dockerfile"
        text = df.read_text()
        for t in (u, f"{u}-test"):
            if t not in targets:
                fail("S3", f"{u}: no bake target {t}")
        if f"{u}-test" not in test_group:
            fail("S3", f"{u}: {u}-test is not in the bake group \"test\"")
        if not re.search(r"^FROM \S+ AS test$", text, re.M):
            fail("S3", f"{u}: Dockerfile has no `test` stage")
        if u != OS_COMPONENT and not re.search(r"^FROM scratch AS component$", text, re.M):
            fail("S3", f"{u}: Dockerfile has no `FROM scratch AS component` stage")
        # S4: no values in component Dockerfiles.
        for ins, line in instructions(df):
            if ins == "ARG" and "=" in line:
                fail("S4", f"{u}: ARG with a value; put it in docker-bake.hcl: {line}")
        # S11: JavaScript installs run no package's install scripts.
        for command in js_installs_with_scripts(df):
            fail("S11", f"{u}: runs install scripts; add --ignore-scripts (npm, pnpm) "
                        f"or YARN_ENABLE_SCRIPTS=0 (yarn, jlpm): {command[:70]}")

    # S11: a committed JavaScript lock has its package.json beside it, so the
    # lock is solved from, and checked against, a manifest in this repository.
    for name in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
        for lock in sorted(COMPONENTS.rglob(name)):
            if "node_modules" not in lock.parts and not (lock.parent / "package.json").is_file():
                fail("S11", f"{rel(lock)}: no package.json beside it; run the component's ./lock")

    # S11: Renovate refreshes every committed JavaScript lock.
    renovate = json.loads((ROOT / "renovate.json").read_text())
    if not renovate.get("npm", {}).get("lockFileMaintenance", {}).get("enabled"):
        fail("S11", "renovate.json: npm lockFileMaintenance is not enabled")
    for name in ("package-lock.json", "pnpm-lock.yaml", "yarn.lock"):
        for lock in sorted(COMPONENTS.rglob(name)):
            if "node_modules" in lock.parts:
                continue
            paths = (str(rel(lock)), str(rel(lock.parent / "package.json")))
            ignored = [p for p in renovate.get("ignorePaths", []) if p in paths]
            if ignored:
                fail("S11", f"renovate.json: ignorePaths leaves {rel(lock)} unrefreshed: {ignored}")

    # S7: the architecture comes from buildx. Nothing asks the machine, and a
    # conda environment has a lock for every architecture.
    arches = target_arch("list")
    for path in sorted(COMPONENTS.rglob("*")):
        if not path.is_file() or path == TARGET_ARCH or path.suffix == ".lock":
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            code = line.split("#", 1)[0]
            if ARCH_PROBE.search(code):
                fail("S7", f"{rel(path)}:{n}: asks the machine for its architecture; "
                           f"use TARGETARCH and components/target-arch: {line.strip()[:70]}")
    for env in sorted(COMPONENTS.glob("*/environment.yml")):
        for arch in arches:
            lock = env.with_name(f"{target_arch('conda', arch)[0]}.lock")
            if not lock.is_file():
                fail("S7", f"{rel(env.parent)}: no {lock.name} for {arch}; run ./lock")

    ci_text = CI.read_text()
    ci_doc = yaml.safe_load(ci_text)
    if not isinstance(ci_doc, dict):
        fail("S6", f"{rel(CI)}: workflow YAML did not parse as a mapping")
        ci_doc = {}
    ci_build_doc = yaml.safe_load(CI_BUILD.read_text()) if CI_BUILD.is_file() else None
    if not isinstance(ci_build_doc, dict):
        fail("S6", f"{rel(CI_BUILD)}: reusable build workflow YAML is missing or did not parse as a mapping")
        ci_build_doc = {}

    jobs = ci_doc.get("jobs") or {}
    build_jobs = ci_build_doc.get("jobs") or {}
    build_job = build_jobs.get("build") or {}
    build_include = ((build_job.get("strategy") or {}).get("matrix") or {}).get("include") or []
    ci = sorted(str(entry["arch"]) for entry in build_include if isinstance(entry, dict) and "arch" in entry)
    if ci != sorted(arches):
        fail("S7", f"{rel(CI_BUILD)}: the build matrix has {', '.join(ci) or 'no architectures'}, "
                   f"components/target-arch lists {', '.join(arches)}")

    # Every image job, including each split smoke part, uses the build's
    # runner selection for that architecture and its fork isolation rule.
    # Smoke jobs differ only in the label of their smaller Fusion slots.
    runners = {row["arch"]: row.get("runner") for row in build_include if isinstance(row, dict) and "arch" in row}
    for name in ("components", "scan", "smoke"):
        job = build_jobs.get(name) or {}
        matrix = (job.get("strategy") or {}).get("matrix") or {}
        rows = matrix.get("include") or []
        expected = {arch: str(runner).replace("'ibm-arm-scidesktop'", "'ibm-arm-sci-smoke'") if name == "smoke" else runner
                    for arch, runner in runners.items()}
        defaults = {row.get("arch"): row.get("runner") for row in rows if "image" not in row}
        if (job.get("runs-on") != build_job.get("runs-on") or defaults != expected or
                any(row.get("runner") != expected.get(row.get("arch")) for row in rows)):
            fail("S7", f"{rel(CI_BUILD)}: jobs.{name} must select the same runners as jobs.build on every architecture, with the smoke label for smoke jobs")
        # A step shared through a YAML anchor would silently skip on the other pool.
        other = "ibm-arm-scidesktop" if name == "smoke" else "ibm-arm-sci-smoke"
        for step in job.get("steps") or []:
            if other in f"{step.get('if')} {step.get('run')}":
                fail("S7", f"{rel(CI_BUILD)}: jobs.{name} step {step.get('name')!r} names {other}, which never runs this job")

    # A job names a GitHub-hosted runner, or its runner choice sends forks to
    # one. The comparison above cannot see a mistake that the build and the
    # smoke expression share. Any other form is refused, not interpreted.
    allowed = re.compile(
        r"ubuntu-[\w.-]+|\$\{\{ [^|(){}$]+ && "
        r"\(github\.event_name != 'pull_request' \|\| github\.event\.pull_request\.head\.repo\.full_name == github\.repository\) && "
        r"'[\w-]+' \|\| 'ubuntu-[\w.-]+' \}\}")
    for path in sorted(CI.parent.glob("*.y*ml")):
        for name, job in ((yaml.safe_load(path.read_text()) or {}).get("jobs") or {}).items():
            if "uses" in job:
                if not str(job["uses"]).startswith("./"):
                    fail("S7", f"{rel(path)}: jobs.{name} calls a workflow outside this repository, whose runners nothing here checks")
                continue
            choices = [job.get("runs-on")]
            if choices == ["${{ matrix.runner }}"]:
                strategy = job.get("strategy")
                matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
                rows = matrix.get("include") if isinstance(matrix, dict) and "runner" not in matrix else None
                # A row without a plain runner key could still get one at run time.
                choices = [row.get("runner") if isinstance(row, dict) and "${{" not in "".join(map(str, row)) else row
                           for row in rows] if isinstance(rows, list) and rows else [matrix]
            for choice in choices:
                if not isinstance(choice, str) or not allowed.fullmatch(" ".join(choice.split())):
                    fail("S7", f"{rel(path)}: jobs.{name} must use a GitHub-hosted runner, or the build's fork rule, not {str(choice)[:80]!r}")

    # PR build job must hold read-only package permissions and never write cache or candidates.
    pr_job = jobs.get("build-pr") or {}
    pr_perms = pr_job.get("permissions") or {}
    pr_with = pr_job.get("with") or {}
    if pr_perms.get("packages") != "read":
        fail("S6", f"{rel(CI)}: jobs.build-pr must request `packages: read` (got {pr_perms.get('packages')!r})")
    if pr_with.get("write-cache") is not False or pr_with.get("push-candidates") is not False:
        fail("S6", f"{rel(CI)}: jobs.build-pr must pass `write-cache: false` and `push-candidates: false`")

    # Quay.io mirroring credentials must be scoped to the main-only quay-publish environment.
    mirror_job = jobs.get("mirror-quay") or {}
    if _job_environment_name(mirror_job) != "quay-publish":
        fail("S6", f"{rel(CI)}: jobs.mirror-quay must target `environment: quay-publish` "
                   f"(got {mirror_job.get('environment')!r})")
    for violation in _quay_secret_violations(CI.parent):
        fail("S6", f".github/workflows/{violation}")

    # Reusable workflow jobs must follow least-privilege token scoping:
    # `build` and `components` omit permissions so they inherit the caller
    # ceiling (read on PR, write on main, for the cache tags), while the other
    # jobs narrow their own scope.
    components_job = build_jobs.get("components") or {}
    for jname, job in (("build", build_job), ("components", components_job)):
        if "permissions" in job:
            fail("S6", f"{rel(CI_BUILD)}: jobs.{jname} must omit `permissions` so caller controls PR vs main package scope")
    expected_job_perms = {
        "scan": {"contents": "read"},
        "smoke": {"contents": "read"},
    }
    for jname, expected_perms in expected_job_perms.items():
        actual_perms = (build_jobs.get(jname) or {}).get("permissions")
        if actual_perms != expected_perms:
            fail("S6", f"{rel(CI_BUILD)}: jobs.{jname}.permissions must be {expected_perms!r} (got {actual_perms!r})")

    # Scan and smoke wait only for the images: the component tests and the
    # layers contract are a job of their own, beside the build on every run.
    for what, command in (("the component tests", r"(run_bake|ci-bake)\s.*\stest\s*$"),
                          ("the layers contract", r"contract\.py layers\s*$")):
        def runs(job):
            return any(re.search(command, str(step.get("run", "")), re.M) for step in job.get("steps") or [])
        if runs(build_job):
            fail("S6", f"{rel(CI_BUILD)}: jobs.build runs {what}; they belong in jobs.components")
        if not runs(components_job):
            fail("S6", f"{rel(CI_BUILD)}: jobs.components does not run {what}")
    for key in ("if", "needs"):
        if key in components_job:
            fail("S6", f"{rel(CI_BUILD)}: jobs.components must run beside the build on every run (no `{key}`)")

    # Every external base/toolchain container image in docker-bake.hcl must carry an immutable @sha256: digest.
    bake_raw = BAKE.read_text()
    for var_name in (
        "UBUNTU",
        "BUILDKIT_DOCKERFILE_VERSION",
        "APPTAINER_GO_VERSION",
        "SCIGET_GO_VERSION",
        "NODE_VERSION",
    ):
        m = re.search(rf'^variable\s+"{var_name}"\s*\{{\s*default\s*=\s*"([^"]+)"\s*\}}', bake_raw, re.M)
        if not m or not re.search(r"@sha256:[0-9a-f]{64}$", m.group(1)):
            fail("S5", f"docker-bake.hcl: variable {var_name} must pin an immutable @sha256:<64-hex> digest")

    # Validate the narrow Apptainer seccomp and AppArmor profiles shipped under deploy/.
    seccomp_path = ROOT / "deploy" / "seccomp-apptainer.json"
    if not seccomp_path.is_file():
        fail("S6", f"{rel(seccomp_path)}: missing Apptainer seccomp profile")
    else:
        try:
            seccomp_doc = json.loads(seccomp_path.read_text())
        except ValueError as err:
            fail("S6", f"{rel(seccomp_path)}: invalid JSON: {err}")
        else:
            if seccomp_doc.get("defaultAction") != "SCMP_ACT_ERRNO":
                fail("S6", f"{rel(seccomp_path)}: defaultAction must be SCMP_ACT_ERRNO")
            sub_arches = {
                sub
                for entry in seccomp_doc.get("archMap") or []
                for sub in entry.get("subArchitectures") or []
            }
            if "SCMP_ARCH_X32" in sub_arches:
                fail("S6", f"{rel(seccomp_path)}: SCMP_ARCH_X32 compat ABI must not be enabled")
            rules = [r for r in seccomp_doc.get("syscalls") or [] if r.get("action") == "SCMP_ACT_ALLOW"]
            allowed = {name for rule in rules for name in rule.get("names") or []}
            for req in ("unshare", "clone", "clone3", "setns", "mount", "umount2", "pivot_root"):
                if req not in allowed:
                    fail("S6", f"{rel(seccomp_path)}: missing required Apptainer syscall {req!r}")
            for blocked in (
                "io_uring_setup", "io_uring_enter", "io_uring_register",
                "bpf", "userfaultfd", "kexec_load", "kexec_file_load",
                "open_by_handle_at", "name_to_handle_at", "perf_event_open",
                "ptrace", "keyctl", "add_key", "request_key",
                "init_module", "finit_module", "delete_module",
                "reboot", "swapon", "swapoff",
                "modify_ldt", "adjtimex", "clock_adjtime", "clock_adjtime64",
                "fanotify_init", "fanotify_mark", "remap_file_pages",
                "memfd_secret", "pidfd_getfd", "setdomainname", "socketcall",
            ):
                if blocked in allowed:
                    fail("S6", f"{rel(seccomp_path)}: high-risk syscall {blocked!r} must remain blocked")
            socket_rules = [r for r in rules if "socket" in (r.get("names") or [])]
            if not socket_rules or any(not r.get("args") for r in socket_rules):
                fail("S6", f"{rel(seccomp_path)}: socket must be argument-filtered (not unconditionally allowed)")
            for rule in socket_rules:
                args_by_idx = {a.get("index"): a for a in rule.get("args") or []}
                fam = (args_by_idx.get(0) or {}).get("value")
                if fam not in (1, 2, 10, 16):
                    fail("S6", f"{rel(seccomp_path)}: unexpected allowed socket family {fam!r}")
                if fam in (2, 10):
                    arg1 = args_by_idx.get(1) or {}
                    if arg1.get("op") != "SCMP_CMP_MASKED_EQ" or arg1.get("value") != 15 or arg1.get("valueTwo") not in (1, 2):
                        fail("S6", f"{rel(seccomp_path)}: AF_INET/AF_INET6 must restrict type to SOCK_STREAM (1) or SOCK_DGRAM (2) via SCMP_CMP_MASKED_EQ")
                if fam == 16 and (args_by_idx.get(2) or {}).get("value") not in (0, 4, 15):
                    fail("S6", f"{rel(seccomp_path)}: AF_NETLINK must allow only NETLINK_ROUTE (0), SOCK_DIAG (4), or KOBJECT_UEVENT (15)")
            socketpair_rules = [r for r in rules if "socketpair" in (r.get("names") or [])]
            if not socketpair_rules or any(r.get("args") != [{"index": 0, "value": 1, "op": "SCMP_CMP_EQ"}] for r in socketpair_rules):
                fail("S6", f"{rel(seccomp_path)}: socketpair must be restricted to AF_UNIX (1)")
            ioctl_rules = [r for r in rules if "ioctl" in (r.get("names") or [])]
            expected_ioctl_args = {
                (1 << bit, (~0x5412) & (1 << bit))
                for bit in range(32)
            }
            actual_ioctl_args = set()
            for rule in ioctl_rules:
                rargs = rule.get("args") or []
                if len(rargs) != 1 or rargs[0].get("index") != 1 or rargs[0].get("op") != "SCMP_CMP_MASKED_EQ":
                    fail("S6", f"{rel(seccomp_path)}: ioctl must use per-bit SCMP_CMP_MASKED_EQ rules blocking low-32-bit TIOCSTI (0x5412)")
                    break
                actual_ioctl_args.add((rargs[0].get("value"), rargs[0].get("valueTwo")))
            else:
                if actual_ioctl_args != expected_ioctl_args:
                    fail("S6", f"{rel(seccomp_path)}: ioctl rules must cover all 32 low bits to block TIOCSTI (0x5412)")
            default_errno = seccomp_doc.get("defaultErrnoRet", 1)
            socketcall_denies = [
                r for r in seccomp_doc.get("syscalls") or []
                if "socketcall" in (r.get("names") or [])
                and r.get("action") == "SCMP_ACT_ERRNO"
                and r.get("errnoRet") not in (None, default_errno)
            ]
            if not socketcall_denies:
                fail("S6", f"{rel(seccomp_path)}: must explicitly deny socketcall with SCMP_ACT_ERRNO and errnoRet != defaultErrnoRet")

    apparmor_path = ROOT / "deploy" / "apparmor-scidesktop"
    if not apparmor_path.is_file():
        fail("S6", f"{rel(apparmor_path)}: missing Apptainer AppArmor profile")
    else:
        aa_lines = [
            line.split("#", 1)[0].strip()
            for line in apparmor_path.read_text().splitlines()
            if line.split("#", 1)[0].strip()
        ]
        for forbidden in ("network,", "capability,", "mount,"):
            if forbidden in aa_lines:
                fail("S6", f"{rel(apparmor_path)}: overly broad rule {forbidden!r} must remain narrowed")
        for required in (
            "userns,",
            "pivot_root,",
            "signal (receive) peer=runc,",
            "signal (receive) peer=crun,",
            "deny @{PROC}/sys/** w,",
            "deny /sys/** wklx,",
        ):
            if required not in aa_lines:
                fail("S6", f"{rel(apparmor_path)}: missing required rule {required!r}")

    strip_shell_comments_and_heredocs = _strip_shell_comments_and_heredocs

    publish_raw = (ci_doc.get("env") or {}).get("PUBLISH")
    build_publish_raw = (ci_build_doc.get("env") or {}).get("PUBLISH")
    if not isinstance(publish_raw, str) or not publish_raw.split():
        fail("S6", f"{rel(CI)}: env.PUBLISH is missing or empty")
    else:
        pub_imgs = publish_raw.split()
        if len(pub_imgs) != len(set(pub_imgs)):
            fail("S6", f"{rel(CI)}: env.PUBLISH contains duplicate entries ({', '.join(pub_imgs)})")
        if not isinstance(build_publish_raw, str) or build_publish_raw.split() != pub_imgs:
            fail("S6", f"{rel(CI_BUILD)}: env.PUBLISH ({build_publish_raw!r}) does not match {rel(CI)} ({publish_raw!r})")

        # An alias is a former name of a published image: not a folder in images/.
        alias_pairs = [p.partition("=")[::2] for p in str((ci_doc.get("env") or {}).get("PUBLISH_ALIASES") or "").split()]
        aliases = dict(alias_pairs)
        if len(aliases) != len(alias_pairs):
            fail("S6", f"{rel(CI)}: PUBLISH_ALIASES names an alias twice")
        for old, image in aliases.items():
            if not old or image not in pub_imgs or old in pub_imgs or (ROOT / "images" / old).exists():
                fail("S6", f"{rel(CI)}: PUBLISH_ALIASES entry {old}={image} must map a name no image has to an image in PUBLISH")

        # Attestations cover a digest, which an alias shares; Quay mirrors each name.
        for job_name, expected in (("attest", pub_imgs), ("mirror-quay", pub_imgs + list(aliases))):
            mat_imgs = (((jobs.get(job_name) or {}).get("strategy") or {}).get("matrix") or {}).get("image")
            if not isinstance(mat_imgs, list) or not mat_imgs:
                fail("S6", f"{rel(CI)}: jobs.{job_name}.strategy.matrix.image is missing or empty")
            elif sorted(expected) != sorted(str(x) for x in mat_imgs):
                fail("S6", f"{rel(CI)}: {job_name} matrix must list {', '.join(expected)} ({', '.join(map(str, mat_imgs))})")

        # One smoke job (image smoke and browser smoke) per folder in images/.
        smoke_imgs = (((build_jobs.get("smoke") or {}).get("strategy") or {}).get("matrix") or {}).get("image")
        image_dirs = sorted(p.parent.name for p in (ROOT / "images").glob("*/Dockerfile"))
        if not isinstance(smoke_imgs, list) or sorted(map(str, smoke_imgs)) != image_dirs:
            fail("S6", f"{rel(CI_BUILD)}: jobs.smoke.strategy.matrix.image ({smoke_imgs}) does not match the folders in images/ ({', '.join(image_dirs)})")
        # An image excluded from the smoke matrix runs as two parts on each
        # architecture (SMOKE_PART in test/image-smoke.sh), so no check is left out.
        smoke_matrix = ((build_jobs.get("smoke") or {}).get("strategy") or {}).get("matrix") or {}
        split = {str(e.get("image")) for e in smoke_matrix.get("exclude") or [] if isinstance(e, dict)}
        parts = {(str(e.get("image")), str(e.get("arch")), str(e.get("part")))
                 for e in smoke_matrix.get("include") or [] if isinstance(e, dict) and "part" in e}
        expected_parts = {(img, str(arch), part) for img in split for arch in smoke_matrix.get("arch") or []
                          for part in ("ai-ready", "common")}
        if smoke_matrix.get("part") != ["all"] or parts != expected_parts:
            fail("S6", f"{rel(CI_BUILD)}: jobs.smoke must have part [all], and parts ai-ready and common on every "
                       f"architecture for each excluded image (have {sorted(parts)}, expected {sorted(expected_parts)})")
        # The build job uploads each image's own blobs, and the blobs they
        # share, as separate artifacts for the smoke jobs.
        uploads = sorted(str((st.get("with") or {}).get("name")) for st in build_job.get("steps") or []
                         if isinstance(st, dict) and str(st.get("uses", "")).startswith("actions/upload-artifact@"))
        expected_uploads = sorted(f"images-${{{{ matrix.arch }}}}-{name}" for name in ["common", *image_dirs])
        if uploads != expected_uploads:
            fail("S6", f"{rel(CI_BUILD)}: jobs.build uploads {uploads}, expected one artifact per folder in images/ plus common: {expected_uploads}")
        smoke_job = build_jobs.get("smoke") or {}
        for script in ("image-smoke.sh", "browser-smoke.sh"):
            if not _smoke_job_runs_script(smoke_job, script):
                fail("S6", f"{rel(CI_BUILD)}: jobs.smoke must run ./test/{script} on \"${{IMAGE}}:ci\"")

        # Installed Python pip-audit step: must declare env.PIP_AUDIT_SPECS covering
        # every published image's domain *-env interpreter and shipped -m venv,
        # and env.PIP_AUDIT_TARGETS covering every shipped `pip install --target`
        # folder, and loop both into non-empty freeze + pip-audit.
        audit_step = None
        for step in (build_jobs.get("scan") or {}).get("steps") or []:
            if not (isinstance(step, dict) and isinstance(step.get("run"), str)):
                continue
            specs_val = (step.get("env") or {}).get("PIP_AUDIT_SPECS")
            if not isinstance(specs_val, str):
                continue
            code = strip_shell_comments_and_heredocs(step["run"])
            if _has_pip_audit_loop(code, "PIP_AUDIT_SPECS"):
                audit_step = (step, specs_val.split(), code)
                break
        if audit_step is None:
            fail("S6", f"{rel(CI_BUILD)}: jobs.scan must have a step with env.PIP_AUDIT_SPECS looped into non-empty freeze + `.github/scripts/osv-retry /tmp/pip-audit-venv/bin/pip-audit`")
        else:
            step, specs, code = audit_step
            audited = set(specs)
            # `pip install --target` folders have no interpreter of their own;
            # the same step freezes each from its image and audits that list.
            audited_targets = set(str((step.get("env") or {}).get("PIP_AUDIT_TARGETS") or "").split())
            if not _has_pip_audit_loop(code, "PIP_AUDIT_TARGETS"):
                fail("S6", f"{rel(CI_BUILD)}: {step.get('name')!r} must loop env.PIP_AUDIT_TARGETS into non-empty freeze + `.github/scripts/osv-retry /tmp/pip-audit-venv/bin/pip-audit`")
            for base_py in ("/opt/conda/bin/python", "/opt/selkies/bin/python"):
                expected_spec = f"{BASE_IMAGE}:ci:{base_py}"
                if expected_spec not in audited:
                    fail("S6", f"{rel(CI_BUILD)}: env.PIP_AUDIT_SPECS in {step.get('name')!r} omits base interpreter {expected_spec}")
            for img in pub_imgs:
                if img not in targets:
                    continue
                for comp in sorted(added_components(targets, img)):
                    if comp.endswith("-env") and comp != "jupyter-env":
                        expected_spec = f"{img}:ci:/opt/{comp}/bin/python"
                        if expected_spec not in audited:
                            fail("S6", f"{rel(CI_BUILD)}: published image {img} holds {comp}, but env.PIP_AUDIT_SPECS in {step.get('name')!r} omits {expected_spec}")
                    df_path = COMPONENTS / comp / "Dockerfile"
                    if df_path.is_file():
                        venvs, unresolved_venvs = _shipped_venvs_checked(df_path)
                        for raw in unresolved_venvs:
                            fail("S6", f"{rel(df_path)}: cannot resolve `-m venv` destination {raw!r} to a literal path; assign an absolute path in the same RUN")
                        for venv_path in venvs:
                            expected_spec = f"{img}:ci:{venv_path}/bin/python"
                            if expected_spec not in audited:
                                fail("S6", f"{rel(CI_BUILD)}: published image {img} adds {comp} (venv {venv_path}), but env.PIP_AUDIT_SPECS in {step.get('name')!r} omits {expected_spec}")
                        pip_targets, unresolved_targets = _shipped_pip_targets_checked(df_path)
                        for raw in unresolved_targets:
                            fail("S6", f"{rel(df_path)}: cannot resolve `pip install --target` destination {raw!r} to a literal path; assign an absolute path in the same RUN")
                        for target_path in pip_targets:
                            expected_spec = f"{img}:ci:{target_path}"
                            if expected_spec not in audited_targets:
                                fail("S6", f"{rel(CI_BUILD)}: published image {img} adds {comp} (pip --target {target_path}), but env.PIP_AUDIT_TARGETS in {step.get('name')!r} omits {expected_spec}")

    # S6: every folder in images/ is a bake target of the same name in group
    # "default", built from that folder. The stage a domain image builds is
    # FROM <base>-base, a bake context naming another image in images/: a
    # registry image would bypass the base built alongside it, and the base's
    # own name would resolve to whatever image of that tag is stored locally.
    images = image_names()
    for name in images:
        t = targets.get(name)
        if t is None:
            fail("S6", f"images/{name}: no bake target {name}")
            continue
        if name not in groups["default"]["targets"]:
            fail("S6", f"{name}: not in the bake group \"default\"")
        if (ROOT / t.get("context", ".")).resolve() != (IMAGES / name).resolve():
            fail("S6", f"{name}: the bake target's context is {t.get('context')}, not images/{name}")
            continue
        if name == BASE_IMAGE:
            continue
        df = IMAGES / name / t.get("dockerfile", "Dockerfile")
        if not df.is_file():
            fail("S6", f"{name}: no Dockerfile at {rel(df)}")
            continue
        # (stage name, FROM image, instructions) per stage; follow the built
        # stage back through earlier stages to the image it starts from.
        stages = []
        for ins, text in instructions(df):
            if ins == "FROM":
                words = [w for w in text.split()[1:] if not w.startswith("--")]
                stages.append((words[2].lower() if len(words) > 2 and words[1].lower() == "as" else None, words[0], []))
            elif stages:
                stages[-1][2].append((ins, text))
        stage_names = [s for s, _, _ in stages]
        i = len(stages) - 1
        if t.get("target"):
            i = stage_names.index(t["target"].lower()) if t["target"].lower() in stage_names else -1
        if i < 0:
            fail("S6", f"{name}: {rel(df)} has no stage {t.get('target')}")
            continue
        built_stages = [i]
        base = stages[i][1]
        while base.lower() in stage_names[:i]:
            i = stage_names.index(base.lower())
            built_stages.append(i)
            base = stages[i][1]
        parent = base[:-len("-base")] if base.endswith("-base") else None
        if parent not in images or parent == name:
            fail("S6", f"{rel(df)}: the image must be FROM <image>-base for another image in images/, not {base}")
        elif t.get("contexts", {}).get(base) != f"target:{parent}":
            fail("S6", f"{name}: FROM {base} needs `contexts = {{ {base} = \"target:{parent}\" }}` in its bake target")
        # A domain image adds a component the way the assembly does: whole,
        # as a linked layer, built in the same bake run. Every component
        # context the bake target declares must be copied into the built stage
        # exactly once, so S9 and `added` match what the image actually holds.
        all_components = set(component_names()) - {OS_COMPONENT}
        copied_in_built = []
        for stage_idx, (_, _, stage_ins) in enumerate(stages):
            for ins, text in stage_ins:
                m = re.match(r"COPY\b.*--from=(\S+)", text) if ins == "COPY" else None
                if not m or m.group(1) not in all_components:
                    continue
                u = m.group(1)
                if text != f"COPY --link --from={u} / /":
                    fail("S6", f"{rel(df)}: a component is copied whole, as `COPY --link --from={u} / /`: {text}")
                if t.get("contexts", {}).get(u) != f"target:{u}":
                    fail("S6", f"{name}: copying {u} needs `{u} = \"target:{u}\"` in its bake target's contexts")
                if parent in images and u in image_components(targets, parent):
                    fail("S6", f"{rel(df)}: copies {u}, which {parent} already holds; remove the COPY and the context")
                if stage_idx in built_stages:
                    copied_in_built.append(u)
        declared_contexts = sorted(
            ctx for ctx, src in t.get("contexts", {}).items()
            if ctx in all_components and src == f"target:{ctx}"
        )
        for u in declared_contexts:
            if copied_in_built.count(u) != 1:
                fail("S6", f"{rel(df)}: component {u} is a context of the {name} target but copied "
                           f"{copied_in_built.count(u)} times in the built stage")
        # S8: a component brings its own Jupyter registration.
        for ins, text in instructions(df):
            if ins == "ENV" and JUPYTER_ENV.search(text):
                fail("S8", f"{rel(df)}: sets a Jupyter path; a component registers itself through "
                           f"/{JUPYTER_PARTS}/<component>.py and /usr/local/share/jupyter: {text[:70]}")

    # S8: one way to add to the notebook server's configuration. A component
    # ships /etc/scidesktop/jupyter_server_config.d/<component>.py, which adds
    # to shared settings and never assigns them; only the loader is a Jupyter
    # config file of its own.
    for path in sorted(COMPONENTS.glob("*/rootfs/**/*")):
        if not path.is_file():
            continue
        u, inside = path.relative_to(COMPONENTS).parts[0], path.relative_to(COMPONENTS).as_posix()
        if path.parent.as_posix().endswith(JUPYTER_PARTS):
            if path.name != f"{u}.py":
                fail("S8", f"{rel(path)}: a component's part of the Jupyter configuration is named {u}.py")
            text = path.read_text()
            for n, line in enumerate(text.splitlines(), 1):
                if re.match(r"\s*c\.ServerProxy\.servers\s*=[^=]", line):
                    fail("S8", f"{rel(path)}:{n}: assigns c.ServerProxy.servers, dropping other components' "
                               f"entries; use c.ServerProxy.servers.update(...)")
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError as exc:
                fail("S8", f"{rel(path)}:{exc.lineno}: syntax error: {exc.msg}")
            else:
                for node in ast.walk(tree):
                    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                        continue
                    if node.func.attr not in {"append", "extend", "insert", "prepend"}:
                        continue
                    target = node.func.value
                    # Match c.ServerApp.<trait>.<op>(...), c.ServerApp["<trait>"].<op>(...),
                    # c["ServerApp"].<trait>.<op>(...), c["ServerApp"]["<trait>"].<op>(...).
                    if isinstance(target, ast.Attribute):
                        section = target.value
                    elif isinstance(target, ast.Subscript):
                        section = target.value
                    else:
                        continue
                    is_server_app = (
                        (isinstance(section, ast.Attribute) and section.attr == "ServerApp"
                         and isinstance(section.value, ast.Name) and section.value.id == "c")
                        or (isinstance(section, ast.Subscript)
                            and isinstance(section.value, ast.Name) and section.value.id == "c"
                            and isinstance(section.slice, ast.Constant) and section.slice.value == "ServerApp")
                    )
                    if is_server_app:
                        fail("S8", f"{rel(path)}:{node.lineno}: mutates a ServerApp list trait via "
                                   f"LazyConfigValue (.{node.func.attr}()), which doubles exponentially "
                                   f"once jupyter_lsp duplicates ServerApp in its MRO; avoid lazy list "
                                   f"mutations on ServerApp (for handlers, use "
                                   f"c.ServerApp.jpserver_extensions.update(...))")
        elif path.name == "jupyter_server_config.py" and inside != JUPYTER_LOADER:
            fail("S8", f"{rel(path)}: a Jupyter config file of its own; move it to "
                       f"rootfs/{JUPYTER_PARTS}/{u}.py")

    # S9: a component that needs another at runtime says so in
    # components/<component>/needs (one name per line, `a | b` when either
    # will do), and every image that
    # holds it holds what it needs, so moving a component between images
    # cannot leave it without, say, the Node.js it runs on.
    names = set(component_names()) - {OS_COMPONENT}
    needs = {}
    for f in sorted(COMPONENTS.glob("*/needs")):
        u = f.parent.name
        needs[u] = [w for w in (line.split("#", 1)[0].strip() for line in f.read_text().splitlines()) if w]
        for n in (name for line in needs[u] for name in re.split(r"\s*\|\s*", line)):
            if n not in names:
                fail("S9", f"{rel(f)}: needs {n}, which is not a component")
    for image in image_names():
        held = image_components(targets, image)
        for u in sorted(held & needs.keys()):
            for n in needs[u]:
                either = set(re.split(r"\s*\|\s*", n))
                if either <= names and not either & held:
                    fail("S9", f"{image}: holds {u}, which needs {n} (components/{u}/needs), but not {n}")

    # S10: a component's end-to-end checks are pytest tests in
    # components/<component>/tests/. The shell suites left in test/ check a
    # whole image.
    for path in sorted((ROOT / "test").glob("*-smoke.sh")):
        if path.name not in ("image-smoke.sh", "browser-smoke.sh"):
            fail("S10", f"{rel(path)}: a component's checks go in components/<component>/tests/, as pytest tests")

    # S5: every bake variable is one line, and tracked by Renovate unless
    # listed in NOT_RENOVATED.
    lines = BAKE.read_text().splitlines()
    for i, line in enumerate(lines):
        m = re.match(r'variable "(\w+)"', line)
        if not m:
            continue
        name = m.group(1)
        if not re.fullmatch(r'variable "\w+" \{ default = "[^"]*" \}', line):
            fail("S5", f"docker-bake.hcl:{i+1}: {name} must be one line: variable \"{name}\" {{ default = \"...\" }}")
        renovated = i > 0 and lines[i - 1].startswith("# renovate: ")
        checksum = re.fullmatch(r"(\w+_SHA256)(?:_([A-Z0-9]+))?", name)
        if not renovated and name not in NOT_RENOVATED and not checksum:
            fail("S5", f"docker-bake.hcl:{i+1}: {name} has no `# renovate:` comment above it")
        # A checksum that differs per architecture has a variable for each one.
        if checksum and checksum.group(2):
            for arch in arches:
                if f'variable "{checksum.group(1)}_{arch.upper()}" ' not in BAKE.read_text():
                    fail("S5", f"docker-bake.hcl:{i+1}: {name} has no {checksum.group(1)}_{arch.upper()} beside it")
            if checksum.group(2).lower() not in arches:
                fail("S5", f"docker-bake.hcl:{i+1}: {name} is for an architecture components/target-arch does not list")

    # S5: cross-component version coupling checks for jupyterlab-myst.
    bake_vars = {}
    for line in lines:
        vm = re.fullmatch(r'variable "(\w+)" \{ default = "([^"]*)" \}', line)
        if vm:
            bake_vars[vm.group(1)] = vm.group(2)
    env_yml = COMPONENTS / "jupyter-env" / "environment.yml"
    if env_yml.is_file() and "JUPYTERLAB_RISE_VERSION" in bake_vars:
        rise_m = re.search(r"^\s*-\s+jupyterlab_rise==([^\s#]+)", env_yml.read_text(), re.M)
        if not rise_m:
            fail("S5", f"{rel(env_yml)}: missing exact jupyterlab_rise==... pin matching JUPYTERLAB_RISE_VERSION")
        elif rise_m.group(1) != bake_vars["JUPYTERLAB_RISE_VERSION"]:
            fail("S5", f"docker-bake.hcl JUPYTERLAB_RISE_VERSION ({bake_vars['JUPYTERLAB_RISE_VERSION']}) "
                       f"must equal jupyterlab_rise ({rise_m.group(1)}) in {rel(env_yml)}")
    myst_pkg = COMPONENTS / "jupyterlab-myst" / "package.json"
    myst_lock = COMPONENTS / "jupyterlab-myst" / "pnpm-lock.yaml"
    if myst_pkg.is_file() and myst_lock.is_file():
        pkg_data = json.loads(myst_pkg.read_text())
        if pkg_data.get("version") != bake_vars.get("JUPYTERLAB_MYST_VERSION"):
            fail("S5", f"{rel(myst_pkg)}: version ({pkg_data.get('version')}) != JUPYTERLAB_MYST_VERSION "
                       f"({bake_vars.get('JUPYTERLAB_MYST_VERSION')}); run components/jupyterlab-myst/lock")
        ydoc_dep = (pkg_data.get("dependencies") or {}).get("@jupyter/ydoc")
        if ydoc_dep != bake_vars.get("MYST_YDOC_VERSION"):
            fail("S5", f"{rel(myst_pkg)}: dependencies['@jupyter/ydoc'] ({ydoc_dep}) != MYST_YDOC_VERSION "
                       f"({bake_vars.get('MYST_YDOC_VERSION')}); run components/jupyterlab-myst/lock")
    elif (COMPONENTS / "jupyterlab-myst" / "Dockerfile").is_file():
        fail("S5", "components/jupyterlab-myst: missing committed package.json or pnpm-lock.yaml; run ./lock")


_ACTIVE_PROCS = set()
_ACTIVE_PROCS_LOCK = threading.Lock()


def _terminate_active_procs():
    with _ACTIVE_PROCS_LOCK:
        procs = list(_ACTIVE_PROCS)
    for proc in procs:
        try:
            proc.terminate()
        except OSError:
            pass
    for proc in procs:
        try:
            proc.wait(timeout=3)
        except (subprocess.TimeoutExpired, OSError):
            try:
                proc.kill()
            except OSError:
                pass


# More `docker buildx bake` arguments for `layers()`, whitespace-separated: CI
# passes the GHCR cache-from lines of .github/scripts/bake-args.
BAKE_ARGS = os.environ.get("CONTRACT_BAKE_ARGS", "").split()


def _bake_allow_args():
    """Only grant parent-directory read access when a local SCIGET_SRC points outside ROOT."""
    sciget_src = os.environ.get("SCIGET_SRC", "")
    if sciget_src and "://" not in sciget_src:
        try:
            resolved = (ROOT / sciget_src).resolve()
            if not resolved.is_relative_to(ROOT.resolve()):
                return ["--allow=fs.read=.."]
        except OSError:
            return ["--allow=fs.read=.."]
    return []


def component_tar(target):
    """Stream a target's filesystem and return {path: (type, mode, uid, gid)}."""
    allow_args = _bake_allow_args()
    # Retry once on BuildKit's transient graph-state race when concurrent bakes
    # solve shared component vertices (os-ubuntu, micromamba).
    for attempt in (1, 2):
        # stderr goes to a file: a pipe left unread while the tar streams can
        # fill and deadlock both processes.
        with tempfile.TemporaryFile() as errlog:
            proc = subprocess.Popen(
                ["docker", "buildx", "bake", *allow_args, "--progress=quiet", *BAKE_ARGS, target,
                 "--set", f"{target}.output=type=tar,dest=-"],
                cwd=ROOT, stdout=subprocess.PIPE, stderr=errlog)
            with _ACTIVE_PROCS_LOCK:
                _ACTIVE_PROCS.add(proc)
            entries, manifests = {}, {}
            tar_err = None
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                    for m in tar:
                        path = "/" + m.name.lstrip("./").rstrip("/")
                        if path == "/":
                            continue
                        kind = "dir" if m.isdir() else "link" if m.issym() else "file"
                        entries[path] = (kind, m.mode & 0o7777, m.uid, m.gid)
                        if path.startswith("/opt/scidesktop/manifest.d/") and m.isfile():
                            extracted = tar.extractfile(m)
                            if extracted is not None:
                                manifests[path] = extracted.read()
                # Drain any trailing tar trailer bytes so buildx does not get EPIPE.
                if proc.stdout is not None:
                    with open(os.devnull, "wb") as devnull:
                        shutil.copyfileobj(proc.stdout, devnull)
            except Exception as exc:
                tar_err = exc
            finally:
                if proc.stdout is not None:
                    proc.stdout.close()
                # Give buildx a short window to flush stderr (e.g. graph-state
                # diagnostics) before forcing termination on tar errors.
                try:
                    rc = proc.wait(timeout=5 if tar_err is not None else None)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    rc = proc.wait()
                with _ACTIVE_PROCS_LOCK:
                    _ACTIVE_PROCS.discard(proc)
            errlog.seek(0)
            err = errlog.read().decode(errors="replace")
            if rc == 0 and tar_err is None:
                return entries, manifests
            if attempt == 1 and "inconsistent graph state" in err:
                continue
            detail = f"{tar_err}\n{err}" if tar_err is not None else err
            raise RuntimeError(f"building {target} failed:\n{detail}")


def _layer_workers():
    """Parallelism for `layers()`, overridable via CONTRACT_LAYERS_WORKERS."""
    raw = os.environ.get("CONTRACT_LAYERS_WORKERS")
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    # Conservative default: 2 on 4-vCPU runners, 4 on 8-vCPU runners.
    return min(4, max(2, (os.cpu_count() or 2) // 2))


def layers():
    targets = bake_print()["target"]
    assembled = copied_components(targets)
    # Two components meet when some image holds both. Components no image
    # combines may be alternatives for one file, as the sciget catalogs are.
    together = [image_components(targets, image) for image in image_names()]
    ordered_targets = [OS_COMPONENT, *assembled]
    workers = _layer_workers()

    # Bounded sliding window: caps both active bake subprocesses and completed
    # path dictionaries waiting in memory while consuming results in strict
    # deterministic order (L1/L3 messages depend on submission order).
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
    window = deque()
    pending = iter(ordered_targets)

    def _fill():
        while len(window) < workers:
            try:
                tgt = next(pending)
            except StopIteration:
                break
            window.append((tgt, executor.submit(component_tar, tgt)))

    try:
        _fill()
        os_target, os_future = window.popleft()
        assert os_target == OS_COMPONENT
        os_entries, _ = os_future.result()
        _fill()
        print(f"  {OS_COMPONENT}: {len(os_entries)} entries")
        seen = {}  # path -> components, for non-directories
        dirs = {}  # path -> (meta, component)
        while window:
            u, fut = window.popleft()
            entries, manifests = fut.result()
            _fill()
            print(f"  {u}: {len(entries)} entries")
            # L4: the component's manifest entry, valid JSON.
            want = f"/opt/scidesktop/manifest.d/{u}.json"
            if want not in manifests:
                fail("L4", f"{u}: no manifest entry {want}")
            else:
                try:
                    json.loads(manifests[want])
                except ValueError as e:
                    fail("L4", f"{u}: {want} is not valid JSON: {e}")
            for path, (kind, mode, uid, gid) in entries.items():
                if kind != "dir":
                    # L1: one owner per file in an image (except domain sciget-*
                    # catalog components intentionally narrowing sciget-all's
                    # /etc/sciget/catalogs.json). L2: no shadowing the OS layer.
                    for other in seen.setdefault(path, []):
                        if path == "/etc/sciget/catalogs.json" and "sciget-all" in (other, u) \
                                and other.startswith("sciget-") and u.startswith("sciget-"):
                            continue
                        if any({other, u} <= held for held in together):
                            fail("L1", f"{path} is written by both {other} and {u}")
                    seen[path].append(u)
                    if path in os_entries:
                        fail("L2", f"{u}: {path} shadows a file in the OS layer")
                else:
                    # L3: a directory a component also creates must match the existing
                    # one, or the linked layer silently changes it.
                    meta = (mode, uid, gid)
                    if path in os_entries and os_entries[path][0] == "dir" and os_entries[path][1:] != meta:
                        fail("L3", f"{u}: {path} is {oct(mode)} {uid}:{gid}, the OS layer has "
                                   f"{oct(os_entries[path][1])} {os_entries[path][2]}:{os_entries[path][3]}")
                    if path in dirs and dirs[path][0] != meta:
                        fail("L3", f"{u}: {path} is {oct(mode)} {uid}:{gid}, {dirs[path][1]} has "
                                   f"{oct(dirs[path][0][0])} {dirs[path][0][1]}:{dirs[path][0][2]}")
                    dirs.setdefault(path, (meta, u))
                # L5: nothing root-owned is writable by group or others.
                if kind != "link" and uid == 0 and mode & 0o022:
                    fail("L5", f"{u}: {path} is root-owned and group/other writable ({oct(mode)})")
    except RuntimeError as exc:
        _terminate_active_procs()
        executor.shutdown(wait=True, cancel_futures=True)
        sys.exit(str(exc))
    except BaseException:
        _terminate_active_procs()
        executor.shutdown(wait=True, cancel_futures=True)
        raise
    else:
        executor.shutdown(wait=True)


def image(name, ref):
    """I1: a built image holds the components its bake target names, and no
    file of any other component. This is what keeps optional components out
    of the base."""
    expected = image_components(bake_print()["target"], name)
    others = sorted(set(component_names()) - {OS_COMPONENT} - expected)
    # Signs of a component: its manifest entry, its prefix, and each
    # integration file it ships in rootfs/.
    def integration_files(u):
        root = COMPONENTS / u / "rootfs"
        return {"/" + path.relative_to(root).as_posix() for path in root.rglob("*")
                if path.is_symlink() or path.is_file()}

    # A file the image's own components ship is theirs, also where another
    # image's component is an alternative for it (the sciget catalogs).
    own = set().union(*(integration_files(u) for u in expected))
    signs = {}
    for u in others:
        signs[f"{MANIFESTS}/{u}.json"] = u
        signs[f"/opt/{u}"] = u
        for path in integration_files(u) - own:
            signs[path] = u
    script = f'ls {MANIFESTS}; echo ---; for p in "$@"; do if [ -e "$p" ] || [ -L "$p" ]; then echo "$p"; fi; done'
    run = subprocess.run(["docker", "run", "--rm", "--entrypoint", "bash", ref, "-c", script, "_", *signs],
                         capture_output=True, text=True)
    if run.returncode:
        sys.exit(f"docker run {ref} failed:\n{run.stderr}")
    manifests, _, found = run.stdout.partition("---\n")
    held = {m.removesuffix(".json") for m in manifests.split()}
    for u in sorted(expected - held):
        fail("I1", f"{ref}: no manifest entry for {u}, which the {name} bake target copies")
    for path in found.split():
        fail("I1", f"{ref}: has {path} of component {signs[path]}, which the {name} bake target does not copy")
    print(f"  {ref}: {', '.join(sorted(expected))}; nothing of {', '.join(others) or 'no other component'}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "static":
        static()
    elif mode == "layers":
        layers()
    elif mode == "image" and len(sys.argv) in (3, 4) and sys.argv[2] in image_names():
        image(sys.argv[2], sys.argv[-1])
    elif mode == "added" and len(sys.argv) == 3 and sys.argv[2] in image_names():
        # For test/image-smoke.sh, which tests each component in the first
        # image that adds it: the images it is FROM test the rest.
        targets = bake_print()["target"]
        print("\n".join(sorted(added_components(targets, sys.argv[2]))))
        sys.exit(0)
    elif mode == "surfaces" and len(sys.argv) == 3 and sys.argv[2] in image_names():
        targets = bake_print()["target"]
        print(image_surface(targets, sys.argv[2]))
        sys.exit(0)
    else:
        sys.exit(__doc__)
    for p in problems:
        print("  FAIL ", p)
    print(f"contract {mode}: {'all rules hold' if not problems else f'{len(problems)} violation(s)'}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
