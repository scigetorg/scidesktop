# syntax=docker/dockerfile:1
# The Jupyter server environment at /opt/conda, installed from a lockfile.
# Group-writable with setgid directories; the assembly copies it owned by the
# notebook user, so `mamba install` works for the default user and for a
# remapped NB_UID in group NB_GID.

# Built from the plain Ubuntu image, not the OS layer: the output depends only
# on the lockfiles, so OS updates do not rebuild it or change its layer.
ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG NB_UID
ARG NB_GID
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y binutils ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# A pin changed without ./lock fails here rather than installing the old lock.
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/environment.yml /src/linux-*.lock \
    && check-lock /src/requirements.in /src/requirements.lock
COPY --from=micromamba /usr/local/bin/micromamba /usr/local/bin/micromamba
COPY linux-*.lock requirements.lock /tmp/
COPY patches/ /tmp/patches/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    --mount=type=bind,from=components,source=strip-debug,target=/usr/local/bin/strip-debug \
    micromamba create --yes --root-prefix /opt/conda --prefix /opt/conda \
        --file "/tmp/$(target-arch conda).lock" \
    # Keep users' installs on this Python minor, as docker-stacks does.
    && /opt/conda/bin/python -c 'import sys; print(f"python {sys.version_info[0]}.{sys.version_info[1]}.*")' \
        >> /opt/conda/conda-meta/pinned \
    && printf '%s\n' 'auto_update_conda: false' 'show_channel_urls: true' \
        'channels:' '  - conda-forge' > /opt/conda/.condarc \
    # Extensions only on PyPI: hashed, without dependencies (they come from the
    # conda lock above).
    && /opt/conda/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --no-compile -r /tmp/requirements.lock \
    # Register the Bash kernel in /opt/conda/share/jupyter/kernels/bash.
    && /opt/conda/bin/python -m bash_kernel.install --sys-prefix \
    # Startup-time patches; see each file.
    && for p in /tmp/patches/*.py; do /opt/conda/bin/python "${p}" || exit 1; done \
    # RISE pulls in the legacy JupyterLab 3 mathjax3-extension; JupyterLab 4 ships MathJax natively.
    && rm -rf /opt/conda/share/jupyter/labextensions/@jupyterlab/mathjax3-extension \
    && MAMBA_ROOT_PREFIX=/opt/conda micromamba clean --all --force-pkgs-dirs --yes \
    && /opt/conda/bin/jupyter lab clean \
    # Disabled JupyterLab plugins live in the environment. The server settings
    # are in rootfs/etc/jupyter, the lowest-priority config folder, so an
    # operator's or derived image's settings in any other folder win.
    && /opt/conda/bin/jupyter labextension disable --level=sys_prefix \
        '@jupyterlab/apputils-extension:announcements' \
        '@jupyterlab/extensionmanager-extension:plugin' \
        '@jupyterlab/help-extension:about' \
    && install -d -m 0755 /out/manifest \
    && /opt/conda/bin/python -c 'import importlib.metadata as im, json, glob; v = {m["name"]: m["version"] for m in map(lambda f: json.load(open(f)), glob.glob("/opt/conda/conda-meta/*.json"))}; d = {k: v.get(k) for k in ("python", "jupyterlab", "jupyterhub-singleuser", "jupyter-server-proxy", "ipykernel", "mamba", "ipywidgets", "anywidget", "ipycanvas", "jupyterlab-git", "jupyter-resource-usage", "jupyterlab_rise", "jupyter-scheduler", "nbgitpuller", "papermill", "pytest", "uv", "jupyter-ai")}; d["bash_kernel"] = im.version("bash_kernel"); json.dump(d, open("/out/manifest/jupyter-env.json", "w"))' \
    && trim-python-env /opt/conda \
    # Prune unused FontAwesome SVG/metadata/JS source trees (~22.7 MB) from
    # jupyterhub-singleuser while keeping css/, webfonts/, license, and package metadata.
    && fa_dir=/opt/conda/share/jupyterhub/static/components/@fortawesome/fontawesome-free \
    && test -d "${fa_dir}/css" && test -d "${fa_dir}/webfonts" \
    && rm -rf \
        "${fa_dir}/svgs" \
        "${fa_dir}/svgs-full" \
        "${fa_dir}/metadata" \
        "${fa_dir}/sprites" \
        "${fa_dir}/sprites-full" \
        "${fa_dir}/js" \
        "${fa_dir}/scss" \
    # Strip DWARF debug sections from conda-forge ELF binaries/libraries
    # (preserving .dynsym, symlinks, and build IDs) and drop build-only man/doc trees.
    && rm -rf /opt/conda/share/doc /opt/conda/share/man \
    && strip-debug /opt/conda/bin /opt/conda/lib \
    # Pre-compile bytecode only for modules imported during Jupyter server
    # startup (derived dynamically after patches and trim-python-env, using
    # default timestamp invalidation because /opt/conda is user-writable).
    && PYTHONDONTWRITEBYTECODE=1 HOME=/tmp /opt/conda/bin/python -c 'import importlib, pathlib, py_compile, shutil, sys, tempfile; from jupyter_server.serverapp import ServerApp; tmp = tempfile.mkdtemp(); app = ServerApp(); app.initialize(["--no-browser", "--allow-root", "--port=0", "--ServerApp.open_browser=False", f"--ServerApp.root_dir={tmp}", "--MCPExtensionApp.mcp_port=0"]); [importlib.import_module(m) for m in ("jupyterhub.singleuser", "uvicorn", "fastmcp", "jupyterlab.labapp")]; prefix = pathlib.Path("/opt/conda").resolve(); paths = sorted({pathlib.Path(src).resolve() for mod in list(sys.modules.values()) if (src := getattr(mod, "__file__", None)) and src.endswith(".py") and pathlib.Path(src).resolve().is_relative_to(prefix) and pathlib.Path(src).resolve().is_file()}); [py_compile.compile(str(p), doraise=True) for p in paths]; shutil.rmtree(tmp, ignore_errors=True); print(f"pre-compiled {len(paths)} startup .pyc files in /opt/conda"); assert len(paths) >= 1500, len(paths)' \
    && chown -R "${NB_UID:?}:${NB_GID:?}" /opt/conda \
    && chmod -R g+rwX /opt/conda \
    && find /opt/conda -type d -exec chmod g+s {} +

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

# /opt/conda is owned by the notebook user so `mamba install` works. Copying
# /opt/ keeps that ownership on /opt/conda itself (a COPY's destination
# directory would be created as root).
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/ /opt/
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=component / /
COPY --chmod=0755 test-page-config-hook.py /tmp/test-page-config-hook.py
COPY --chmod=0644 test-mcp-port.py /tmp/test-mcp-port.py
ENV PATH=/opt/conda/bin:${PATH}
USER ${NB_UID}
RUN set -e \
    && jupyter lab --version \
    && jupyterhub-singleuser --version \
    && python -c 'import jupyter_server_proxy, ipykernel, jupyterlab, ipywidgets, anywidget, ipycanvas, jupyterlab_git, jupyterlmod, jupyter_resource_usage, jupyter_scheduler, nbgitpuller, papermill, bash_kernel, jupyter_ai_acp_client, jupyterlab_chat, fastmcp; import importlib.metadata as im; assert tuple(int(p) for p in im.version("fastmcp").split(".")[:3]) >= (3, 4, 10), im.version("fastmcp"); assert tuple(int(p) for p in im.version("jupyter-resource-usage").split(".")[:3]) >= (1, 3, 2), im.version("jupyter-resource-usage")' \
    && pip check \
    # .github/scan-exceptions.txt: setuptools' package_index module is not shipped.
    && [ -z "$(find /opt/conda -name package_index.py)" ] \
    && mamba --version \
    && uv --version \
    && papermill --version \
    && pytest --version \
    && jupyter kernelspec list 2>&1 | grep -qw bash \
    && ! test -e /opt/conda/bin/bash \
    && ! test -e /opt/conda/share/jupyter/labextensions/@jupyterlab/mathjax3-extension \
    && ! command -v conda \
    && test -r /opt/conda/etc/profile.d/mamba.sh \
    && touch /opt/conda/.write-test && rm /opt/conda/.write-test \
    && exts=$(jupyter server extension list 2>&1) \
    && for e in jupyter_server_proxy jupyterlab_git jupyterlmod jupyter_resource_usage jupyter_scheduler nbgitpuller jupyter_ai_acp_client jupyter_ai_persona_manager jupyter_ai_router jupyterlab_chat jupyter_live_content; do \
         grep -q "${e}.*enabled" <<<"${exts}" || { echo "server extension ${e} not enabled"; printf '%s\n' "${exts}"; exit 1; }; \
       done \
    # The server settings are loaded, not just installed.
    && cfg=$(jupyter server --show-config 2>/dev/null) \
    && grep -q 'allow_hidden = True' <<<"${cfg}" \
    && grep -q 'kernel_info_timeout = 180' <<<"${cfg}" \
    && grep -q "terminado_settings = {'shell_command': \['/bin/bash', '-l'\]}" <<<"${cfg}" \
    && grep -q 'check_for_updates_class = .*NeverCheckForUpdate' <<<"${cfg}" \
    && grep -q "'scidesktop_page_config': True" <<<"${cfg}" \
    && grep -q 'track_cpu_percent = True' <<<"${cfg}" \
    && grep -q 'track_disk_usage = True' <<<"${cfg}" \
    && grep -q 'enable_prometheus_metrics = False' <<<"${cfg}" \
    && test ! -d /opt/conda/pkgs -o -z "$(ls -A /opt/conda/pkgs 2>/dev/null | grep -v -E '^(cache|urls|urls.txt)$')" \
    && grep -E 'enabled|disabled' <<<"${exts}" \
    # rfc3987_syntax must not compile its parsers at import (patches/).
    && python -c 'import rfc3987_syntax.syntax_helpers as h; assert not hasattr(h, "_LazyLark") or h.syntax_parser._parser is None' \
    && us=$(cd /tmp && python -X importtime -c 'import jsonschema' 2>&1 \
            | awk -F'|' '/rfc3987_syntax.syntax_helpers/ { gsub(/ /, "", $2); print $2 }') \
    && echo "rfc3987_syntax import: ${us:-0} us" && [ "${us:-0}" -lt 750000 ] \
    # JupyterLab extensions (Jupyter AI, RISE, scheduler, resource usage, widgets) are compatible.
    && labs=$(jupyter labextension list 2>&1) \
    && for e in '@jupyter-ai/acp-client' '@jupyter-ai/chat-commands' '@jupyter-ai/persona-manager' jupyter-chat-components jupyterlab-chat-extension '@jupyter-server/resource-usage' jupyterlab-rise '@jupyterlab/scheduler' anywidget ipycanvas; do \
         grep -q "${e} .*enabled.*OK" <<<"${labs}" || { echo "JupyterLab extension ${e} not OK"; printf '%s\n' "${labs}"; exit 1; }; \
       done \
    && python -c 'import pathlib, jupyter_ai_acp_client as c; d = pathlib.Path(c.__file__).parent; assert "scidesktop-acp-per-event-debug-log" in (d / "default_acp_client.py").read_text(); assert "scidesktop-acp-per-event-debug-log" in (d / "tool_call_manager.py").read_text(); assert "max_version = (3, 0, 0)" in (d / "acp_personas/opencode.py").read_text()' \
    # @jupyter-ai/chat-commands has no /get-example dev call and aligns its @jupyter/chat range.
    && python -c 'import json, pathlib, jupyter_ai_chat_commands as c; ext = pathlib.Path("/opt/conda/share/jupyter/labextensions/@jupyter-ai/chat-commands"); pkg = json.loads((ext / "package.json").read_text()); assert pkg["dependencies"]["@jupyter/chat"] == ">=0.17.0 <1", pkg["dependencies"]; entry = (ext / pkg["jupyterlab"]["_build"]["load"]).read_text(); assert "[,[-1,1],[0,0,17,0],2]" in entry; chunks = list((ext / "static").glob("996.*.js")); assert len(chunks) == 1 and "get-example" not in chunks[0].read_text(); app_src = (pathlib.Path(c.__file__).parent / "extension_app.py").read_text(); assert "scidesktop-chat-commands-drop-template-route" in app_src and "get-example" not in app_src' \
    && python -c 'import inspect, jupyter_ai_persona_manager.persona_manager as m; assert "scidesktop-mcp-real-port" in inspect.getsource(m)' \
    && python -c 'import inspect, jupyterlab_rise.app as a; assert "scidesktop-rise-extension-isolation" in inspect.getsource(a)' \
    # The desktop's readiness poll is capped (patches/simpervisor_ready_backoff.py).
    && python -c 'import inspect, simpervisor.process as p; assert "min(2 * wait_time, 0.1)" in inspect.getsource(p)' \
    # jupyterlmod leaves server-proxy to its own extension and survives a lost
    # request (patches/jupyterlmod_single_server_proxy.py).
    && grep -qF 'e.hasPlugin(p.default.id)||p.default.activate(' /opt/conda/share/jupyter/labextensions/@cmd-ntrf/jupyterlab-lmod/static/980.*.js \
    && grep -qF 'try{const o=await fetch(u.PageConfig.getBaseUrl()+"module/launcher-pins"' /opt/conda/share/jupyter/labextensions/@cmd-ntrf/jupyterlab-lmod/static/980.*.js \
    && grep -qF 'try{const a=await fetch(u.PageConfig.getBaseUrl()+"module/launcher-module-map"' /opt/conda/share/jupyter/labextensions/@cmd-ntrf/jupyterlab-lmod/static/980.*.js \
    # Execute a real Bash kernel cell and a Papermill notebook end-to-end.
    && python -c 'import json, tempfile, subprocess, pathlib; d = pathlib.Path(tempfile.mkdtemp()); nb = {"cells": [{"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["echo BASH_KERNEL_OK\n"]}], "metadata": {"kernelspec": {"display_name": "Bash", "language": "bash", "name": "bash"}}, "nbformat": 4, "nbformat_minor": 5}; src = d / "in.ipynb"; dst = d / "out.ipynb"; src.write_text(json.dumps(nb)); subprocess.run(["papermill", "--no-progress-bar", str(src), str(dst)], check=True); out = json.loads(dst.read_text()); assert "BASH_KERNEL_OK" in "".join("".join(o.get("text", "")) for o in out["cells"][0]["outputs"]), out' \
    # Shared-home compatibility: scidesktop_page_config chains after any existing
    # page_config_hook (including JupyterHub's) and drops @jupyterhub/jupyter-server-proxy
    # from disabledExtensions at render time for legacy Neurodesktop homes without
    # mutating disk or overriding operator/deliberate disables.
    && python /tmp/test-page-config-hook.py \
    # Jupyter AI's agents can reach the Jupyter MCP server (patches/persona_manager_mcp_port.py).
    && python /tmp/test-mcp-port.py
# Startup bytecode is pre-compiled: initializing ServerApp must not trigger a
# bulk recompile/copy-up storm into /opt/conda.
RUN python - <<'PY'
import os, pathlib, tempfile
from jupyter_server.serverapp import ServerApp

prefix = pathlib.Path("/opt/conda")
before = set(prefix.rglob("*.pyc"))
assert len(before) >= 1500, f"expected pre-compiled startup .pyc files, found {len(before)}"
with tempfile.TemporaryDirectory() as tmp:
    os.environ["HOME"] = tmp
    app = ServerApp()
    app.initialize([
        "--no-browser",
        "--port=0",
        "--ServerApp.open_browser=False",
        f"--ServerApp.root_dir={tmp}",
        "--MCPExtensionApp.mcp_port=0",
    ])
    ru = app.web_app.settings["jupyter_resource_usage_display_config"]
    assert ru.track_cpu_percent is True, ru.track_cpu_percent
    assert ru.track_disk_usage is True, ru.track_disk_usage
    assert ru.enable_prometheus_metrics is False, ru.enable_prometheus_metrics
    assert ru.disk_path == tmp, ru.disk_path
after = set(prefix.rglob("*.pyc"))
added = sorted(str(p) for p in (after - before))
assert len(added) <= 50, f"startup wrote {len(added)} unexpected .pyc files: {added[:10]}"
print(f"startup bytecode check OK: {len(before)} pre-compiled, {len(added)} written at init")
PY
