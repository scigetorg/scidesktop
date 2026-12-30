# syntax=docker/dockerfile:1
# voxl browser desktop streaming: a private Xvfb + IceWM desktop streamed as
# H.264 over one WebSocket, installed self-contained under /opt/voxl.
#
# Built on plain Ubuntu of the OS layer's release so OS updates do not rebuild
# voxl. Shared libraries absent from the OS layer (libx264, libyuv, libopus,
# libjpeg, libXmuu) and xauth ship under /opt/voxl/lib/deps and /opt/voxl/bin.

ARG UBUNTU_IMAGE

FROM ${UBUNTU_IMAGE} AS build
ARG VOXL_VERSION
ARG VOXL_SHA256
ARG TARGETARCH
ARG APT_CACHE_ID
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive

RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    --mount=type=bind,from=components,source=apt-retry,target=/usr/local/bin/apt-retry \
    apt-retry update \
    && voxl_build_pkgs=( \
        cargo \
        rustc \
        esbuild \
        pkg-config \
        clang \
        libclang-dev \
        libx264-dev \
        libyuv-dev \
        libopus-dev \
        libpulse-dev \
        libxcb1-dev \
        xauth \
        patchelf \
        binutils \
        ca-certificates \
        curl \
        patch \
        dpkg-dev \
    ) \
    && apt-retry install --download-only --no-install-recommends -y "${voxl_build_pkgs[@]}" \
    && apt-get install --no-install-recommends -y "${voxl_build_pkgs[@]}"

COPY src/voxl-mac-clipboard.patch /tmp/voxl-mac-clipboard.patch
RUN --mount=type=cache,id=cargo-registry-${TARGETARCH},target=/tmp/cargo/registry,sharing=locked \
    --mount=type=cache,id=cargo-git-${TARGETARCH},target=/tmp/cargo/git,sharing=locked \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    : "${VOXL_VERSION:?}" "${VOXL_SHA256:?}" \
    && fetch "https://static.crates.io/crates/voxl-server/voxl-server-${VOXL_VERSION}.crate" \
        "${VOXL_SHA256}" /tmp/voxl-server.crate \
    && rm -rf /tmp/voxl-src && mkdir -p /tmp/voxl-src \
    && tar -xzf /tmp/voxl-server.crate -C /tmp/voxl-src --strip-components=1 \
    && patch -d /tmp/voxl-src -p1 --fuzz=0 < /tmp/voxl-mac-clipboard.patch \
    && CARGO_HOME=/tmp/cargo cargo install --locked --path /tmp/voxl-src --root /opt/voxl \
    && /opt/voxl/bin/voxl --version \
    && rm -f /opt/voxl/.crates.toml /opt/voxl/.crates2.json \
    && install -d -m 0755 /opt/voxl/share/licenses/voxl-server \
    && cp /tmp/voxl-src/LICENSE* /opt/voxl/share/licenses/voxl-server/ \
    && rm -rf /tmp/voxl-src /tmp/voxl-server.crate

COPY src/scidesktop-shm-private.c /tmp/scidesktop-shm-private.c
RUN clang -O2 -Wall -Wextra -Werror -o /opt/voxl/bin/scidesktop-shm-private /tmp/scidesktop-shm-private.c

