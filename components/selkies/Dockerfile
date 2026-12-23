# syntax=docker/dockerfile:1
# Selkies in its own interpreter at /opt/selkies. Nothing is installed into
# the system Python. The web client ships inside the wheel.

# Built from the plain Ubuntu image, not the OS layer: the output depends only
# on the lockfiles, so OS updates do not rebuild it or change its layer.
ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates \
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
RUN /opt/selkies/bin/python -c 'import pathlib, selkies, pixelflux, pcmflux; root = pathlib.Path(selkies.__file__).parent; js = (root / "selkies_web/selkies-core.js").read_text(); html = (root / "selkies_web/index.html").read_text(); ih = (root / "input_handler.py").read_text(); assert "__scidesktopCapDensity" in js; assert "__scidesktopMacClipboard" in js; assert "mac-clipboard-shim.js" in html; assert (root / "selkies_web/mac-clipboard-shim.js").is_file(); assert "def offer_primary(" in ih; print("selkies", selkies.__file__)' \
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
PY
