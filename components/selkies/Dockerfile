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
COPY --from=build /out/manifest/ /opt/scidesktop/manifest.d/

FROM os AS test
COPY --from=component / /
RUN /opt/selkies/bin/python -c 'import pathlib, selkies, pixelflux, pcmflux; root = pathlib.Path(selkies.__file__).parent; js = (root / "selkies_web/selkies-core.js").read_text(); html = (root / "selkies_web/index.html").read_text(); ih = (root / "input_handler.py").read_text(); assert "__scidesktopCapDensity" in js; assert "__scidesktopMacClipboard" in js; assert "mac-clipboard-shim.js" in html; assert (root / "selkies_web/mac-clipboard-shim.js").is_file(); assert "def offer_primary(" in ih; print("selkies", selkies.__file__)' \
    && /opt/selkies/bin/selkies --help >/dev/null \
    && ! (ldd /opt/selkies/lib/python3*/site-packages/pixelflux/*.so 2>/dev/null | grep -q 'not found')
RUN /opt/selkies/bin/python - <<'PY'
import os, shutil, tempfile, types
tmp = tempfile.mkdtemp()
try:
    with open(os.path.join(tmp, "img.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=ImgApp\nExec=true\nCategories=X-ImageAnalysis;\n")
    with open(os.path.join(tmp, "data.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=DataApp\nExec=true\nCategories=X-DataAccess;\n")
    with open(os.path.join(tmp, "bio.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=BioApp\nExec=true\nCategories=Unknown;Biology;\n")
    with open(os.path.join(tmp, "custom.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=CustomApp\nExec=true\nX-Scidesktop-Category=Microscopy\nCategories=Graphics;\n")
    with open(os.path.join(tmp, "plain.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=PlainApp\nExec=true\n")
    os.environ["SCIDESKTOP_APP_DIRS"] = tmp
    c = types.SimpleNamespace(ServerProxy=types.SimpleNamespace(servers={}))
    exec(open("/etc/scidesktop/jupyter_server_config.d/selkies.py").read(), {"c": c})
    assert c.ServerProxy.servers["app-img"]["launcher_entry"]["category"] == "Image Analysis"
    assert c.ServerProxy.servers["app-data"]["launcher_entry"]["category"] == "Data Access"
    assert c.ServerProxy.servers["app-bio"]["launcher_entry"]["category"] == "Science"
    assert c.ServerProxy.servers["app-custom"]["launcher_entry"]["category"] == "Microscopy"
    assert c.ServerProxy.servers["app-plain"]["launcher_entry"]["category"] == "Desktop applications"
    assert c.ServerProxy.servers["app-plain"]["launcher_entry"]["icon_path"] == "/opt/scidesktop/app.svg"
finally:
    shutil.rmtree(tmp)
PY