# Rebuild Ubuntu's own Xvfb with voxl's XTEST scroll-axis patch so voxl
# scrolls smoothly instead of in discrete wheel clicks. Only Xvfb is built;
# Xorg, Xnest, Xephyr and Xwayland are omitted.
COPY src/xorg-server-xtest-scroll.patch /tmp/xorg-server-xtest-scroll.patch
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    --mount=type=bind,from=components,source=apt-retry,target=/usr/local/bin/apt-retry \
    sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources \
    && apt-retry update \
    && xorg_version="$(apt-cache policy xvfb | awk '/Candidate:/ { print $2 }')" \
    && apt-retry build-dep --download-only -y --no-install-recommends "xorg-server=${xorg_version}" \
    && apt-get build-dep -y --no-install-recommends "xorg-server=${xorg_version}" \
    && mkdir -p /tmp/xorg && cd /tmp/xorg \
    && apt-get -o Acquire::Retries=5 source "xorg-server=${xorg_version}" \
    && cd xorg-server-*/ \
    && cp /tmp/xorg-server-xtest-scroll.patch debian/patches/ \
    && echo xorg-server-xtest-scroll.patch >> debian/patches/series \
    && dh_quilt_patch \
    # Create Xvfb -shmem framebuffer segments with mode 0600 atomically instead
    # of 0777 so there is no shared-IPC TOCTOU window before scidesktop-shm-private.
    && grep -q 'IPC_CREAT | 0777' hw/vfb/InitOutput.c \
    && sed -i 's/IPC_CREAT | 0777/IPC_CREAT | 0600/g' hw/vfb/InitOutput.c \
    && ! grep -q 'IPC_CREAT | 0777' hw/vfb/InitOutput.c \
    && grep -q 'IPC_CREAT | 0600' hw/vfb/InitOutput.c \
    && dh_autoreconf \
    && DEB_BUILD_PROFILES=noudeb debian/rules override_dh_auto_configure \
        vars="--disable-xorg --disable-xnest --disable-xephyr --disable-xwayland" \
    && make -j"$(nproc)" -C debian/build/main \
    && install -D -m 0755 debian/build/main/hw/vfb/Xvfb /opt/voxl/libexec/Xvfb \
    && cd / && rm -rf /tmp/xorg

