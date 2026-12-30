# syntax=docker/dockerfile:1
# Selkies in its own interpreter at /opt/selkies. Nothing is installed into
# the system Python. The web client ships inside the wheel.

# Built from the plain Ubuntu image, not the OS layer: the output depends only
# on the lockfiles, so OS updates do not rebuild it or change its layer.
ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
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
COPY linux-*.lock requirements.lock patch-selkies-web.py mac-clipboard-shim.js /tmp/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/selkies \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/selkies/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --no-compile -r /tmp/requirements.lock \
    && /opt/selkies/bin/python /tmp/patch-selkies-web.py \
    && /opt/selkies/bin/python -m pip uninstall --yes pip \
    && install -d -m 0755 /out/manifest \
    && /opt/selkies/bin/python -c 'import hashlib, json, importlib.metadata as m; d = {p: m.version(p) for p in ("selkies", "pixelflux", "pcmflux")}; d["web_patch_sha256"] = hashlib.sha256(open("/tmp/patch-selkies-web.py", "rb").read()).hexdigest(); d["mac_clipboard_shim_sha256"] = hashlib.sha256(open("/tmp/mac-clipboard-shim.js", "rb").read()).hexdigest(); json.dump(d, open("/out/manifest/selkies.json", "w"))' \
    && test -x /opt/selkies/bin/selkies \
    && test -f "$(/opt/selkies/bin/python -c 'import selkies, os; print(os.path.dirname(selkies.__file__))')/selkies_web/index.html" \
    # The Jupyter launch handler needs only Selkies' pure-Python Xlib.
    && mkdir -p /out/lib \
    && ln -s /opt/selkies/lib/python*/site-packages/selkies/Xlib /out/lib/Xlib \
    && test -f /out/lib/Xlib/display.py \
    && trim-python-env /opt/selkies \
    # Strip DWARF debug sections from Selkies' Python runtime and native wheels
    # (preserving .dynsym).
    && find /opt/selkies/bin -maxdepth 1 -type f -name 'python3.*' ! -name '*-config' \
        -exec bash -c 'for f; do if [ "$(head -c 4 "$f" | tail -c 3)" = ELF ]; then strip --strip-debug "$f" || exit 1; fi; done' _ {} + \
    && find /opt/selkies/lib -type f -name '*.so*' \
        -exec bash -c 'for f; do if [ "$(head -c 4 "$f" | tail -c 3)" = ELF ]; then strip --strip-debug "$f" || exit 1; fi; done' _ {} + \
    # Pre-compile startup bytecode for root-owned /opt/selkies (UNCHECKED_HASH
    # because /opt/selkies is immutable at runtime).
    && PYTHONDONTWRITEBYTECODE=1 /opt/selkies/bin/python -c 'import importlib, pathlib, py_compile, sys; sys.argv = ["selkies"]; mods = ("selkies.settings", "selkies.display_utils", "selkies.webrtc_mode", "selkies.websockets_mode", "selkies.stream_server", "selkies.input_handler", "selkies.Xlib.display", "aiohttp", "websockets", "uvloop", "cryptography.hazmat.backends", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageTk", "tkinter"); exec("for m in mods:\n  try: importlib.import_module(m)\n  except (ImportError, OSError): pass"); prefix = pathlib.Path("/opt/selkies").resolve(); mode = py_compile.PycInvalidationMode.UNCHECKED_HASH; seen = {pathlib.Path(src).resolve() for mod in list(sys.modules.values()) if (src := getattr(mod, "__file__", None)) and src.endswith(".py") and pathlib.Path(src).resolve().is_relative_to(prefix) and pathlib.Path(src).resolve().is_file()} | {p.resolve() for p in next(prefix.glob("lib/python3.*/site-packages/selkies")).rglob("*.py")}; [py_compile.compile(str(p), doraise=True, invalidation_mode=mode) for p in sorted(seen)]; print(f"pre-compiled {len(seen)} startup .pyc files in /opt/selkies"); assert len(seen) >= 250, len(seen)' \
    # conda packages carry group-writable modes; nothing root-owned here should
    # be writable by a group (a user in group 0 could change the desktop).
    && chmod -R go-w /opt/selkies \
    && rm -rf /tmp/mamba-root /opt/selkies/conda-meta/history