COPY rootfs/opt/voxl/voxl.sh /tmp/voxl.sh
RUN : "${VOXL_VERSION:?}" \
    && install -d -m 0755 /opt/voxl/lib/deps /opt/voxl/share/licenses /out/opt/scidesktop/manifest.d \
    && cp -L /usr/bin/xauth /opt/voxl/bin/xauth \
    # Bundle runtime libraries absent from os-ubuntu alongside their Debian
    # copyright notices, and point voxl + xauth at /opt/voxl/lib/deps.
    && ldd /opt/voxl/bin/voxl /opt/voxl/bin/xauth \
        | awk '/=> \// { print $1, $3 }' \
        | grep -E '^(libx264|libyuv|libopus|libjpeg|libXmuu)\.so' \
        | sort -u \
        | while read -r soname libpath; do \
            set -e; \
            cp -L "${libpath}" "/opt/voxl/lib/deps/${soname}"; \
            pkg="$({ dpkg-query -S "$(readlink -f "${libpath}")" 2>/dev/null || dpkg-query -S "${libpath}"; } | head -n 1)"; \
            pkg="${pkg%%:*}"; \
            [ -n "${pkg}" ]; \
            install -d -m 0755 "/opt/voxl/share/licenses/${pkg}"; \
            install -m 0644 "/usr/share/doc/${pkg}/copyright" "/opt/voxl/share/licenses/${pkg}/copyright"; \
          done \
    && install -d -m 0755 /opt/voxl/share/licenses/xauth \
    && install -m 0644 /usr/share/doc/xauth/copyright /opt/voxl/share/licenses/xauth/copyright \
    && for so in /opt/voxl/lib/deps/*.so*; do \
        [ -f "${so}" ] && patchelf --set-rpath '$ORIGIN' "${so}" || exit 1; \
       done \
    && patchelf --set-rpath '/opt/voxl/lib/deps' /opt/voxl/bin/voxl \
    && patchelf --set-rpath '/opt/voxl/lib/deps' /opt/voxl/bin/xauth \
    && { find /opt/voxl -type f \( -perm -u+x -o -name '*.so*' \) -exec strip --strip-unneeded {} + 2>/dev/null || true; } \
    && chmod -R a+rX,go-w /opt/voxl \
    && cp -a /opt/voxl /out/opt/voxl \
    && printf '{"voxl": "%s", "crate_sha256": "%s", "launcher_sha256": "%s", "shm_private_sha256": "%s", "mac_clipboard_patch_sha256": "%s"}\n' \
        "${VOXL_VERSION}" \
        "${VOXL_SHA256}" \
        "$(sha256sum /tmp/voxl.sh | cut -d ' ' -f 1)" \
        "$(sha256sum /tmp/scidesktop-shm-private.c | cut -d ' ' -f 1)" \
        "$(sha256sum /tmp/voxl-mac-clipboard.patch | cut -d ' ' -f 1)" \
        > /out/opt/scidesktop/manifest.d/voxl.json

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && chmod 0755 /rootfs/opt/voxl/voxl.sh

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

FROM os AS test
COPY --from=startup / /
COPY --from=component / /
RUN missing=$(find /opt/voxl -type f \( -perm -u+x -o -name '*.so*' \) -exec sh -c \
        '[ "$(head -c 4 "$1" | tail -c 3)" = ELF ] && ldd "$1" 2>/dev/null | grep "not found" | sed "s|^|$1: |"' _ {} \;) \
    && { [ -z "${missing}" ] || { echo "${missing}"; exit 1; }; }
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    set -eu \
    && /opt/voxl/bin/voxl --version \
    && /opt/voxl/libexec/Xvfb -help >/dev/null 2>&1 \
    && test -x /opt/voxl/bin/scidesktop-shm-private \
    && test -x /opt/voxl/bin/xauth \
    && test -x /opt/voxl/voxl.sh \
    && test -r /opt/voxl/voxl.svg \
    && test -r /opt/voxl/share/licenses/voxl-server/LICENSE \
    && grep -q "__scidesktopVoxlMacPaste" /opt/voxl/bin/voxl \
    && test -r /opt/scidesktop/manifest.d/voxl.json \
    && /opt/conda/bin/python - <<'PY'
import os, types
from jupyter_server.base.call_context import CallContext
from tornado.httputil import HTTPHeaders
from tornado.web import HTTPError

c = types.SimpleNamespace(ServerProxy=types.SimpleNamespace(servers={}))
exec(open("/etc/scidesktop/jupyter_server_config.d/voxl.py").read(), {"c": c})
srv = c.ServerProxy.servers["desktop-voxl"]
tok = srv["environment"]["VOXL_PASSWORD"]
assert len(tok) >= 32
req_hdrs_fn = srv["request_headers_override"]
assert callable(req_hdrs_fn)
# GET passes without Origin and strips Jupyter cookies while adding Bearer auth.
CallContext.set(CallContext.JUPYTER_HANDLER, types.SimpleNamespace(
    request=types.SimpleNamespace(method="GET", headers=HTTPHeaders()),
    token_authenticated=False,
    check_origin=lambda: False,
))
hdrs = req_hdrs_fn()
assert hdrs["Authorization"] == f"Bearer {tok}"
assert hdrs["Cookie"] == "" and hdrs["X-XSRFToken"] == ""
# Cross-origin cookie-authenticated POST is refused with 403.
CallContext.set(CallContext.JUPYTER_HANDLER, types.SimpleNamespace(
    request=types.SimpleNamespace(method="POST", headers=HTTPHeaders({"Origin": "https://evil.example"})),
    token_authenticated=False,
    check_origin=lambda: False,
))
try:
    req_hdrs_fn()
    raise AssertionError("expected 403 on cross-origin POST")
except HTTPError as err:
    assert err.status_code == 403
assert srv["command"] == ["/opt/voxl/voxl.sh", "{port}"]
le = srv["launcher_entry"]
assert le["enabled"] is True
assert le["path_info"] == "desktop-voxl/"
assert le["title"] == "Desktop (voxl) — Low-Latency"
assert le["category"] == "Scidesktop"
assert le["icon_path"] == "/opt/voxl/voxl.svg"
PY
RUN bash -euo pipefail <<'EOF'
# Reject empty VOXL_PASSWORD and invalid resize/screen settings.
if /opt/voxl/voxl.sh 45123 >/dev/null 2>&1; then exit 1; fi
if VOXL_PASSWORD=tok SCIDESKTOP_VOXL_RESIZE_SCALE=0 /opt/voxl/voxl.sh 45123 >/dev/null 2>&1; then exit 1; fi
if VOXL_PASSWORD=tok SCIDESKTOP_VOXL_RESIZE_SCALE='1 --read-only' /opt/voxl/voxl.sh 45123 >/dev/null 2>&1; then exit 1; fi
if VOXL_PASSWORD=tok SCIDESKTOP_VOXL_SCREEN_SIZE='bad' /opt/voxl/voxl.sh 45123 >/dev/null 2>&1; then exit 1; fi
# Reject symlink XDG_RUNTIME_DIR even when target is owned by current user.
tmp_target="$(mktemp -d)"
tmp_link="${tmp_target}-link"
ln -s "${tmp_target}" "${tmp_link}"
if VOXL_PASSWORD=tok XDG_RUNTIME_DIR="${tmp_link}" /opt/voxl/voxl.sh 45123 >/dev/null 2>&1; then
    rm -rf "${tmp_target}" "${tmp_link}"
    exit 1
fi
rm -rf "${tmp_target}" "${tmp_link}"
# X11 cookie must be fed on stdin via `xauth -q source -`, never as an argv argument.
grep -q 'xauth_bin.*-q source -' /opt/voxl/voxl.sh
! grep -q 'xauth_bin.*add ' /opt/voxl/voxl.sh
# VOXL_PASSWORD must be stripped from Xvfb and desktop session children.
grep -q 'env -u VOXL_PASSWORD.*xvfb_bin' /opt/voxl/voxl.sh
grep -q 'setsid env -u VOXL_PASSWORD' /opt/voxl/voxl.sh
grep -q -- '-nolisten tcp -noreset' /opt/voxl/voxl.sh
grep -q -- '--title "SciDesktop (voxl)"' /opt/voxl/voxl.sh
# Start the patched Xvfb with -shmem and verify the framebuffer segment is
# created with mode 0600 and accepted by scidesktop-shm-private.
state_dir="$(mktemp -d)"
xvfb_pid=""
cleanup_xvfb() {
    local ids id
    if [ -n "${xvfb_pid}" ]; then
        ids="$(awk -v pid="${xvfb_pid}" -v uid="$(id -u)" 'NR > 1 && $5 == pid && $8 == uid { print $2 }' /proc/sysvipc/shm 2>/dev/null || true)"
        kill "${xvfb_pid}" 2>/dev/null || true
        wait "${xvfb_pid}" 2>/dev/null || true
        for id in ${ids}; do
            ipcrm -m "${id}" 2>/dev/null || true
        done
    fi
    rm -rf "${state_dir}"
}
trap cleanup_xvfb EXIT
: >"${state_dir}/displayfd"
/opt/voxl/libexec/Xvfb :97 -displayfd 3 -shmem -screen 0 640x480x24 -nolisten tcp 3>"${state_dir}/displayfd" >"${state_dir}/xvfb.log" 2>&1 &
xvfb_pid=$!
for _ in $(seq 1 100); do
    if [ "$(tr -d '[:space:]' <"${state_dir}/displayfd")" = "97" ]; then
        break
    fi
    kill -0 "${xvfb_pid}" 2>/dev/null || { cat "${state_dir}/xvfb.log" >&2; exit 1; }
    sleep 0.1
done
[ "$(tr -d '[:space:]' <"${state_dir}/displayfd")" = "97" ]
shm_perms="$(awk -v pid="${xvfb_pid}" -v uid="$(id -u)" 'NR > 1 && $5 == pid && $8 == uid { print $3 }' /proc/sysvipc/shm)"
[ "${shm_perms}" = "600" ]
/opt/voxl/bin/scidesktop-shm-private "${xvfb_pid}"
EOF
# Regression test: voxl.sh launches Xvfb with -noreset so xrdb resources and
# the #182230 root window color survive after xsetroot exits and icewm-session
# starts (both for default homes and with commented/unusable IceWM preferences).
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    bash -euo pipefail <<'EOF'
active_launcher_pid=""
active_rt_dir=""
home_default="$(mktemp -d)"
home_fallback="$(mktemp -d)"
cleanup_all() {
    if [ -n "${active_launcher_pid}" ]; then
        kill -TERM "${active_launcher_pid}" 2>/dev/null || true
        wait "${active_launcher_pid}" 2>/dev/null || true
        active_launcher_pid=""
    fi
    [ -z "${active_rt_dir}" ] || rm -rf "${active_rt_dir}"
    rm -rf "${home_default}" "${home_fallback}"
}
trap cleanup_all EXIT

verify_voxl_session_state() {
    local label="$1" home_dir="$2"
    local rt_dir stub_bin env_file
    rt_dir="$(mktemp -d)"
    active_rt_dir="${rt_dir}"
    chmod 0700 "${rt_dir}"
    stub_bin="${rt_dir}/voxl-stub"
    env_file="${rt_dir}/voxl.env"
    cat >"${stub_bin}" <<'STUB'
#!/bin/sh
printf 'DISPLAY=%s\nXAUTHORITY=%s\n' "${DISPLAY}" "${XAUTHORITY}" >"${VOXL_TEST_ENV_FILE}.tmp"
mv -f "${VOXL_TEST_ENV_FILE}.tmp" "${VOXL_TEST_ENV_FILE}"
exec sleep 60
STUB
    chmod 0755 "${stub_bin}"

    HOME="${home_dir}" \
    XDG_CONFIG_HOME="${home_dir}/.config" \
    XDG_RUNTIME_DIR="${rt_dir}" \
    VOXL_PASSWORD="test-session-token" \
    SCIDESKTOP_VOXL_SCREEN_SIZE="640x480" \
    SCIDESKTOP_VOXL_BIN="${stub_bin}" \
    VOXL_TEST_ENV_FILE="${env_file}" \
        /opt/voxl/voxl.sh 45199 >"${rt_dir}/voxl.log" 2>&1 &
    active_launcher_pid=$!

    local _
    for _ in $(seq 1 100); do
        [ -s "${env_file}" ] && break
        kill -0 "${active_launcher_pid}" 2>/dev/null || { cat "${rt_dir}/voxl.log" >&2; exit 1; }
        sleep 0.1
    done
    [ -s "${env_file}" ] || { echo "[FAIL] ${label}: voxl.sh did not reach voxl launch" >&2; cat "${rt_dir}/voxl.log" >&2; exit 1; }

    local disp="" xauth=""
    disp="$(sed -n 's/^DISPLAY=//p' "${env_file}")"
    xauth="$(sed -n 's/^XAUTHORITY=//p' "${env_file}")"
    [ -n "${disp}" ] && [ -r "${xauth}" ]

    DISPLAY="${disp}" XAUTHORITY="${xauth}" /opt/conda/bin/python - "${label}" "${disp}" <<'PY'
import ctypes, glob, os, subprocess, sys, time

label, disp = sys.argv[1], sys.argv[2]

# 1. Confirm the running Xvfb for this display was started with -noreset.
xvfb_argv = None
for p in glob.glob("/proc/[0-9]*"):
    try:
        if os.readlink(os.path.join(p, "exe")) != "/opt/voxl/libexec/Xvfb":
            continue
        argv = open(os.path.join(p, "cmdline"), "rb").read().decode("utf-8", "replace").split("\x00")
        if disp in argv:
            xvfb_argv = argv
            break
    except OSError:
        continue
assert xvfb_argv is not None, f"{label}: no running Xvfb found for {disp}"
assert "-noreset" in xvfb_argv, f"{label}: Xvfb missing -noreset: {xvfb_argv}"

# 2. Wait for icewm-session to register _NET_SUPPORTING_WM_CHECK on the root window.
x11 = ctypes.CDLL("libX11.so.6")
x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
x11.XDefaultScreen.restype = ctypes.c_int
x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
x11.XRootWindow.restype = ctypes.c_ulong
x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x11.XInternAtom.restype = ctypes.c_ulong
x11.XGetWindowProperty.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
    ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p),
]
x11.XGetWindowProperty.restype = ctypes.c_int
x11.XFree.argtypes = [ctypes.c_void_p]
x11.XGetImage.argtypes = [
    ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
]
x11.XGetImage.restype = ctypes.c_void_p
x11.XGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
x11.XGetPixel.restype = ctypes.c_ulong
x11.XDestroyImage.argtypes = [ctypes.c_void_p]
x11.XDestroyImage.restype = ctypes.c_int
x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

dpy = x11.XOpenDisplay(disp.encode("utf-8"))
assert dpy, f"{label}: XOpenDisplay({disp}) failed"
try:
    root = x11.XRootWindow(dpy, x11.XDefaultScreen(dpy))
    wm_atom = x11.XInternAtom(dpy, b"_NET_SUPPORTING_WM_CHECK", 0)
    deadline = time.monotonic() + 10.0
    wm_ready = False
    while time.monotonic() < deadline:
        actual_type = ctypes.c_ulong()
        actual_fmt = ctypes.c_int()
        nitems = ctypes.c_ulong()
        bytes_after = ctypes.c_ulong()
        prop = ctypes.c_void_p()
        rc = x11.XGetWindowProperty(
            dpy, root, wm_atom, 0, 1, 0, 0,
            ctypes.byref(actual_type), ctypes.byref(actual_fmt),
            ctypes.byref(nitems), ctypes.byref(bytes_after), ctypes.byref(prop),
        )
        if prop.value:
            x11.XFree(prop)
        if rc == 0 and actual_type.value != 0 and nitems.value >= 1:
            wm_ready = True
            break
        time.sleep(0.1)
    assert wm_ready, f"{label}: icewm-session did not set _NET_SUPPORTING_WM_CHECK on {disp}"

    # 3. Verify xrdb resources survived after xsetroot exited and icewm-session started.
    xrdb_out = subprocess.check_output(["xrdb", "-query"], text=True)
    resources = {}
    for line in xrdb_out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            resources[k.strip()] = v.strip()
    assert resources.get("Xcursor.size") == "24", f"{label}: Xcursor.size lost: {xrdb_out!r}"
    assert resources.get("Xft.dpi") == "96", f"{label}: Xft.dpi lost: {xrdb_out!r}"

    # 4. Verify root window pixel at (10, 10) is #182230 (not wiped back to #000000).
    img = x11.XGetImage(dpy, root, 10, 10, 1, 1, ctypes.c_ulong(-1), 2)
    assert img, f"{label}: XGetImage failed"
    try:
        pixel = x11.XGetPixel(img, 0, 0) & 0xFFFFFF
    finally:
        x11.XDestroyImage(img)
    assert pixel == 0x182230, f"{label}: expected root pixel #182230, got #{pixel:06x}"
finally:
    x11.XCloseDisplay(dpy)
print(f"OK {label}: xrdb + #182230 root pixel preserved on {disp}")
PY
    kill -TERM "${active_launcher_pid}" 2>/dev/null || true
    wait "${active_launcher_pid}" 2>/dev/null || true
    active_launcher_pid=""
    rm -rf "${rt_dir}"
    active_rt_dir=""
}

verify_voxl_session_state "default-home" "${home_default}"

mkdir -p "${home_fallback}/.icewm"
cat >"${home_fallback}/.icewm/preferences" <<'PREFS'
DesktopBackgroundImage="" # default empty image with trailing comment
DesktopBackgroundColor="not-a-valid-x11-color" # should fall back to #182230
PREFS
verify_voxl_session_state "comment-and-invalid-color-fallback" "${home_fallback}"
EOF