# Integration files from rootfs/ (hooks, symlinks, config) at their image paths,
# without group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

# The desktop: Selkies, its launch scripts, and the /desktop entry for
# jupyter-server-proxy (rootfs/etc/scidesktop/jupyter_server_config.d).
FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/selkies /opt/selkies
COPY --from=build /out/lib/ /opt/scidesktop/
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=startup / /
COPY --from=component / /
RUN /opt/selkies/bin/python -c 'import json, pathlib, selkies, pixelflux, pcmflux; root = pathlib.Path(selkies.__file__).parent; js = (root / "selkies_web/selkies-core.js").read_text(); html = (root / "selkies_web/index.html").read_text(); manifest = json.loads((root / "selkies_web/manifest.json").read_text()); ui = next((root / "selkies_web/assets").glob("index-*.js")).read_text(); ih = (root / "input_handler.py").read_text(); assert "__scidesktopCapDensity" in js; assert "__scidesktopMacClipboard" in js; assert "document.title=`SciDesktop`" in js; assert "Mozilla Public" in js; assert "mac-clipboard-shim.js" in html; assert "<title>SciDesktop</title>" in html; assert manifest["name"] == "SciDesktop" and manifest["background_color"] == "#182230"; assert "__scidesktopUiTidy" in ui and "https://github.com/selkies-project/selkies" in ui; assert (root / "selkies_web/mac-clipboard-shim.js").is_file(); assert "def offer_primary(" in ih; print("selkies", selkies.__file__)' \
    && /opt/selkies/bin/selkies --help >/dev/null \
    && ! (ldd /opt/selkies/lib/python3*/site-packages/pixelflux/*.so 2>/dev/null | grep -q 'not found')
RUN /opt/selkies/bin/python - <<'PY'
import os, sys, tempfile, types
sys.path.insert(0, "/opt/scidesktop")
from Xlib import display
from scidesktop_apps import applications
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    for file, name in [("img", "ImgApp"), ("eessi-plot", "Plot 1.2 (EESSI/2025.06)")]:
        Path(tmp, file + ".desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec=true\nCategories=X-ImageAnalysis;\n")
    os.environ["SCIDESKTOP_APP_DIRS"] = tmp
    c = types.SimpleNamespace(ServerProxy=types.SimpleNamespace(servers={}),
                              ServerApp=types.SimpleNamespace(jpserver_extensions={}))
    exec(open("/etc/scidesktop/jupyter_server_config.d/selkies.py").read(), {"c": c})
    assert list(c.ServerProxy.servers) == ["desktop"]
    assert c.ServerProxy.servers["desktop"]["launcher_entry"]["title"] == "Desktop (Standard)"
    assert c.ServerApp.jpserver_extensions["desktop_app"]
    data, actions = applications(include_catalog=False)
    assert [a["name"] for a in data["apps"]] == ["ImgApp", "Plot"]
    assert data["apps"][0]["variants"][0]["categories"] == ["image analysis"]
    assert data["apps"][1]["variants"][0]["version"] == "1.2"
    assert len(actions) == 2

import tkinter
from PIL import ImageTk
import launch_ui
img, boxes = launch_ui.render_spinner_card(
    "GNU Octave (11.1.0)", "Loading module...", "12 MB loaded", "0:05",
    phase=0.25, width=520, scale=1.0,
)
assert img.size[0] == 520 and "close" in boxes
err, eboxes = launch_ui.render_error_card(
    "GNU Octave", "1", ["ERROR: failed"], width=580, scale=1.0,
)
assert err.size[0] == 580 and "button" in eboxes
assert tkinter.TkVersion >= 8.6 and hasattr(ImageTk, "PhotoImage")

# Startup bytecode is pre-compiled, and desktop_scale.py uses /opt/scidesktop/Xlib
# without pulling in the full selkies package.
import inspect, pathlib, desktop_scale
assert len(list(pathlib.Path("/opt/selkies").rglob("*.pyc"))) >= 200
assert "import selkies" not in inspect.getsource(desktop_scale.watch)
PY
